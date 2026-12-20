"""Local web Experiment Control Panel for the 5-branch Banking Observability Lab.

Runs strictly on loopback (127.0.0.1:8080) on the workstation host — NO Docker
socket is ever mounted inside a container. Every injected fault enforces a
mandatory TTL watchdog so normal operation is always restored automatically.
"""

import atexit
import base64
import configparser
import os
import subprocess
import threading
import time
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

_LOCK = threading.Lock()
_ACTIVE_NET_FAULTS: dict[str, dict[str, Any]] = {}
_ACTIVE_SVC_FAULTS: dict[str, dict[str, Any]] = {}
_EXPERIMENT_LOG: list[dict[str, Any]] = []


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _log_event(kind: str, target: str, detail: str) -> None:
    with _LOCK:
        _EXPERIMENT_LOG.insert(0, {"timestamp": _utc_now(), "kind": kind, "target": target, "detail": detail})
        del _EXPERIMENT_LOG[40:]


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


def _gns3_get(path: str) -> Any:
    with httpx.Client(timeout=8.0, headers=_gns3_headers()) as client:
        r = client.get(f"{GNS3_SERVER}{path}")
        r.raise_for_status()
        return r.json()


def _gns3_put(path: str, payload: dict[str, Any]) -> Any:
    with httpx.Client(timeout=10.0, headers=_gns3_headers()) as client:
        r = client.put(f"{GNS3_SERVER}{path}", json=payload)
        r.raise_for_status()
        return r.json()


def _find_gns3_project_and_branch_link(branch_id: str) -> tuple[str, str]:
    router_name = BRANCH_ROUTER_MAP[branch_id]
    projects = _gns3_get("/v2/projects")
    # Prefer exact GNS3_PROJECT_NAME, fall back to bank-network-lab if present.
    proj = next((p for p in projects if p["name"] == GNS3_PROJECT_NAME), None)
    if proj is None:
        proj = next((p for p in projects if p["name"] == "bank-network-lab"), None)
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


def _restore_network_link(branch_id: str) -> None:
    try:
        pid, lid = _find_gns3_project_and_branch_link(branch_id)
        _gns3_put(f"/v2/projects/{pid}/links/{lid}", {"filters": {}, "suspend": False})
        with _LOCK:
            _ACTIVE_NET_FAULTS.pop(branch_id, None)
        _log_event("network_restore", branch_id, "Cleared link filters and resumed link")
    except Exception as exc:  # noqa: BLE001
        _log_event("network_restore_error", branch_id, str(exc))


def _start_compose_service(service: str) -> None:
    if service not in ALLOWED_SERVICES:
        return
    try:
        subprocess.run([*COMPOSE_CMD, "start", service], cwd=REPO_ROOT, check=True, timeout=60)
        with _LOCK:
            _ACTIVE_SVC_FAULTS.pop(service, None)
        _log_event("service_restore", service, f"Started Compose service '{service}'")
    except Exception as exc:  # noqa: BLE001
        _log_event("service_restore_error", service, str(exc))


def _restore_all() -> dict[str, Any]:
    results: dict[str, Any] = {}
    # 1. Reset API faults
    try:
        with httpx.Client(timeout=5.0) as client:
            r = client.post(f"{API_URL}/admin/faults/reset")
            results["api_faults"] = r.json() if r.status_code == 200 else {"status": r.status_code}
    except Exception as exc:  # noqa: BLE001
        results["api_faults_error"] = str(exc)

    # 2. Restore stopped Compose services
    with _LOCK:
        stopped_services = list(_ACTIVE_SVC_FAULTS.keys())
    for svc in stopped_services:
        _start_compose_service(svc)
    results["services_restored"] = stopped_services

    # 3. Restore all branch WAN links
    with _LOCK:
        net_branches = list(_ACTIVE_NET_FAULTS.keys())
    for bid in net_branches:
        _restore_network_link(bid)
    results["links_restored"] = net_branches
    _log_event("restore_all", "ALL", "Restored API faults, services, and WAN links")
    return results


def _watchdog_loop() -> None:
    while True:
        time.sleep(2.0)
        now = time.monotonic()
        with _LOCK:
            expired_net = [b for b, meta in _ACTIVE_NET_FAULTS.items() if now >= meta["expires_mono"]]
            expired_svc = [s for s, meta in _ACTIVE_SVC_FAULTS.items() if now >= meta["expires_mono"]]
        for b in expired_net:
            _restore_network_link(b)
        for s in expired_svc:
            _start_compose_service(s)


_WATCHDOG = threading.Thread(target=_watchdog_loop, name="lab-fault-watchdog", daemon=True)
_WATCHDOG.start()
atexit.register(_restore_all)

