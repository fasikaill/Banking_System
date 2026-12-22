"""Local web Experiment Control Panel for the 5-branch Banking Observability Lab.

Runs strictly on loopback (127.0.0.1:8090) on the workstation host — NO Docker
socket is ever mounted inside a container. Every injected fault enforces a
mandatory TTL watchdog so normal operation is always restored automatically.
"""

import atexit
import base64
import configparser
import json
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = Path(__file__).resolve().parent / "static"

GNS3_SERVER = os.getenv("GNS3_SERVER_URL", "http://127.0.0.1:3080").rstrip("/")
GNS3_PROJECT_NAME = os.getenv("GNS3_PROJECT_NAME", "bank-network-lab-5br")
PROM_URL = os.getenv("PROMETHEUS_URL", "http://127.0.0.1:9090").rstrip("/")
API_URL = os.getenv("BANKING_API_URL", "http://10.250.0.1:8000").rstrip("/")

BRANCH_CONTROLS: dict[str, str] = {
    "BR-01": os.getenv("CTRL_BR_01", "http://10.252.1.10:9106"),
    "BR-02": os.getenv("CTRL_BR_02", "http://10.252.2.10:9106"),
    "BR-03": os.getenv("CTRL_BR_03", "http://10.252.3.10:9106"),
    "BR-04": os.getenv("CTRL_BR_04", "http://10.252.4.10:9106"),
    "BR-05": os.getenv("CTRL_BR_05", "http://10.252.5.10:9106"),
}

BRANCH_ROUTER_MAP = {
    "BR-01": "BR-1",
    "BR-02": "BR-2",
    "BR-03": "BR-3",
    "BR-04": "BR-4",
    "BR-05": "BR-5",
}

ALLOWED_SERVICES = {"api", "postgres"}
COMPOSE_CMD = ["docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.gns3.yml"]
COMPOSE_FIX_HINT = (
    "Start stack with GNS3 overlay: "
    "docker compose -f docker-compose.yml -f docker-compose.gns3.yml up -d"
)

_LOCK = threading.Lock()
_ACTIVE_NET_FAULTS: dict[str, dict[str, Any]] = {}
_ACTIVE_SVC_FAULTS: dict[str, dict[str, Any]] = {}
_EXPERIMENT_LOG: list[dict[str, Any]] = []
_EXECUTOR = ThreadPoolExecutor(max_workers=10, thread_name_prefix="ctrl-poll")


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _log_event(kind: str, target: str, detail: str, level: str = "info") -> None:
    with _LOCK:
        _EXPERIMENT_LOG.insert(
            0,
            {
                "timestamp": _utc_now(),
                "level": level,
                "kind": kind,
                "target": target,
                "detail": detail,
            },
        )
        del _EXPERIMENT_LOG[80:]


def _friendly_http_error(exc: Exception, port_hint: str = "") -> str:
    msg = str(exc)
    if "10061" in msg or "Connection refused" in msg:
        if port_hint == "9106":
            return "Port 9106 refused — branch client fleet service not running (update/restart node)"
        return f"Connection refused ({msg[:120]})"
    if isinstance(exc, httpx.TimeoutException):
        return "Request timed out (WAN link down, suspended, or high latency)"
    return msg[:160]


def _gns3_headers() -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    pw = os.getenv("GNS3_PASSWORD")
    user = os.getenv("GNS3_USER", "admin")
    if not pw:
        ini = Path(os.path.expandvars(r"%APPDATA%\GNS3\2.2\gns3_server.ini"))
        if ini.exists():
            cfg = configparser.ConfigParser()
            cfg.read(ini)
            pw = cfg.get("Server", "password", fallback=None)
    if pw:
        headers["Authorization"] = "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()
    return headers


def _gns3_get(path: str, timeout: float = 3.0) -> Any:
    with httpx.Client(timeout=timeout, headers=_gns3_headers()) as client:
        r = client.get(f"{GNS3_SERVER}{path}")
        r.raise_for_status()
        return r.json()


