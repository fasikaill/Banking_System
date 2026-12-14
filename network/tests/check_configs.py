#!/usr/bin/env python3
"""Static consistency checks for the GNS3 bank lab. Needs NO running network.

Verifies router configs, topology.json, SNMP and Prometheus/Compose files agree
with each other. This is an *automated configuration check only*: passing it says
nothing about whether routers boot, OSPF forms, or traffic flows. Those need a
running lab (network/tests/netns_lab.sh, or GNS3 - see docs/gns3-topology.md).

Usage: python3 network/tests/check_configs.py        (exit 1 on any failure)
Requires: Python 3.10+, PyYAML.
"""
from __future__ import annotations

import ipaddress
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
TOPO = json.loads((ROOT / "network/topology.json").read_text())
results: list[tuple[bool, str]] = []


def check(ok: bool, msg: str) -> None:
    results.append((bool(ok), msg))


def parse_frr(path: Path) -> dict:
    text = path.read_text()
    cfg: dict = {"interfaces": {}, "ospf": {"networks": [], "passive": set()}}
    cfg["hostname"] = (re.search(r"^hostname (\S+)", text, re.M) or [None, None])[1]
    cfg["ip_forwarding"] = bool(re.search(r"^ip forwarding$", text, re.M))
    for m in re.finditer(r"^interface (\S+)\n((?: .*\n)*)", text, re.M):
        body = m.group(2)
        addr = re.search(r" ip address (\S+)", body)
        cfg["interfaces"][m.group(1)] = {
            "ip": addr.group(1) if addr else None,
            "p2p": " ip ospf network point-to-point" in body,
            "hello": int(h.group(1)) if (h := re.search(r" ip ospf hello-interval (\d+)", body)) else None,
            "dead": int(d.group(1)) if (d := re.search(r" ip ospf dead-interval (\d+)", body)) else None,
        }
    ospf = re.search(r"^router ospf\n((?: .*\n)*)", text, re.M)
    if ospf:
        body = ospf.group(1)
        rid = re.search(r" ospf router-id (\S+)", body)
        cfg["ospf"]["router_id"] = rid.group(1) if rid else None
        cfg["ospf"]["passive"] = set(re.findall(r" passive-interface (\S+)", body))
        cfg["ospf"]["networks"] = re.findall(r" network (\S+) area (\S+)", body)
    return cfg


