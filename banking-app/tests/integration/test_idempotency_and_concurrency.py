"""Integration tests for idempotency and concurrent transfer/withdrawal safety."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.ledger_entry import LedgerEntry


def _create_account(client: TestClient, name: str, branch: str, initial: str) -> str:
    resp = client.post(
        "/api/v1/accounts",
        json={"full_name": name, "branch_id": branch, "initial_balance": initial},
    )
    assert resp.status_code == 201
    return resp.json()["account_id"]


def test_idempotency_prevents_double_deposit_and_detects_payload_conflict(
    client: TestClient,
) -> None:
    acct_id = _create_account(client, "Idemp Lab", "BR-01", "100.00")
    key = f"dep-{uuid.uuid4()}"
    payload = {"account_id": acct_id, "amount": "50.00", "branch_id": "BR-01", "channel": "BRANCH"}

    first = client.post(
        "/api/v1/transactions/deposit", json=payload, headers={"Idempotency-Key": key}
    )
    assert first.status_code == 201
    assert first.headers["X-Idempotent-Replay"] == "false"

    second = client.post(
        "/api/v1/transactions/deposit", json=payload, headers={"Idempotency-Key": key}
    )
    assert second.status_code == 201
    assert second.headers["X-Idempotent-Replay"] == "true"
    assert second.json()["transaction_id"] == first.json()["transaction_id"]

    # Balance must only increase once
    assert client.get(f"/api/v1/accounts/{acct_id}/balance").json()["balance"] == "150.00"

    # Reusing same idempotency key with different amount must return 409 conflict
    conflict = client.post(
        "/api/v1/transactions/deposit",
        json={"account_id": acct_id, "amount": "75.00", "branch_id": "BR-01", "channel": "BRANCH"},
        headers={"Idempotency-Key": key},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error_code"] == "IDEMPOTENCY_KEY_CONFLICT"


def test_concurrent_withdrawals_never_overdraw(client: TestClient) -> None:
    acct_id = _create_account(client, "Concurrent Wdr", "BR-02", "100.00")

    def _attempt_withdraw(idx: int) -> int:
        resp = client.post(
            "/api/v1/transactions/withdrawal",
            json={"account_id": acct_id, "amount": "60.00", "branch_id": "BR-02", "channel": "ATM"},
            headers={"Idempotency-Key": f"cw-{idx}-{uuid.uuid4()}"},
        )
        return resp.status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(_attempt_withdraw, range(4)))

    assert statuses.count(201) == 1
    assert statuses.count(409) == 3
    assert client.get(f"/api/v1/accounts/{acct_id}/balance").json()["balance"] == "40.00"


def test_concurrent_bidirectional_transfers_preserve_total_balance_and_ledger(
    client: TestClient, db_session: Session
) -> None:
    acct_a = _create_account(client, "Alpha Lab", "BR-01", "500.00")
    acct_b = _create_account(client, "Beta Lab", "BR-03", "500.00")

    def _run_transfer(idx: int) -> int:
        src, dst = (acct_a, acct_b) if idx % 2 == 0 else (acct_b, acct_a)
        resp = client.post(
            "/api/v1/transactions/transfer",
            json={
                "source_account_id": src,
                "destination_account_id": dst,
                "amount": "25.00",
                "branch_id": "BR-01",
                "channel": "API",
            },
        )
        return resp.status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        statuses = list(pool.map(_run_transfer, range(10)))

    assert all(code == 201 for code in statuses)

    bal_a = Decimal(client.get(f"/api/v1/accounts/{acct_a}/balance").json()["balance"])
    bal_b = Decimal(client.get(f"/api/v1/accounts/{acct_b}/balance").json()["balance"])
    assert bal_a + bal_b == Decimal("1000.00")

    for acct_str, expected_bal in ((acct_a, bal_a), (acct_b, bal_b)):
        acct_uuid = uuid.UUID(acct_str)
        credits = db_session.scalar(
            select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(
                LedgerEntry.account_id == acct_uuid,
                LedgerEntry.entry_direction == "CREDIT",
            )
        )
        debits = db_session.scalar(
            select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(
                LedgerEntry.account_id == acct_uuid,
                LedgerEntry.entry_direction == "DEBIT",
            )
        )
        assert Decimal(credits) - Decimal(debits) == expected_bal

    total_db_balance = db_session.scalar(select(func.sum(Account.balance)))
    assert Decimal(total_db_balance) == Decimal("1000.00")