def _gns3_put(path: str, payload: dict[str, Any], timeout: float = 8.0) -> Any:
    with httpx.Client(timeout=timeout, headers=_gns3_headers()) as client:
        r = client.put(f"{GNS3_SERVER}{path}", json=payload)
        r.raise_for_status()
        return r.json()


def _find_gns3_project() -> dict[str, Any] | None:
    projects = _gns3_get("/v2/projects", timeout=3.0)
    proj = next((p for p in projects if p["name"] == GNS3_PROJECT_NAME), None)
    if proj is None:
        proj = next((p for p in projects if p["name"] == "bank-network-lab"), None)
    return proj


def _find_gns3_project_and_branch_link(branch_id: str) -> tuple[str, str]:
    router_name = BRANCH_ROUTER_MAP[branch_id]
    proj = _find_gns3_project()
    if proj is None:
        raise RuntimeError(f"GNS3 project '{GNS3_PROJECT_NAME}' not found.")
    pid = proj["project_id"]
    nodes = {n["node_id"]: n["name"] for n in _gns3_get(f"/v2/projects/{pid}/nodes")}
    links = _gns3_get(f"/v2/projects/{pid}/links")
    for link in links:
        names = {nodes.get(ep["node_id"]) for ep in link.get("nodes", [])}
        if names == {"WAN-R1", router_name}:
            return pid, link["link_id"]
    raise RuntimeError(f"WAN-R1 <-> {router_name} link not found in project {proj['name']}.")


def _restore_network_link(branch_id: str) -> bool:
    try:
        pid, lid = _find_gns3_project_and_branch_link(branch_id)
        _gns3_put(f"/v2/projects/{pid}/links/{lid}", {"filters": {}, "suspend": False})
        with _LOCK:
            _ACTIVE_NET_FAULTS.pop(branch_id, None)
        _log_event("network_restore", branch_id, "Cleared link filters and resumed link", "ok")
        return True
    except (httpx.HTTPError, RuntimeError, OSError, ValueError) as exc:
        _log_event("network_restore_error", branch_id, str(exc), "error")
        return False


def _start_compose_service(service: str) -> bool:
    if service not in ALLOWED_SERVICES:
        return False
    try:
        proc = subprocess.run(
            [*COMPOSE_CMD, "start", service],
            cwd=REPO_ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or f"docker compose start {service} failed")
        with _LOCK:
            _ACTIVE_SVC_FAULTS.pop(service, None)
        _log_event("service_restore", service, f"Started Compose service '{service}'", "ok")
        return True
    except (subprocess.SubprocessError, RuntimeError, OSError) as exc:
        _log_event("service_restore_error", service, str(exc), "error")
        return False


def _restore_all() -> dict[str, Any]:
    results: dict[str, Any] = {"api_faults": None, "services_restored": [], "links_restored": []}

    # 1. Always ensure API & PostgreSQL services are running.
    for svc in ("postgres", "api"):
        if _start_compose_service(svc):
            results["services_restored"].append(svc)

    # 2. Reset API fault hook.
    try:
        with httpx.Client(timeout=4.0) as client:
            r = client.post(f"{API_URL}/admin/faults/reset")
            if r.status_code == 200:
                results["api_faults"] = r.json()
            elif r.status_code == 404:
                results["api_faults"] = {"status": 404, "detail": f"Disabled. {COMPOSE_FIX_HINT}"}
            else:
                results["api_faults"] = {"status": r.status_code}
    except (httpx.HTTPError, OSError, ValueError) as exc:
        results["api_faults_error"] = str(exc)

    # 3. Clear filters/suspend on ALL branch WAN links (even ones left over after restart).
    try:
        proj = _find_gns3_project()
        if proj is not None:
            pid = proj["project_id"]
            nodes = {n["node_id"]: n["name"] for n in _gns3_get(f"/v2/projects/{pid}/nodes")}
            links = _gns3_get(f"/v2/projects/{pid}/links")
            router_to_branch = {v: k for k, v in BRANCH_ROUTER_MAP.items()}
            for link in links:
                names = {nodes.get(ep["node_id"]) for ep in link.get("nodes", [])}
                if "WAN-R1" in names:
                    other = next((x for x in names if x != "WAN-R1"), None)
                    if other in router_to_branch:
                        has_fault = bool(link.get("filters")) or bool(link.get("suspend"))
                        bid = router_to_branch[other]
                        if has_fault or bid in _ACTIVE_NET_FAULTS:
                            _gns3_put(
                                f"/v2/projects/{pid}/links/{link['link_id']}",
                                {"filters": {}, "suspend": False},
                            )
                            results["links_restored"].append(bid)
            with _LOCK:
                _ACTIVE_NET_FAULTS.clear()
    except (httpx.HTTPError, RuntimeError, OSError, ValueError) as exc:
        results["links_error"] = str(exc)

    _log_event(
        "restore_all",
        "ALL",
        f"Restored API faults, services={results['services_restored']}, "
        f"links={results['links_restored'] or 'already clean'}",
        "ok",
    )
    return results