app = FastAPI(title="Banking Lab Experiment Control Panel", version="1.0.0")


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
    delay_ms: int = Field(default=350, ge=0, le=2000)
    jitter_ms: int = Field(default=10, ge=0, le=500)
    packet_loss_pct: int = Field(default=25, ge=0, le=100)
    ttl_seconds: float = Field(default=150.0, ge=10.0, le=300.0)


class ServiceFaultRequest(BaseModel):
    service: Literal["api", "postgres"]
    ttl_seconds: float = Field(default=120.0, ge=15.0, le=240.0)


@app.get("/")
def serve_ui() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/overview")
def overview() -> dict[str, Any]:
    branches: dict[str, Any] = {}
    with httpx.Client(timeout=2.5) as client:
        for bid, base in BRANCH_CONTROLS.items():
            try:
                r = client.get(f"{base}/status")
                branches[bid] = {"online": r.status_code == 200, "data": r.json() if r.status_code == 200 else None}
            except httpx.HTTPError as exc:
                branches[bid] = {"online": False, "error": type(exc).__name__}

        api_faults: dict[str, Any] = {"available": False}
        try:
            r = client.get(f"{API_URL}/admin/faults")
            if r.status_code == 200:
                api_faults = {"available": True, **r.json()}
        except httpx.HTTPError as exc:
            api_faults = {"available": False, "error": type(exc).__name__}

        alerts: list[dict[str, Any]] = []
        targets_up = 0
        targets_total = 0
        try:
            ar = client.get(f"{PROM_URL}/api/v1/alerts")
            if ar.status_code == 200:
                for a in ar.json().get("data", {}).get("alerts", []):
                    alerts.append(
                        {
                            "alertname": a.get("labels", {}).get("alertname"),
                            "severity": a.get("labels", {}).get("severity"),
                            "branch_id": a.get("labels", {}).get("branch_id", "global"),
                            "state": a.get("state"),
                            "summary": a.get("annotations", {}).get("summary"),
                        }
                    )
            tr = client.get(f"{PROM_URL}/api/v1/targets")
            if tr.status_code == 200:
                active = tr.json().get("data", {}).get("activeTargets", [])
                targets_total = len(active)
                targets_up = sum(1 for t in active if t.get("health") == "up")
        except httpx.HTTPError:
            pass

    now = time.monotonic()
    with _LOCK:
        net_faults = {
            k: {**v, "remaining_seconds": max(0.0, round(v["expires_mono"] - now, 1))}
            for k, v in _ACTIVE_NET_FAULTS.items()
        }
        svc_faults = {
            k: {**v, "remaining_seconds": max(0.0, round(v["expires_mono"] - now, 1))}
            for k, v in _ACTIVE_SVC_FAULTS.items()
        }
        events = list(_EXPERIMENT_LOG[:15])

    return {
        "timestamp_utc": _utc_now(),
        "prometheus": {"targets_up": targets_up, "targets_total": targets_total, "alerts": alerts},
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
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Branch {branch_id} unreachable: {exc}") from exc


@app.post("/api/traffic/start-all")
def start_all_traffic() -> dict[str, Any]:
    res = {}
    for bid in BRANCH_CONTROLS:
        try:
            res[bid] = {"ok": True, "enabled_count": _branch_post(bid, "/start")["enabled_count"]}
        except HTTPException as exc:
            res[bid] = {"ok": False, "error": exc.detail}
    _log_event("traffic_start", "ALL", "Enabled all branch tellers and ATMs")
    return res


@app.post("/api/traffic/stop-all")
def stop_all_traffic() -> dict[str, Any]:
    res = {}
    for bid in BRANCH_CONTROLS:
        try:
            res[bid] = {"ok": True, "enabled_count": _branch_post(bid, "/stop")["enabled_count"]}
        except HTTPException as exc:
            res[bid] = {"ok": False, "error": exc.detail}
    _log_event("traffic_stop", "ALL", "Paused all branch tellers and ATMs")
    return res


@app.post("/api/traffic/branch/{branch_id}/start")
def start_branch(branch_id: str) -> dict[str, Any]:
    out = _branch_post(branch_id, "/start")
    _log_event("traffic_start", branch_id, "Started branch devices")
    return out


@app.post("/api/traffic/branch/{branch_id}/stop")
def stop_branch(branch_id: str) -> dict[str, Any]:
    out = _branch_post(branch_id, "/stop")
    _log_event("traffic_stop", branch_id, "Stopped branch devices")
    return out


@app.post("/api/traffic/branch/{branch_id}/rate")
def set_branch_rate(branch_id: str, req: RateRequest) -> dict[str, Any]:
    out = _branch_post(branch_id, "/rate", req.model_dump())
    _log_event("traffic_rate", branch_id, f"rate={req.rate_per_sec}/s device={req.device_id or 'ALL'}")
    return out


@app.post("/api/traffic/device")
def update_device(req: DeviceToggleRequest) -> dict[str, Any]:
    out = _branch_post(req.branch_id, "/device", req.model_dump(exclude={"branch_id"}))
    _log_event("device_update", req.device_id, f"enabled={req.enabled} rate={req.rate_per_sec}")
    return out


@app.post("/api/traffic/surge")
def trigger_surge(req: SurgeRequest) -> dict[str, Any]:
    targets = list(BRANCH_CONTROLS.keys()) if req.branch_id == "ALL" else [req.branch_id]
    res = {}
    for bid in targets:
        try:
            res[bid] = {"ok": True, **_branch_post(bid, "/surge", {"multiplier": req.multiplier, "duration_seconds": req.duration_seconds})}
        except HTTPException as exc:
            res[bid] = {"ok": False, "error": exc.detail}
    _log_event("surge", req.branch_id, f"x{req.multiplier} for {req.duration_seconds}s")
    return res


@app.post("/api/faults/api")
def inject_api_fault(req: ApiFaultRequest) -> dict[str, Any]:
    try:
        with httpx.Client(timeout=5.0) as client:
            r = client.post(f"{API_URL}/admin/faults", json=req.model_dump())
            r.raise_for_status()
            _log_event(
                "api_fault",
                req.branch_filter or "ALL",
                f"err={req.error_rate} status={req.error_status} timeout={req.timeout_rate} lat={req.latency_ms}ms ttl={req.ttl_seconds}s",
            )
            return r.json()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"API fault hook failed: {exc}") from exc


