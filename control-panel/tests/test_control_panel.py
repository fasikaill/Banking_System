"""Unit tests for the local Experiment Control Panel."""

import importlib.util
import sys
from pathlib import Path

from fastapi.testclient import TestClient

CTRL_PATH = Path(__file__).resolve().parents[1] / "app.py"
spec = importlib.util.spec_from_file_location("control_panel_app", CTRL_PATH)
assert spec is not None and spec.loader is not None
mod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = mod
spec.loader.exec_module(mod)


def test_control_panel_serves_ui_and_blocks_foreign_origin() -> None:
    client = TestClient(mod.app)
    ui = client.get("/")
    assert ui.status_code == 200
    assert "Monitoring" in ui.text and "Restore Normal Operation" in ui.text

    blocked = client.get("/api/overview", headers={"Origin": "https://evil.example"})
    assert blocked.status_code == 403


def test_control_panel_rejects_unlisted_service_unknown_branch_and_empty_fault() -> None:
    client = TestClient(mod.app)
    bad_svc = client.post("/api/faults/service/stop", json={"service": "grafana"})
    assert bad_svc.status_code == 422

    bad_br = client.post("/api/faults/network", json={"branch_id": "BR-99", "action": "latency"})
    assert bad_br.status_code == 422

    empty_fault = client.post(
        "/api/faults/api", json={"error_rate": 0.0, "timeout_rate": 0.0, "latency_ms": 0}
    )
    assert empty_fault.status_code == 400


def test_control_panel_reports_disabled_fault_api_clearly(monkeypatch) -> None:
    class _FakeResp:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload

        def json(self) -> dict:
            return self._payload

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url: str, **_kwargs):
            if url.endswith("/health/ready"):
                return _FakeResp(200, {"status": "ready", "database": "up"})
            if url.endswith("/admin/faults"):
                return _FakeResp(404, {"detail": "Lab fault control is disabled."})
            return _FakeResp(503, {})

        def post(self, url: str, **_kwargs):
            return _FakeResp(404, {"detail": "Lab fault control is disabled."})

    monkeypatch.setattr(mod.httpx, "Client", _FakeClient)
    api_health, db_health, api_faults = mod._poll_api_and_db()
    assert api_health["ready"] is True
    assert db_health["online"] is True
    assert api_faults["available"] is False
    assert api_faults["state"] == "disabled"
    assert "docker-compose.gns3.yml" in api_faults["error"]

    client = TestClient(mod.app)
    resp = client.post("/api/faults/api", json={"error_rate": 0.5})
    assert resp.status_code == 409
    assert "docker-compose.gns3.yml" in resp.json()["detail"]


def test_friendly_http_error_explains_port_9106() -> None:
    msg = mod._friendly_http_error(RuntimeError("[WinError 10061] refused"), port_hint="9106")
    assert "9106" in msg and "branch client" in msg.lower()