def _watchdog_loop() -> None:
    while True:
        time.sleep(1.5)
        now = time.monotonic()
        with _LOCK:
            expired_net = [
                b for b, meta in _ACTIVE_NET_FAULTS.items() if now >= meta["expires_mono"]
            ]
            expired_svc = [
                s for s, meta in _ACTIVE_SVC_FAULTS.items() if now >= meta["expires_mono"]
            ]
        for b in expired_net:
            _restore_network_link(b)
        for s in expired_svc:
            _start_compose_service(s)


_WATCHDOG = threading.Thread(target=_watchdog_loop, name="lab-fault-watchdog", daemon=True)
_WATCHDOG.start()
atexit.register(_restore_all)

app = FastAPI(title="Banking Lab Experiment Control Panel", version="2.0.0")


@app.middleware("http")
async def _local_only_guard(request: Request, call_next):
    origin = request.headers.get("origin")
    if origin and not origin.startswith(("http://127.0.0.1", "http://localhost")):
        return JSONResponse(status_code=403, content={"detail": "Local lab origin required."})
    return await call_next(request)


class RateRequest(BaseModel):
    rate_per_sec: float = Field(ge=0.0, le=25.0)
    device_id: str | None = None


class DeviceToggleRequest(BaseModel):
    branch_id: Literal["BR-01", "BR-02", "BR-03", "BR-04", "BR-05"]
    device_id: str
    enabled: bool | None = None
    rate_per_sec: float | None = Field(default=None, ge=0.0, le=25.0)


class SurgeRequest(BaseModel):
    branch_id: str = "ALL"
    multiplier: float = Field(default=4.0, ge=1.0, le=20.0)
    duration_seconds: float = Field(default=30.0, ge=5.0, le=180.0)


class ApiFaultRequest(BaseModel):
    error_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    error_status: int = Field(default=503, ge=500, le=504)
    timeout_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    timeout_seconds: float = Field(default=6.0, ge=0.5, le=15.0)
    latency_ms: int = Field(default=0, ge=0, le=10000)
    branch_filter: str | None = None
    ttl_seconds: float = Field(default=150.0, ge=5.0, le=300.0)


class NetworkFaultRequest(BaseModel):
    branch_id: Literal["BR-01", "BR-02", "BR-03", "BR-04", "BR-05"]
    action: Literal["latency", "loss", "disconnect", "restore"]
    delay_ms: int = Field(default=175, ge=0, le=2000)
    jitter_ms: int = Field(default=10, ge=0, le=500)
    packet_loss_pct: int = Field(default=30, ge=0, le=100)
    ttl_seconds: float = Field(default=150.0, ge=10.0, le=300.0)


class ServiceFaultRequest(BaseModel):
    service: Literal["api", "postgres"]
    ttl_seconds: float = Field(default=120.0, ge=15.0, le=240.0)