@app.post("/api/faults/api/reset")
def reset_api_fault() -> dict[str, Any]:
    try:
        with httpx.Client(timeout=5.0) as client:
            r = client.post(f"{API_URL}/admin/faults/reset")
            r.raise_for_status()
            _log_event("api_fault_reset", "ALL", "Reset API faults")
            return r.json()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"API fault reset failed: {exc}") from exc


@app.post("/api/faults/network")
def inject_network_fault(req: NetworkFaultRequest) -> dict[str, Any]:
    if req.action == "restore":
        _restore_network_link(req.branch_id)
        return {"branch_id": req.branch_id, "action": "restored"}

    try:
        pid, lid = _find_gns3_project_and_branch_link(req.branch_id)
        if req.action == "latency":
            payload = {"filters": {"delay": [req.delay_ms, req.jitter_ms]}, "suspend": False}
            detail = f"delay={req.delay_ms}ms +/-{req.jitter_ms}ms"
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
        _log_event("network_fault", req.branch_id, f"{detail} (ttl={req.ttl_seconds}s)")
        return {"branch_id": req.branch_id, "action": req.action, "detail": detail}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/faults/service/stop")
def stop_service(req: ServiceFaultRequest) -> dict[str, Any]:
    if req.service not in ALLOWED_SERVICES:
        raise HTTPException(status_code=400, detail="Service not allowlisted.")
    subprocess.run([*COMPOSE_CMD, "stop", req.service], cwd=REPO_ROOT, check=True, timeout=60)
    with _LOCK:
        _ACTIVE_SVC_FAULTS[req.service] = {
            "started_utc": _utc_now(),
            "expires_mono": time.monotonic() + req.ttl_seconds,
            "ttl_seconds": req.ttl_seconds,
        }
    _log_event("service_stop", req.service, f"Stopped {req.service} (auto-start in {req.ttl_seconds}s)")
    return {"service": req.service, "status": "stopped", "ttl_seconds": req.ttl_seconds}


@app.post("/api/faults/service/start")
def start_service(req: ServiceFaultRequest) -> dict[str, Any]:
    _start_compose_service(req.service)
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
            [*COMPOSE_CMD, "exec", "-T", "postgres", "sh", "-c", 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tA'],
            cwd=REPO_ROOT,
            input=sql,
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or "psql failed")
        import json
        data = json.loads(proc.stdout.strip())
        data["balanced"] = (
            data["negative_balances"] == 0
            and data["unbalanced_transfers"] == 0
            and data["ledger_on_failed_tx"] == 0
            and data["account_balance_mismatches"] == 0
        )
        _log_event("reconcile", "DB", f"balanced={data['balanced']} accounts={data['total_accounts']}")
        return data
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
