"""Unit tests for Phase 6 failure-experiment harness safety and failure handling."""

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import run_failure_experiments as rfe  # noqa: E402


def test_experiment_succeeds_when_alert_fires_and_service_recovers(monkeypatch) -> None:
    commands: list[list[str]] = []

    def _fake_run(cmd, **_kwargs):
        commands.append(cmd)
        return MagicMock(stdout="", returncode=0)

    monkeypatch.setattr(rfe.subprocess, "run", _fake_run)
    monkeypatch.setattr(rfe, "_poll_alert_state", lambda _u, _a: "firing")

    class _FakeResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(rfe.urllib.request, "urlopen", lambda *_a, **_k: _FakeResp())
    monkeypatch.setattr(rfe.time, "sleep", lambda _s: None)

    result = rfe.run_docker_service_fault(
        service="api",
        alert_name="BankingAPIUnavailableOrHighErrorRate",
        prom_url="http://127.0.0.1:9090",
        api_url="http://127.0.0.1:8000",
        hold_seconds=0,
        timeout_seconds=10,
        poll_interval_seconds=0.01,
    )

    assert result["passed"] is True
    assert result["failure_reasons"] == []
    assert result["mttd_seconds"] is not None
    assert result["service_recovery_seconds"] is not None
    assert ["docker", "compose", "stop", "api"] in commands
    assert ["docker", "compose", "start", "api"] in commands


def test_experiment_fails_on_missing_alert_and_still_restores_service(monkeypatch) -> None:
    commands: list[list[str]] = []

    def _fake_run(cmd, **_kwargs):
        commands.append(cmd)
        return MagicMock(stdout="", returncode=0)

    monkeypatch.setattr(rfe.subprocess, "run", _fake_run)
    monkeypatch.setattr(rfe, "_poll_alert_state", lambda _u, _a: "inactive")

    class _FakeResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(rfe.urllib.request, "urlopen", lambda *_a, **_k: _FakeResp())
    monkeypatch.setattr(rfe.time, "sleep", lambda _s: None)

    result = rfe.run_docker_service_fault(
        service="postgres",
        alert_name="PostgreSQLUnavailable",
        prom_url="http://127.0.0.1:9090",
        api_url="http://127.0.0.1:8000",
        hold_seconds=0,
        timeout_seconds=0,
        poll_interval_seconds=0.01,
    )

    assert result["passed"] is False
    assert result["alert_fired_utc"] is None
    assert any("did not reach 'firing'" in msg for msg in result["failure_reasons"])
    assert ["docker", "compose", "start", "postgres"] in commands


def test_experiment_fails_on_unsuccessful_recovery(monkeypatch) -> None:
    commands: list[list[str]] = []

    def _fake_run(cmd, **_kwargs):
        commands.append(cmd)
        return MagicMock(stdout="", returncode=0)

    monkeypatch.setattr(rfe.subprocess, "run", _fake_run)
    monkeypatch.setattr(rfe, "_poll_alert_state", lambda _u, _a: "firing")

    def _always_fail_urlopen(*_a, **_k):
        raise OSError("connection refused")

    monkeypatch.setattr(rfe.urllib.request, "urlopen", _always_fail_urlopen)
    monkeypatch.setattr(rfe.time, "sleep", lambda _s: None)

    # Make ready_deadline expire immediately after first loop check
    ticks = iter([0.0, 0.0, 0.1, 0.2, 5.0, 5.0, 100.0, 100.0])
    monkeypatch.setattr(rfe.time, "monotonic", lambda: next(ticks, 200.0))

    result = rfe.run_docker_service_fault(
        service="api",
        alert_name="BankingAPIUnavailableOrHighErrorRate",
        prom_url="http://127.0.0.1:9090",
        api_url="http://127.0.0.1:8000",
        hold_seconds=0,
        timeout_seconds=1,
        poll_interval_seconds=0.01,
    )

    assert result["passed"] is False
    assert result["service_restored_utc"] is None
    assert any("did not pass /health/ready" in msg for msg in result["failure_reasons"])
    assert ["docker", "compose", "start", "api"] in commands


def test_main_exits_nonzero_when_experiment_fails(monkeypatch) -> None:
    monkeypatch.setattr(
        rfe,
        "run_docker_service_fault",
        lambda **_k: {"passed": False, "failure_reasons": ["alert timeout"]},
    )
    monkeypatch.setattr(sys, "argv", ["run_failure_experiments.py", "--scenario", "api-outage"])
    with pytest.raises(SystemExit) as exc_info:
        rfe.main()
    assert exc_info.value.code == 1