def _poll_branch(bid: str, base: str) -> tuple[str, dict[str, Any]]:
    try:
        with httpx.Client(timeout=1.4) as client:
            r = client.get(f"{base}/status")
            if r.status_code == 200:
                return bid, {"online": True, "url": base, "data": r.json()}
            return bid, {
                "online": False,
                "url": base,
                "error": f"HTTP {r.status_code} from {base}",
            }
    except (httpx.HTTPError, OSError, ValueError) as exc:
        return bid, {
            "online": False,
            "url": base,
            "error": _friendly_http_error(exc, port_hint="9106"),
        }


def _poll_api_and_db() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    api_health: dict[str, Any] = {"online": False, "ready": False, "url": API_URL}
    db_health: dict[str, Any] = {"online": False, "source": "api-ready"}
    api_faults: dict[str, Any] = {"available": False, "state": "unreachable"}

    with httpx.Client(timeout=1.6) as client:
        try:
            r = client.get(f"{API_URL}/health/ready")
            if r.status_code == 200:
                body = r.json()
                api_health = {"online": True, "ready": True, "url": API_URL, "status": "ready"}
                db_health = {
                    "online": body.get("database") == "up",
                    "status": body.get("database", "unknown"),
                    "source": "/health/ready",
                }
            else:
                api_health = {
                    "online": True,
                    "ready": False,
                    "url": API_URL,
                    "status": f"HTTP {r.status_code}",
                }
                db_health = {"online": False, "status": "down", "source": "/health/ready"}
        except (httpx.HTTPError, OSError, ValueError) as exc:
            api_health["error"] = _friendly_http_error(exc)
            db_health["error"] = "API unreachable"

        try:
            r = client.get(f"{API_URL}/admin/faults")
            if r.status_code == 200:
                api_faults = {"available": True, "state": "ready", **r.json()}
            elif r.status_code == 404:
                api_faults = {
                    "available": False,
                    "state": "disabled",
                    "error": f"LAB_FAULT_CONTROL_ENABLED is false. {COMPOSE_FIX_HINT}",
                }
            else:
                api_faults = {
                    "available": False,
                    "state": "error",
                    "error": f"HTTP {r.status_code} from /admin/faults",
                }
        except (httpx.HTTPError, OSError, ValueError) as exc:
            api_faults = {
                "available": False,
                "state": "unreachable",
                "error": _friendly_http_error(exc),
            }

    return api_health, db_health, api_faults


def _poll_prometheus() -> dict[str, Any]:
    out: dict[str, Any] = {
        "online": False,
        "targets_up": 0,
        "targets_total": 0,
        "down_targets": [],
        "alerts": [],
        "pg_up": None,
        "gns3_jobs_present": False,
    }
    try:
        with httpx.Client(timeout=1.6) as client:
            ar = client.get(f"{PROM_URL}/api/v1/alerts")
            if ar.status_code == 200:
                out["online"] = True
                for a in ar.json().get("data", {}).get("alerts", []):
                    labels = a.get("labels", {})
                    out["alerts"].append(
                        {
                            "alertname": labels.get("alertname"),
                            "severity": labels.get("severity", "warning"),
                            "domain": labels.get("domain", "unknown"),
                            "service": labels.get("service", ""),
                            "branch_id": labels.get("branch_id", "global"),
                            "instance": labels.get("instance", ""),
                            "state": a.get("state"),
                            "active_at": a.get("activeAt"),
                            "value": a.get("value"),
                            "summary": a.get("annotations", {}).get("summary", ""),
                            "description": a.get("annotations", {}).get("description", ""),
                        }
                    )
            tr = client.get(f"{PROM_URL}/api/v1/targets")
            if tr.status_code == 200:
                active = tr.json().get("data", {}).get("activeTargets", [])
                out["targets_total"] = len(active)
                out["targets_up"] = sum(1 for t in active if t.get("health") == "up")
                jobs = {t.get("labels", {}).get("job") for t in active}
                out["gns3_jobs_present"] = (
                    "blackbox-icmp-branches" in jobs and "snmp-gns3-routers" in jobs
                )
                out["down_targets"] = [
                    {
                        "job": t.get("labels", {}).get("job"),
                        "instance": t.get("labels", {}).get("instance"),
                        "branch_id": t.get("labels", {}).get("branch_id"),
                        "error": t.get("lastError", "")[:120],
                    }
                    for t in active
                    if t.get("health") != "up"
                ]
            pr = client.get(f"{PROM_URL}/api/v1/query", params={"query": "pg_up"})
            if pr.status_code == 200:
                res = pr.json().get("data", {}).get("result", [])
                if res:
                    out["pg_up"] = res[0]["value"][1] == "1"
    except (httpx.HTTPError, OSError, ValueError) as exc:
        out["error"] = _friendly_http_error(exc)
    return out


