"""Unit tests for the 25-device (3 tellers + 2 ATMs per branch) fleet simulator."""

import time

import httpx

from generator.fleet import BranchFleet, default_branch_devices, start_control_server
from generator.metrics import (
    TRAFFIC_GENERATOR_DEVICE_REQUESTS_TOTAL,
    TRAFFIC_GENERATOR_REQUESTS_TOTAL,
)


def _mock_transport(_device):
    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/accounts":
            return httpx.Response(201, json={"account_id": f"acct-{id(request)}"})
        if request.url.path.endswith("/balance"):
            return httpx.Response(200, json={"balance": "500.00"})
        return httpx.Response(
            201,
            json={"transaction_id": "00000000-0000-0000-0000-000000000099", "status": "COMPLETED"},
        )

    return httpx.MockTransport(_handler)


def test_default_branch_devices_has_three_tellers_and_two_atms() -> None:
    all_ids = set()
    all_ips = set()
    for i in range(1, 6):
        devs = default_branch_devices(f"BR-0{i}", bind_ips=True)
        tellers = [d for d in devs if d.role == "teller" and d.channel == "BRANCH"]
        atms = [d for d in devs if d.role == "atm" and d.channel == "ATM"]
        assert len(tellers) == 3
        assert len(atms) == 2
        for d in devs:
            assert d.device_id not in all_ids
            assert d.source_ip not in all_ips
            all_ids.add(d.device_id)
            all_ips.add(d.source_ip)
    assert len(all_ids) == 25
    assert len(all_ips) == 25


def test_fleet_runs_and_control_api_works() -> None:
    devices = default_branch_devices("BR-04", default_rate=5.0, base_seed=777, bind_ips=False)
    fleet = BranchFleet(
        branch_id="BR-04",
        api_base_url="http://mock",
        devices=devices,
        accounts_per_branch=3,
        transport_factory=_mock_transport,
    )
    server = start_control_server(fleet, host="127.0.0.1", port=0)
    port = server.server_address[1]
    fleet.start()
    try:
        time.sleep(0.9)
        status = httpx.get(f"http://127.0.0.1:{port}/status", timeout=3.0).json()
        assert status["branch_id"] == "BR-04"
        assert status["device_count"] == 5
        assert status["total_attempts"] >= 5
        assert all(d["attempts"] >= 1 for d in status["devices"])

        stopped = httpx.post(f"http://127.0.0.1:{port}/stop", timeout=3.0).json()
        assert stopped["enabled_count"] == 0

        dev_upd = httpx.post(
            f"http://127.0.0.1:{port}/device",
            json={"device_id": "BR-04-ATM1", "enabled": True, "rate_per_sec": 8.0},
            timeout=3.0,
        ).json()
        atm1 = next(d for d in dev_upd["devices"] if d["device_id"] == "BR-04-ATM1")
        assert atm1["enabled"] is True
        assert atm1["rate_per_sec"] == 8.0

        surged = httpx.post(
            f"http://127.0.0.1:{port}/surge",
            json={"multiplier": 2.0, "duration_seconds": 10.0},
            timeout=3.0,
        ).json()
        assert surged["surge_remaining_seconds"] > 0

        writes = httpx.get(f"http://127.0.0.1:{port}/recent-writes", timeout=3.0).json()
        assert writes["branch_id"] == "BR-04"
        assert len(writes["writes"]) >= 1
        assert writes["writes"][0]["device_id"].startswith("BR-04-")
    finally:
        fleet.stop()
        server.shutdown()


def test_device_metrics_avoid_unbounded_labels() -> None:
    forbidden = {"account_id", "transaction_id", "correlation_id", "customer_id"}
    assert forbidden.isdisjoint(set(TRAFFIC_GENERATOR_REQUESTS_TOTAL._labelnames))
    assert forbidden.isdisjoint(set(TRAFFIC_GENERATOR_DEVICE_REQUESTS_TOTAL._labelnames))


def test_fleet_starts_paused_with_control_api_reachable() -> None:
    devices = default_branch_devices("BR-01", default_rate=5.0, base_seed=123, bind_ips=False)
    for d in devices:
        d.enabled = False
    fleet = BranchFleet(
        branch_id="BR-01",
        api_base_url="http://mock",
        devices=devices,
        accounts_per_branch=2,
        transport_factory=_mock_transport,
    )
    server = start_control_server(fleet, host="127.0.0.1", port=0)
    port = server.server_address[1]
    fleet.start()
    try:
        health = httpx.get(f"http://127.0.0.1:{port}/health", timeout=3.0)
        assert health.status_code == 200
        st = httpx.get(f"http://127.0.0.1:{port}/status", timeout=3.0).json()
        assert st["enabled_count"] == 0
        assert st["total_attempts"] == 0

        started = httpx.post(f"http://127.0.0.1:{port}/start", timeout=3.0).json()
        assert started["enabled_count"] == 5
        time.sleep(0.5)
        st2 = httpx.get(f"http://127.0.0.1:{port}/status", timeout=3.0).json()
        assert st2["total_attempts"] >= 1
    finally:
        fleet.stop()
        server.shutdown()