def main() -> int:
    routers = TOPO["routers"]
    all_ips: dict[str, str] = {}
    link_subnets: dict[str, list[str]] = {}

    for name, spec in routers.items():
        path = ROOT / f"network/router-configs/{name}/frr.conf"
        check(path.exists(), f"{name}: frr.conf exists")
        if not path.exists():
            continue
        cfg = parse_frr(path)
        check(cfg["hostname"] == name, f"{name}: hostname matches")
        check(cfg["ip_forwarding"], f"{name}: 'ip forwarding' enabled in frr.conf")

        lo = cfg["interfaces"].get("lo", {}).get("ip")
        check(lo == spec["loopback"], f"{name}: loopback {lo} == topology {spec['loopback']}")
        check(cfg["ospf"].get("router_id") == spec["loopback"].split("/")[0],
              f"{name}: OSPF router-id equals loopback address")

        ifaces = {"lo": {"ip": spec["loopback"]}, **spec["interfaces"]}
        for ifname, ispec in ifaces.items():
            got = cfg["interfaces"].get(ifname, {})
            check(got.get("ip") == ispec["ip"], f"{name} {ifname}: ip {got.get('ip')} == topology {ispec['ip']}")
            ip = ipaddress.ip_interface(ispec["ip"])
            prev = all_ips.get(str(ip.ip))
            check(prev is None, f"{name} {ifname}: address {ip.ip} unique (also on {prev})" if prev else f"{name} {ifname}: address {ip.ip} unique")
            all_ips[str(ip.ip)] = f"{name}:{ifname}"
            if ifname == "lo":
                continue
            net = str(ip.network)
            link_subnets.setdefault(net, []).append(f"{name}:{ifname}")

            covered = any(ipaddress.ip_network(n) == ip.network and a == TOPO["ospf"]["area"]
                          for n, a in cfg["ospf"]["networks"])
            check(covered, f"{name} {ifname}: {net} advertised in OSPF area {TOPO['ospf']['area']}")
            is_passive = ifname in cfg["ospf"]["passive"]
            check(is_passive == ispec["passive"], f"{name} {ifname}: passive={is_passive} (expected {ispec['passive']})")
            if not ispec["passive"]:
                o = TOPO["ospf"]
                check(got.get("p2p") and got.get("hello") == o["hello_interval"] and got.get("dead") == o["dead_interval"],
                      f"{name} {ifname}: OSPF point-to-point, hello {o['hello_interval']}s / dead {o['dead_interval']}s")
        check(any(ipaddress.ip_network(n) == ipaddress.ip_interface(spec["loopback"]).network
                  for n, _ in cfg["ospf"]["networks"]), f"{name}: loopback advertised in OSPF")
        extra = set(cfg["interfaces"]) - set(ifaces)
        check(not extra, f"{name}: no undeclared interfaces in frr.conf {sorted(extra) if extra else ''}".strip())

    # Both ends of every router<->router link must share a /30 with different hosts.
    for net, members in sorted(link_subnets.items()):
        if ipaddress.ip_network(net).prefixlen == 30:
            check(len(members) == 2, f"link {net}: exactly two endpoints ({', '.join(members)})")

    # Peer symmetry.
    for name, spec in routers.items():
        for ifname, ispec in spec["interfaces"].items():
            peer = ispec["peer"]
            if peer and ":" in peer and peer.split(":")[0] in routers:
                pr, pi = peer.split(":")
                back = routers[pr]["interfaces"].get(pi, {}).get("peer")
                check(back == f"{name}:{ifname}", f"link {name}:{ifname} <-> {peer} is symmetric")

    # Clients: inside the LAN of their router, gateway is the router's LAN address.
    for cname, c in TOPO["clients"].items():
        r = routers[c["router"]]
        lan = ipaddress.ip_interface(r["interfaces"]["eth1"]["ip"])
        ip = ipaddress.ip_interface(c["ip"])
        check(ip.network == lan.network and ip.ip != lan.ip, f"{cname}: {ip} is a host in {lan.network}")
        check(c["gateway"] == str(lan.ip), f"{cname}: default gateway {c['gateway']} == {c['router']} LAN address")
        check(r["branch_id"] == c["branch_id"], f"{cname}: branch_id matches {c['router']}")

    # No subnet overlap between distinct segments.
    nets = [ipaddress.ip_network(n) for n in link_subnets]
    overlaps = [(a, b) for i, a in enumerate(nets) for b in nets[i + 1:] if a.overlaps(b)]
    check(not overlaps, f"no overlapping subnets {overlaps if overlaps else ''}".strip())

    # SNMP consistency.
    snmpd = (ROOT / "network/router-configs/common/snmpd.conf").read_text()
    snmp_yml = yaml.safe_load((ROOT / "monitoring/snmp-exporter/snmp.yml").read_text())
    check(f"rocommunity {TOPO['snmp']['community']} {TOPO['snmp']['allowed_source']}" in snmpd,
          "snmpd.conf: read-only community restricted to the lab source range")
    check(snmp_yml["auths"]["lab_v2c"]["community"] == TOPO["snmp"]["community"],
          "snmp.yml community matches snmpd.conf / topology")
    check("system_and_if" in snmp_yml["modules"], "snmp.yml defines module system_and_if")

    # Prometheus GNS3 config: targets/labels must equal the topology loopbacks.
    prom = yaml.safe_load((ROOT / "monitoring/prometheus/prometheus.gns3.yml").read_text())
    jobs = {j["job_name"]: j for j in prom["scrape_configs"]}
    expected = {s["loopback"].split("/")[0]: (n, s.get("branch_id")) for n, s in routers.items()}
    for job, only_branches in (("blackbox-icmp-branches", True), ("snmp-gns3-routers", False)):
        got = {}
        for sc in jobs.get(job, {}).get("static_configs", []):
            for t in sc["targets"]:
                got[t] = (sc["labels"].get("router"), sc["labels"].get("branch_id"))
        want = {ip: v for ip, v in expected.items() if not only_branches or v[0].startswith("BR-")}
        check(job in jobs, f"prometheus.gns3.yml defines job {job}")
        for ip, (rname, bid) in want.items():
            lbl = got.get(ip)
            check(lbl is not None and lbl[0] == rname and (bid is None or lbl[1] == bid or (rname == "HO-R1")),
                  f"{job}: {ip} labelled router={rname}" + (f" branch_id={bid}" if bid else ""))
    bb = yaml.safe_load((ROOT / "monitoring/blackbox-exporter/blackbox.yml").read_text())
    check("icmp_lab" in bb["modules"], "blackbox.yml defines module icmp_lab")

    # Compose overlay must really put the GNS3 Prometheus config into the running service.
    ov = yaml.safe_load((ROOT / "docker-compose.gns3.yml").read_text())
    vols = ov["services"]["prometheus"]["volumes"]
    check(any(v.endswith("prometheus.gns3.yml:/etc/prometheus/prometheus.yml:ro") for v in vols),
          "docker-compose.gns3.yml mounts prometheus.gns3.yml over /etc/prometheus/prometheus.yml")

    # Docs mention every address (guards against docs drifting from topology.json).
    plan = (ROOT / "docs/ip-addressing-plan.md").read_text()
    for ip in all_ips:
        check(ip in plan, f"docs/ip-addressing-plan.md mentions {ip}")

    # GNS3 builder plan: every interface wired exactly once, adapter counts match.
    import importlib.util
    from types import SimpleNamespace
    spec = importlib.util.spec_from_file_location("build_topology", ROOT / "network/gns3/build_topology.py")
    bt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bt)
    nodes, links = bt.plan(SimpleNamespace(api_url="http://10.250.0.1:8000", autostart_clients=False, apply_wan_profile=True))
    used: dict[tuple[str, int], int] = {}
    for l in links:
        for e in (l["a"], l["b"]):
            used[(e[0], e[1])] = used.get((e[0], e[1]), 0) + 1
    check(all(v == 1 for v in used.values()), "builder: no adapter is used by more than one link")
    for n in nodes:
        if n["kind"] == "cloud":
            check(used.get((n["name"], 0)) == 1, f"builder: cloud node has its single link")
            continue
        if n["kind"] == "router":
            ifs = routers[n["name"]]["interfaces"]
            want = {int(k.removeprefix("eth")) for k, v in ifs.items() if v["peer"]}   # wired interfaces
            total = len(ifs)                                                           # adapters incl. unwired LANs
        else:
            want, total = {0}, 1
        got = {a for (nm, a) in used if nm == n["name"]}
        check(want == got and n["adapters"] == total,
              f"builder: {n['name']} wired adapters {sorted(got)} == topology {sorted(want)} ({total} adapters created)")
    delays = {l["b"][0] if l["a"][0] == "WAN-R1" else l["a"][0]: l["delay_ms"] for l in links if "WAN-R1" in (l["a"][0], l["b"][0]) and l["delay_ms"]}
    check(delays == {k: v for k, v in TOPO["wan_link_delay_ms"].items() if k.startswith("BR-")}, "builder: WAN delay profile applied to the three branch links only")

    failed = [m for ok, m in results if not ok]
    for ok, m in results:
        print(("PASS " if ok else "FAIL ") + m)
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