def _poll_gns3() -> dict[str, Any]:
    out: dict[str, Any] = {
        "online": False,
        "vm_connected": False,
        "project_name": GNS3_PROJECT_NAME,
        "project_found": False,
        "project_status": None,
    }
    try:
        comps = _gns3_get("/v2/computes", timeout=2.0)
        out["online"] = True
        vm = next((c for c in comps if c.get("compute_id") == "vm"), None)
        out["vm_connected"] = bool(vm and vm.get("connected"))
        proj = _find_gns3_project()
        if proj is not None:
            out["project_found"] = True
            out["project_name"] = proj["name"]
            out["project_status"] = proj.get("status")
    except (httpx.HTTPError, RuntimeError, OSError, ValueError) as exc:
        out["error"] = _friendly_http_error(exc)
    return out


@app.get("/")
def serve_ui() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/overview")
def overview() -> dict[str, Any]:
    branch_futs = [_EXECUTOR.submit(_poll_branch, bid, url) for bid, url in BRANCH_CONTROLS.items()]
    api_fut = _EXECUTOR.submit(_poll_api_and_db)
    prom_fut = _EXECUTOR.submit(_poll_prometheus)
    gns3_fut = _EXECUTOR.submit(_poll_gns3)

    branches = dict(f.result() for f in branch_futs)
    api_health, db_health, api_faults = api_fut.result()
    prom = prom_fut.result()
    gns3 = gns3_fut.result()

    if prom.get("pg_up") is not None:
        db_health["pg_up"] = prom["pg_up"]

    now = time.monotonic()
    with _LOCK:
        net_faults = {
            k: {
                **{fk: fv for fk, fv in v.items() if fk != "expires_mono"},
                "remaining_seconds": max(0.0, round(v["expires_mono"] - now, 1)),
            }
            for k, v in _ACTIVE_NET_FAULTS.items()
        }
        svc_faults = {
            k: {
                **{fk: fv for fk, fv in v.items() if fk != "expires_mono"},
                "remaining_seconds": max(0.0, round(v["expires_mono"] - now, 1)),
            }
            for k, v in _ACTIVE_SVC_FAULTS.items()
        }
        events = list(_EXPERIMENT_LOG[:30])

    branches_online = sum(1 for v in branches.values() if v.get("online"))
    devices_active = sum(
        v.get("data", {}).get("enabled_count", 0) for v in branches.values() if v.get("online")
    )
    devices_total = sum(
        v.get("data", {}).get("device_count", 0) for v in branches.values() if v.get("online")
    )

    return {
        "timestamp_utc": _utc_now(),
        "system_health": {
            "api": api_health,
            "postgres": db_health,
            "prometheus": prom,
            "gns3": gns3,
            "fleet": {
                "branches_online": branches_online,
                "branches_total": len(BRANCH_CONTROLS),
                "devices_active": devices_active,
                "devices_total": devices_total,
            },
        },
        "prometheus": {
            "targets_up": prom["targets_up"],
            "targets_total": prom["targets_total"],
            "alerts": prom["alerts"],
            "gns3_jobs_present": prom["gns3_jobs_present"],
        },
        "branches": branches,
        "api_faults": api_faults,
        "network_faults": net_faults,
        "service_faults": svc_faults,
        "events": events,
    }


