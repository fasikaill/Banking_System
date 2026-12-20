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
    assert "5-Branch Banking Observability" in ui.text

    blocked = client.get("/api/overview", headers={"Origin": "https://evil.example"})
    assert blocked.status_code == 403


def test_control_panel_rejects_unlisted_service_and_unknown_branch() -> None:
    client = TestClient(mod.app)
    bad_svc = client.post("/api/faults/service/stop", json={"service": "grafana"})
    assert bad_svc.status_code == 422

    bad_br = client.post("/api/faults/network", json={"branch_id": "BR-99", "action": "latency"})
    assert bad_br.status_code == 422
