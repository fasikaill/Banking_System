#!/usr/bin/env python3
"""Build the bank lab topology in a running GNS3 server through its REST API.

Reads network/topology.json (single source of truth) and creates: six FRR+SNMP
router nodes, three branch-client nodes, the Cloud node to the Docker host, and
every link. Standard library only.

Why a script and not a .gns3project file: the Docker nodes reference images that
must exist on the machine that runs the nodes (the GNS3 VM), so a project file
cannot be fully portable. Build the images first (docs/gns3-topology.md), then run:

  python network/gns3/build_topology.py --cloud-interface "VirtualBox Host-Only Ethernet Adapter" \
      --docker-compute vm --start

Supports GNS3 2.2.x (/v2, no login by default) and GNS3 3.x (/v3, login required).
Use --dry-run to print the plan without contacting a server.
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOPO = json.loads((ROOT / "network/topology.json").read_text())

ROUTER_START = "/sbin/tini -- /opt/lab/entrypoint.sh"
CLIENT_START = "/sbin/tini -- /opt/lab/entrypoint.sh"


class GNS3Error(RuntimeError):
    pass


class Client:
    def __init__(self, server: str, api: str, user: str | None, password: str | None):
        self.server = server.rstrip("/")
        self.api = api
        self.headers = {"Content-Type": "application/json"}
        if api == "3":
            tok = self._raw("POST", "/v3/access/users/login",
                            urllib.parse.urlencode({"username": user or "admin", "password": password or "admin"}).encode(),
                            {"Content-Type": "application/x-www-form-urlencoded"})
            self.headers["Authorization"] = f"Bearer {tok['access_token']}"
        elif user:
            self.headers["Authorization"] = "Basic " + base64.b64encode(f"{user}:{password or ''}".encode()).decode()

    def _raw(self, method: str, path: str, body: bytes | None, headers: dict) -> dict | list | None:
        req = urllib.request.Request(self.server + path, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:600]
            raise GNS3Error(f"{method} {path} -> HTTP {e.code}: {detail}") from None
        except urllib.error.URLError as e:
            raise GNS3Error(f"Cannot reach GNS3 server {self.server}: {e.reason}") from None
        except (TimeoutError, OSError) as e:
            raise GNS3Error(f"{method} {path}: no response from GNS3 server ({e})") from None

    def call(self, method: str, path: str, payload: dict | None = None):
        body = json.dumps(payload).encode() if payload is not None else None
        return self._raw(method, f"/v{self.api}{path}", body, self.headers)


def detect_api(server: str, forced: str) -> str:
    if forced != "auto":
        return forced
    for v in ("3", "2"):
        try:
            with urllib.request.urlopen(f"{server.rstrip('/')}/v{v}/version", timeout=10) as r:
                json.loads(r.read())
                return v
        except Exception:  # noqa: BLE001 - probing
            continue
    raise GNS3Error(f"No GNS3 /v3 or /v2 API answered at {server}. Is GNS3 running?")


def plan(args) -> tuple[list[dict], list[dict]]:
    """Return (nodes, links) in a server-independent form."""
    nodes: list[dict] = []
    for name, r in TOPO["routers"].items():
        nodes.append({"name": name, "kind": "router", "x": r["xy"][0], "y": r["xy"][1],
                      "adapters": len(r["interfaces"]),
                      "env": f"ROUTER_NAME={name}"})
    for name, c in TOPO["clients"].items():
        env = [f"CLIENT_IP={c['ip']}", f"CLIENT_GW={c['gateway']}", f"BRANCH_ID={c['branch_id']}",
               f"API_URL={args.api_url}", f"RUN_GENERATOR={1 if args.autostart_clients else 0}"]
        nodes.append({"name": name, "kind": "client", "x": c["xy"][0], "y": c["xy"][1],
                      "adapters": 1, "env": "\n".join(env)})
    cloud = TOPO["cloud"]
    nodes.append({"name": cloud["name"], "kind": "cloud", "x": cloud["xy"][0], "y": cloud["xy"][1]})

    def port(endpoint: str) -> tuple[str, int, int]:
        if endpoint == "cloud":
            return cloud["name"], 0, 0
        node, iface = endpoint.split(":")
        return node, int(iface.removeprefix("eth")), 0

    links, seen = [], set()
    for rname, r in TOPO["routers"].items():
        for ifname, i in r["interfaces"].items():
            if not i["peer"]:
                continue
            a, b = (rname, int(ifname.removeprefix("eth")), 0), port(i["peer"])
            key = frozenset([a[:2], b[:2]])
            if key in seen:
                continue
            seen.add(key)
            delay = None
            if args.apply_wan_profile and rname == "WAN-R1" and b[0] in TOPO["wan_link_delay_ms"]:
                delay = TOPO["wan_link_delay_ms"][b[0]]
            if args.apply_wan_profile and b[0] == "WAN-R1" and rname in TOPO["wan_link_delay_ms"]:
                delay = TOPO["wan_link_delay_ms"][rname]
            links.append({"a": a, "b": b, "delay_ms": delay})
    return nodes, links


def node_payload(n: dict, args) -> dict:
    compute = args.cloud_compute if n["kind"] == "cloud" else args.docker_compute
    base = {"name": n["name"], "compute_id": compute, "x": n["x"], "y": n["y"]}
    if args.substitute_switch and n["kind"] != "cloud":  # TEST-ONLY: exercise links without Docker
        return {**base, "node_type": "ethernet_switch"}
    if n["kind"] == "cloud":
        iface = args.cloud_interface
        return {**base, "node_type": "cloud",
                "properties": {"ports_mapping": [{"name": iface, "interface": iface, "type": "ethernet", "port_number": 0}]}}
    image = TOPO["images"]["router" if n["kind"] == "router" else "client"]
    return {**base, "node_type": "docker", "console_type": "telnet",
            "properties": {"image": image, "adapters": n["adapters"],
                           "start_command": ROUTER_START if n["kind"] == "router" else CLIENT_START,
                           "environment": n["env"]}}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", default="http://127.0.0.1:3080", help="GNS3 server URL (GNS3 Desktop default shown)")
    ap.add_argument("--api", choices=["auto", "2", "3"], default="auto")
    ap.add_argument("--user", help="GNS3 3.x login (default admin) or 2.2.x HTTP basic user")
    ap.add_argument("--password")
    ap.add_argument("--project-name", default="bank-network-lab")
    ap.add_argument("--docker-compute", default="vm", help="compute that runs Docker nodes: 'vm' (GNS3 VM) or 'local' (Linux GNS3 host)")
    ap.add_argument("--cloud-compute", default="local", help="compute holding the host NIC (Windows GNS3 Desktop = 'local')")
    ap.add_argument("--cloud-interface", help="exact name of the host-only adapter carrying 10.250.0.1/24")
    ap.add_argument("--api-url", default="http://10.250.0.1:8000", help="Banking API URL handed to the clients")
    ap.add_argument("--apply-wan-profile", action="store_true", help="add per-branch WAN delay from topology.json (an assumption, see doc)")
    ap.add_argument("--autostart-clients", action="store_true", help="clients start the traffic generator at boot")
    ap.add_argument("--start", action="store_true", help="start all nodes after creating them")
    ap.add_argument("--delete-existing", action="store_true", help="delete a project with the same name first")
    ap.add_argument("--dry-run", action="store_true", help="print the plan and exit")
    ap.add_argument("--substitute-switch", dest="substitute_switch", action="store_true", help="TEST ONLY: use Ethernet-switch nodes instead of Docker (no images needed)")
    args = ap.parse_args()

    nodes, links = plan(args)
    if args.dry_run:
        filled = _Fill(args)
        print(json.dumps({"nodes": [node_payload(n, filled) for n in nodes], "links": links}, indent=2))
        return 0
    if not args.cloud_interface:
        print("error: --cloud-interface is required (the host-only adapter name)", file=sys.stderr)
        return 2

    try:
        api = detect_api(args.server, args.api)
        gns3 = Client(args.server, api, args.user, args.password)
        print(f"GNS3 API v{api} at {args.server}")

        if not args.substitute_switch:
            have = {i["image"] for i in gns3.call("GET", f"/computes/{args.docker_compute}/docker/images") or []}
            missing = {TOPO["images"]["router"], TOPO["images"]["client"]} - have
            if missing:
                raise GNS3Error(f"Docker image(s) {sorted(missing)} not found on compute '{args.docker_compute}'. "
                                f"Build/load them on the GNS3 VM first (docs/gns3-topology.md, step 4).")

        for p in gns3.call("GET", "/projects") or []:
            if p["name"] == args.project_name:
                if not args.delete_existing:
                    raise GNS3Error(f"Project '{args.project_name}' already exists (use --delete-existing).")
                gns3.call("DELETE", f"/projects/{p['project_id']}")
        pid = gns3.call("POST", "/projects", {"name": args.project_name})["project_id"]
        print(f"project {args.project_name} = {pid}")

        ids: dict[str, str] = {}
        for n in nodes:
            ids[n["name"]] = gns3.call("POST", f"/projects/{pid}/nodes", node_payload(n, args))["node_id"]
            print(f"  node {n['name']:<18} {ids[n['name']]}")
        for l in links:
            def ep(e):  # test-only stand-in: a switch has one adapter with many ports
                if args.substitute_switch and e[0] != TOPO["cloud"]["name"]:
                    return {"node_id": ids[e[0]], "adapter_number": 0, "port_number": e[1]}
                return {"node_id": ids[e[0]], "adapter_number": e[1], "port_number": e[2]}
            payload = {"nodes": [ep(l["a"]), ep(l["b"])]}
            if l["delay_ms"]:
                payload["filters"] = {"delay": [l["delay_ms"], 0]}
            gns3.call("POST", f"/projects/{pid}/links", payload)
            print(f"  link {l['a'][0]}:eth{l['a'][1]} <-> {l['b'][0]}:eth{l['b'][1]}" + (f"  delay {l['delay_ms']} ms" if l["delay_ms"] else ""))
        if args.start:
            gns3.call("POST", f"/projects/{pid}/nodes/start", {})
            print("start requested for all nodes (allow ~60 s for FRR/OSPF to converge)")
        print(f"done: {len(nodes)} nodes, {len(links)} links")
    except GNS3Error as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


class _Fill:
    """Dry-run helper: give node_payload a placeholder cloud interface."""
    def __init__(self, a):
        self.__dict__.update(vars(a))
        self.cloud_interface = a.cloud_interface or "<HOST-ONLY-ADAPTER-NAME>"


if __name__ == "__main__":
    sys.exit(main())