def _branch_post(branch_id: str, path: str, payload: dict | None = None) -> dict[str, Any]:
    base = BRANCH_CONTROLS.get(branch_id)
    if not base:
        raise HTTPException(status_code=404, detail="Unknown branch_id")
    try:
        with httpx.Client(timeout=4.0) as client:
            r = client.post(f"{base}{path}", json=payload or {})
            r.raise_for_status()
            return r.json()
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Branch {branch_id} ({base}): {_friendly_http_error(exc, port_hint='9106')}",
        ) from exc


@app.post("/api/traffic/start-all")
def start_all_traffic() -> dict[str, Any]:
    res = {}
    ok_count = 0
    for bid in BRANCH_CONTROLS:
        try:
            d = _branch_post(bid, "/start")
            res[bid] = {"ok": True, "enabled_count": d["enabled_count"]}
            ok_count += 1
        except HTTPException as exc:
            res[bid] = {"ok": False, "error": exc.detail}
    level = "ok" if ok_count == len(BRANCH_CONTROLS) else ("warn" if ok_count > 0 else "error")
    _log_event("traffic_start", "ALL", f"Started {ok_count}/{len(BRANCH_CONTROLS)} branches", level)
    return res


@app.post("/api/traffic/stop-all")
def stop_all_traffic() -> dict[str, Any]:
    res = {}
    ok_count = 0
    for bid in BRANCH_CONTROLS:
        try:
            d = _branch_post(bid, "/stop")
            res[bid] = {"ok": True, "enabled_count": d["enabled_count"]}
            ok_count += 1
        except HTTPException as exc:
            res[bid] = {"ok": False, "error": exc.detail}
    level = "ok" if ok_count == len(BRANCH_CONTROLS) else ("warn" if ok_count > 0 else "error")
    _log_event("traffic_stop", "ALL", f"Paused {ok_count}/{len(BRANCH_CONTROLS)} branches", level)
    return res


@app.post("/api/traffic/rate-all")
def set_all_rate(req: RateRequest) -> dict[str, Any]:
    res = {}
    ok_count = 0
    for bid in BRANCH_CONTROLS:
        try:
            d = _branch_post(bid, "/rate", req.model_dump())
            res[bid] = {"ok": True, "total_rate_target": d["total_rate_target"]}
            ok_count += 1
        except HTTPException as exc:
            res[bid] = {"ok": False, "error": exc.detail}
    _log_event(
        "traffic_rate",
        "ALL",
        f"Set {req.rate_per_sec}/s/device on {ok_count}/{len(BRANCH_CONTROLS)} branches",
        "ok" if ok_count else "error",
    )
    return res


@app.post("/api/traffic/branch/{branch_id}/start")
def start_branch(branch_id: str) -> dict[str, Any]:
    out = _branch_post(branch_id, "/start")
    _log_event("traffic_start", branch_id, "Started branch devices", "ok")
    return out


@app.post("/api/traffic/branch/{branch_id}/stop")
def stop_branch(branch_id: str) -> dict[str, Any]:
    out = _branch_post(branch_id, "/stop")
    _log_event("traffic_stop", branch_id, "Paused branch devices", "info")
    return out


@app.post("/api/traffic/branch/{branch_id}/rate")
def set_branch_rate(branch_id: str, req: RateRequest) -> dict[str, Any]:
    out = _branch_post(branch_id, "/rate", req.model_dump())
    _log_event(
        "traffic_rate",
        branch_id,
        f"rate={req.rate_per_sec}/s device={req.device_id or 'ALL'}",
        "ok",
    )
    return out


@app.post("/api/traffic/device")
def update_device(req: DeviceToggleRequest) -> dict[str, Any]:
    out = _branch_post(req.branch_id, "/device", req.model_dump(exclude={"branch_id"}))
    _log_event(
        "device_update",
        req.device_id,
        f"enabled={req.enabled} rate={req.rate_per_sec}",
        "info",
    )
    return out


