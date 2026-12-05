"""Integration tests for health, readiness, metrics, correlation IDs, and logs."""

import json
import logging

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError


def test_health_live_and_ready(client: TestClient) -> None:
    live = client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"

    ready = client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
    assert ready.json()["database"] == "up"


def test_health_ready_returns_503_when_database_fails(client: TestClient) -> None:
    from app.db.session import get_db

    class BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise SQLAlchemyError("simulated db outage")

    def _broken_db():
        yield BrokenSession()

    original_override = client.app.dependency_overrides[get_db]
    client.app.dependency_overrides[get_db] = _broken_db
    try:
        resp = client.get("/health/ready")
        assert resp.status_code == 503
        assert resp.json()["status"] == "not_ready"
        assert resp.json()["database"] == "down"
    finally:
        client.app.dependency_overrides[get_db] = original_override


def test_metrics_and_correlation_id_and_structured_logs(client: TestClient, caplog) -> None:
    caplog.set_level(logging.INFO)
    corr_id = "lab-corr-001"
    acct = client.post(
        "/api/v1/accounts",
        json={"full_name": "Obs Lab", "branch_id": "BR-01", "initial_balance": "100.00"},
        headers={"X-Correlation-ID": corr_id},
    )
    assert acct.status_code == 201
    assert acct.headers["X-Correlation-ID"] == corr_id
    acct_id = acct.json()["account_id"]

    dep = client.post(
        "/api/v1/transactions/deposit",
        json={"account_id": acct_id, "amount": "25.00", "branch_id": "BR-01", "channel": "BRANCH"},
        headers={"X-Correlation-ID": corr_id},
    )
    assert dep.status_code == 201

    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    body = metrics.text
    assert "http_requests_total" in body
    assert "http_request_duration_seconds" in body
    assert "http_requests_in_flight" in body
    assert "banking_transactions_total" in body
    assert "banking_transaction_duration_seconds" in body
    # Ensure high-cardinality identifiers never appear as Prometheus labels
    assert "correlation_id=" not in body
    assert "account_id=" not in body
    assert "transaction_id=" not in body

    # Verify structured JSON formatting on captured logger records
    from app.logging.json_logger import JsonLogFormatter

    formatter = JsonLogFormatter(service_name="banking-observability-api", environment="lab")
    matched = [
        json.loads(formatter.format(rec))
        for rec in caplog.records
        if getattr(rec, "correlation_id", None) == corr_id or corr_id in formatter.format(rec)
    ]
    assert len(matched) >= 1
    assert all("postgresql+psycopg" not in json.dumps(item) for item in matched)
