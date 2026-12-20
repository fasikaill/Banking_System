"""Integration tests for synthetic account endpoints and seed script."""

from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.seed import seed_synthetic_accounts
from app.models.account import Account
from app.models.ledger_entry import LedgerEntry


def test_create_and_get_account_and_balance(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/accounts",
        json={
            "full_name": "Dawit Synthetic",
            "branch_id": "BR-01",
            "currency": "ETB",
            "initial_balance": "500.00",
            "customer_number": "CUST-TEST-001",
        },
    )
    assert resp.status_code == 201
    created = resp.json()
    assert created["balance"] == "500.00"
    assert created["currency"] == "ETB"
    assert created["branch_id"] == "BR-01"
    account_id = created["account_id"]

    meta_resp = client.get(f"/api/v1/accounts/{account_id}")
    assert meta_resp.status_code == 200
    assert meta_resp.json()["account_number"] == created["account_number"]

    bal_resp = client.get(f"/api/v1/accounts/{account_id}/balance")
    assert bal_resp.status_code == 200
    assert bal_resp.json()["balance"] == "500.00"


def test_reject_duplicate_customer_number_and_invalid_payload(client: TestClient) -> None:
    payload = {
        "full_name": "Meron Synthetic",
        "branch_id": "BR-02",
        "customer_number": "CUST-DUP-001",
    }
    first = client.post("/api/v1/accounts", json=payload)
    assert first.status_code == 201

    second = client.post("/api/v1/accounts", json=payload)
    assert second.status_code == 409
    assert second.json()["error_code"] == "DUPLICATE_CUSTOMER_NUMBER"

    invalid = client.post(
        "/api/v1/accounts",
        json={"full_name": "X", "branch_id": "BR-01"},
    )
    assert invalid.status_code == 422


def test_seed_creates_500_synthetic_accounts_and_is_safe_to_rerun(db_session: Session) -> None:
    created_first = seed_synthetic_accounts(db_session, count=500, random_seed=20261205)
    assert created_first == 500

    total_accounts = db_session.scalar(select(func.count()).select_from(Account))
    assert total_accounts == 500

    # Verify ledger reconciliation invariant across ALL 500 seeded accounts
    accounts = db_session.scalars(select(Account)).all()
    branch_counts = {"BR-01": 0, "BR-02": 0, "BR-03": 0, "BR-04": 0, "BR-05": 0}
    ledger_rows = db_session.execute(
        select(
            LedgerEntry.account_id,
            LedgerEntry.entry_direction,
            func.coalesce(func.sum(LedgerEntry.amount), 0),
        ).group_by(LedgerEntry.account_id, LedgerEntry.entry_direction)
    ).all()
    net_by_account: dict = {}
    for acct_id, direction, total in ledger_rows:
        delta = Decimal(total) if direction == "CREDIT" else -Decimal(total)
        net_by_account[acct_id] = net_by_account.get(acct_id, Decimal("0.00")) + delta

    for acct in accounts:
        branch_counts[acct.branch_id] += 1
        assert net_by_account.get(acct.id, Decimal("0.00")) == acct.balance

    assert all(count == 100 for count in branch_counts.values())

    # Rerunning seed must not create duplicates or fail
    created_second = seed_synthetic_accounts(db_session, count=500, random_seed=20261205)
    assert created_second == 0
    assert db_session.scalar(select(func.count()).select_from(Account)) == 500
