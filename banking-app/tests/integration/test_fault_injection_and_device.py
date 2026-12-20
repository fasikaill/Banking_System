"""Tests for 5-branch expansion, device_id persistence, and safe lab fault injection."""

import uuid
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.seed import seed_synthetic_accounts
from app.models.account import Account
from app.models.ledger_entry import LedgerEntry
from app.models.transaction import Transaction
from app.observability.faults import reset_fault_state


def test_branch_04_and_05_with_device_id_persist_and_seed(
    db_session: Session, client: TestClient
) -> None:
    created = seed_synthetic_accounts(db_session, count=25, random_seed=1234)
    assert created == 25
    branches = set(db_session.scalars(select(Account.branch_id)).all())
    assert {"BR-01", "BR-02", "BR-03", "BR-04", "BR-05"}.issubset(branches)
    db_session.commit()

    acct = client.post(
        "/api/v1/accounts",
        json={"full_name": "Branch 5 Customer", "branch_id": "BR-05", "initial_balance": "200.00"},
    )
    assert acct.status_code == 201
    acct_id = acct.json()["account_id"]

    dep = client.post(
        "/api/v1/transactions/deposit",
        json={
            "account_id": acct_id,
            "amount": "50.00",
            "branch_id": "BR-05",
            "device_id": "BR-05-T2",
            "channel": "BRANCH",
        },
        headers={"X-Device-ID": "BR-05-T2", "Idempotency-Key": "dev-dep-br05-1"},
    )
    assert dep.status_code == 201
    body = dep.json()
    assert body["branch_id"] == "BR-05"
    assert body["device_id"] == "BR-05-T2"

    db_session.expire_all()
    stored_tx = db_session.get(Transaction, uuid.UUID(body["transaction_id"]))
    assert stored_tx is not None
    assert stored_tx.device_id == "BR-05-T2"


def test_fault_control_disabled_by_default(client: TestClient, monkeypatch) -> None:
    monkeypatch.delenv("LAB_FAULT_CONTROL_ENABLED", raising=False)
    get_settings.cache_clear()
    try:
        resp = client.get("/admin/faults")
        assert resp.status_code == 404
    finally:
        reset_fault_state()
        get_settings.cache_clear()


def test_injected_error_aborts_pre_commit_preserving_ledger(
    client: TestClient, db_session: Session, monkeypatch
) -> None:
    monkeypatch.setenv("LAB_FAULT_CONTROL_ENABLED", "true")
    get_settings.cache_clear()
    try:
        acct = client.post(
            "/api/v1/accounts",
            json={
                "full_name": "Fault Integrity",
                "branch_id": "BR-04",
                "initial_balance": "100.00",
            },
        )
        assert acct.status_code == 201
        acct_id = acct.json()["account_id"]

        before_ledgers = db_session.scalar(select(func.count()).select_from(LedgerEntry))
        db_session.commit()

        upd = client.post(
            "/admin/faults",
            json={
                "error_rate": 1.0,
                "error_status": 503,
                "branch_filter": "BR-04",
                "ttl_seconds": 30,
            },
        )
        assert upd.status_code == 200
        assert upd.json()["enabled"] is True

        failed = client.post(
            "/api/v1/transactions/withdrawal",
            json={
                "account_id": acct_id,
                "amount": "25.00",
                "branch_id": "BR-04",
                "device_id": "BR-04-ATM1",
                "channel": "ATM",
            },
            headers={"Idempotency-Key": "fault-wd-1"},
        )
        assert failed.status_code == 503
        assert failed.json()["error_code"] == "INJECTED_API_ERROR"

        assert client.get("/health/live").status_code == 200

        db_session.expire_all()
        after_ledgers = db_session.scalar(select(func.count()).select_from(LedgerEntry))
        db_session.commit()
        assert after_ledgers == before_ledgers

        bal = client.get(f"/api/v1/accounts/{acct_id}/balance")
        assert bal.status_code == 200
        assert Decimal(str(bal.json()["balance"])) == Decimal("100.00")

        metrics = client.get("/metrics").text
        assert (
            'banking_transactions_total{branch_id="BR-04",channel="ATM",outcome="FAILED",transaction_type="WITHDRAWAL"}'
            in metrics
        )
        assert "banking_device_transactions_total" in metrics

        assert client.post("/admin/faults/reset").status_code == 200
        ok = client.post(
            "/api/v1/transactions/withdrawal",
            json={
                "account_id": acct_id,
                "amount": "25.00",
                "branch_id": "BR-04",
                "device_id": "BR-04-ATM1",
                "channel": "ATM",
            },
            headers={"Idempotency-Key": "fault-wd-2"},
        )
        assert ok.status_code == 201
        bal2 = client.get(f"/api/v1/accounts/{acct_id}/balance")
        assert Decimal(str(bal2.json()["balance"])) == Decimal("75.00")
    finally:
        reset_fault_state()
        get_settings.cache_clear()