@app.post("/api/traffic/surge")
def trigger_surge(req: SurgeRequest) -> dict[str, Any]:
    targets = list(BRANCH_CONTROLS.keys()) if req.branch_id == "ALL" else [req.branch_id]
    res = {}
    ok_count = 0
    for bid in targets:
        try:
            d = _branch_post(
                bid,
                "/surge",
                {"multiplier": req.multiplier, "duration_seconds": req.duration_seconds},
            )
            res[bid] = {"ok": True, **d}
            ok_count += 1
        except HTTPException as exc:
            res[bid] = {"ok": False, "error": exc.detail}
    _log_event(
        "surge",
        req.branch_id,
        f"x{req.multiplier} for {req.duration_seconds}s ({ok_count}/{len(targets)} online)",
        "warn" if ok_count else "error",
    )
    return res


@app.post("/api/faults/api")
def inject_api_fault(req: ApiFaultRequest) -> dict[str, Any]:
    if req.error_rate == 0 and req.timeout_rate == 0 and req.latency_ms == 0:
        raise HTTPException(
            status_code=400,
            detail="Set at least one of error_rate, timeout_rate, or latency_ms > 0.",
        )
    try:
        with httpx.Client(timeout=5.0) as client:
            r = client.post(f"{API_URL}/admin/faults", json=req.model_dump())
            if r.status_code == 404:
                raise HTTPException(
                    status_code=409,
                    detail=f"API fault control is disabled (404). {COMPOSE_FIX_HINT}",
                )
            r.raise_for_status()
            _log_event(
                "api_fault",
                req.branch_filter or "ALL",
                f"err={round(req.error_rate * 100)}% ({req.error_status}) "
                f"timeout={round(req.timeout_rate * 100)}% lat={req.latency_ms}ms "
                f"ttl={req.ttl_seconds}s",
                "warn",
            )
            return r.json()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"API fault hook failed: {_friendly_http_error(exc)}"
        ) from exc


@app.post("/api/faults/api/reset")
def reset_api_fault() -> dict[str, Any]:
    try:
        with httpx.Client(timeout=5.0) as client:
            r = client.post(f"{API_URL}/admin/faults/reset")
            if r.status_code == 404:
                raise HTTPException(
                    status_code=409,
                    detail=f"API fault control is disabled (404). {COMPOSE_FIX_HINT}",
                )
            r.raise_for_status()
            _log_event("api_fault_reset", "ALL", "Cleared injected API faults", "ok")
            return r.json()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"API fault reset failed: {_friendly_http_error(exc)}"
        ) from exc


@app.post("/api/faults/network")
def inject_network_fault(req: NetworkFaultRequest) -> dict[str, Any]:
    if req.action == "restore":
        ok = _restore_network_link(req.branch_id)
        if not ok:
            raise HTTPException(status_code=502, detail=f"Failed to restore link for {req.branch_id}")
        return {"branch_id": req.branch_id, "action": "restored"}

    try:
        pid, lid = _find_gns3_project_and_branch_link(req.branch_id)
        if req.action == "latency":
            payload = {"filters": {"delay": [req.delay_ms, req.jitter_ms]}, "suspend": False}
            detail = f"delay={req.delay_ms}ms +/-{req.jitter_ms}ms (one-way)"
        elif req.action == "loss":
            payload = {"filters": {"packet_loss": [req.packet_loss_pct]}, "suspend": False}
            detail = f"packet_loss={req.packet_loss_pct}%"
        else:
            payload = {"filters": {}, "suspend": True}
            detail = "link suspended (disconnect)"

        _gns3_put(f"/v2/projects/{pid}/links/{lid}", payload)
        with _LOCK:
            _ACTIVE_NET_FAULTS[req.branch_id] = {
                "action": req.action,
                "detail": detail,
                "started_utc": _utc_now(),
                "expires_mono": time.monotonic() + req.ttl_seconds,
                "ttl_seconds": req.ttl_seconds,
            }
        _log_event("network_fault", req.branch_id, f"{detail} (ttl={req.ttl_seconds}s)", "warn")
        return {"branch_id": req.branch_id, "action": req.action, "detail": detail}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/faults/service/stop")
def stop_service(req: ServiceFaultRequest) -> dict[str, Any]:
    if req.service not in ALLOWED_SERVICES:
        raise HTTPException(status_code=400, detail="Service not allowlisted.")
    proc = subprocess.run(
        [*COMPOSE_CMD, "stop", req.service],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0:
        raise HTTPException(
            status_code=502, detail=proc.stderr.strip() or f"Failed to stop {req.service}"
        )
    with _LOCK:
        _ACTIVE_SVC_FAULTS[req.service] = {
            "started_utc": _utc_now(),
            "expires_mono": time.monotonic() + req.ttl_seconds,
            "ttl_seconds": req.ttl_seconds,
        }
    _log_event(
        "service_stop",
        req.service,
        f"Stopped {req.service} (auto-start in {req.ttl_seconds}s)",
        "warn",
    )
    return {"service": req.service, "status": "stopped", "ttl_seconds": req.ttl_seconds}


@app.post("/api/faults/service/start")
def start_service(req: ServiceFaultRequest) -> dict[str, Any]:
    ok = _start_compose_service(req.service)
    if not ok:
        raise HTTPException(status_code=502, detail=f"Failed to start {req.service}")
    return {"service": req.service, "status": "started"}


@app.post("/api/restore-all")
def restore_all() -> dict[str, Any]:
    return _restore_all()


@app.post("/api/reconcile")
def reconcile_ledger() -> dict[str, Any]:
    sql = """
SELECT json_build_object(
  'total_accounts', (SELECT count(*) FROM accounts),
  'negative_balances', (SELECT count(*) FROM accounts WHERE balance < 0),
  'total_balance', (SELECT COALESCE(SUM(balance),0)::text FROM accounts),
  'credit_sum', (SELECT COALESCE(SUM(amount),0)::text FROM ledger_entries WHERE entry_direction='CREDIT'),
  'debit_sum', (SELECT COALESCE(SUM(amount),0)::text FROM ledger_entries WHERE entry_direction='DEBIT'),
  'unbalanced_transfers', (
    SELECT count(*) FROM (
      SELECT t.id FROM transactions t JOIN ledger_entries l ON l.transaction_id=t.id
      WHERE t.transaction_type='TRANSFER' GROUP BY t.id
      HAVING COALESCE(SUM(CASE WHEN l.entry_direction='DEBIT' THEN l.amount ELSE 0 END),0)
          <> COALESCE(SUM(CASE WHEN l.entry_direction='CREDIT' THEN l.amount ELSE 0 END),0)
         OR count(*) <> 2
    ) u
  ),
  'ledger_on_failed_tx', (SELECT count(*) FROM ledger_entries l JOIN transactions t ON t.id=l.transaction_id WHERE t.status <> 'COMPLETED'),
  'account_balance_mismatches', (
    SELECT count(*) FROM (
      SELECT a.id FROM accounts a LEFT JOIN ledger_entries l ON l.account_id=a.id
      GROUP BY a.id, a.balance
      HAVING a.balance <> COALESCE(SUM(CASE WHEN l.entry_direction='CREDIT' THEN l.amount ELSE -l.amount END), 0)
    ) m
  )
);
"""
    try:
        proc = subprocess.run(
            [
                *COMPOSE_CMD,
                "exec",
                "-T",
                "postgres",
                "sh",
                "-c",
                'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tA',
            ],
            cwd=REPO_ROOT,
            input=sql,
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or "psql failed")
        data = json.loads(proc.stdout.strip())
        data["balanced"] = (
            data["negative_balances"] == 0
            and data["unbalanced_transfers"] == 0
            and data["ledger_on_failed_tx"] == 0
            and data["account_balance_mismatches"] == 0
        )
        _log_event(
            "reconcile",
            "DB",
            f"balanced={data['balanced']} accounts={data['total_accounts']} "
            f"total={data['total_balance']}",
            "ok" if data["balanced"] else "error",
        )
        return data
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
