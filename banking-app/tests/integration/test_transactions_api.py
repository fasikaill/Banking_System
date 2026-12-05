"""Integration tests for deposit, withdrawal, transfer, rollback, and ledger balance."""

import uuid
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.ledger_entry import LedgerEntry
from app.models.transaction import Transaction


def _create_account(client: TestClient, name: str, branch: str, initial: str) -> dict:
    resp = client.post(
        "/api/v1/accounts",
        json={"full_name": name, "branch_id": branch, "initial_balance": initial},
    )
    assert resp.status_code == 201
    return resp.json()


def test_deposit_and_withdrawal_happy_path(client: TestClient, db_session: Session) -> None:
    acct = _create_account(client, "Sara Lab", "BR-01", "100.00")
    acct_id = acct["account_id"]

    dep = client.post(
        "/api/v1/transactions/deposit",
        json={"account_id": acct_id, "amount": "250.25", "branch_id": "BR-01", "channel": "BRANCH"},
    )
    assert dep.status_code == 201
    dep_data = dep.json()
    assert dep_data["status"] == "COMPLETED"
    assert len(dep_data["ledger_entries"]) == 1
    assert dep_data["ledger_entries"][0]["entry_direction"] == "CREDIT"

    wdr = client.post(
        "/api/v1/transactions/withdrawal",
        json={"account_id": acct_id, "amount": "50.25", "branch_id": "BR-01", "channel": "ATM"},
    )
    assert wdr.status_code == 201
    assert wdr.json()["ledger_entries"][0]["entry_direction"] == "DEBIT"

    bal = client.get(f"/api/v1/accounts/{acct_id}/balance")
    assert bal.status_code == 200
    assert bal.json()["balance"] == "300.00"

    fetched_tx = client.get(f"/api/v1/transactions/{wdr.json()['transaction_id']}")
    assert fetched_tx.status_code == 200
    assert fetched_tx.json()["amount"] == "50.25"

    # Reconcile ledger entries against account balance
    acct_uuid = uuid.UUID(acct_id)
    credits = db_session.scalar(
        select(func.sum(LedgerEntry.amount)).where(
            LedgerEntry.account_id == acct_uuid,
            LedgerEntry.entry_direction == "CREDIT",
        )
    )
    debits = db_session.scalar(
        select(func.sum(LedgerEntry.amount)).where(
            LedgerEntry.account_id == acct_uuid,
            LedgerEntry.entry_direction == "DEBIT",
        )
    )
    assert Decimal(credits) - Decimal(debits) == Decimal("300.00")


def test_withdrawal_insufficient_funds_leaves_balance_and_ledger_unchanged(
    client: TestClient, db_session: Session
) -> None:
    acct = _create_account(client, "Biniyam Lab", "BR-02", "75.00")
    acct_id = acct["account_id"]

    resp = client.post(
        "/api/v1/transactions/withdrawal",
        json={"account_id": acct_id, "amount": "100.00", "branch_id": "BR-02", "channel": "POS"},
    )
    assert resp.status_code == 409
    assert resp.json()["error_code"] == "INSUFFICIENT_FUNDS"

    bal = client.get(f"/api/v1/accounts/{acct_id}/balance")
    assert bal.json()["balance"] == "75.00"

    failed_tx_count = db_session.scalar(
        select(func.count()).select_from(Transaction).where(Transaction.status == "FAILED")
    )
    assert failed_tx_count == 1
    debit_count = db_session.scalar(
        select(func.count()).select_from(LedgerEntry).where(LedgerEntry.entry_direction == "DEBIT")
    )
    assert debit_count == 0


def test_atomic_transfer_and_failed_transfer_rollback(
    client: TestClient, db_session: Session
) -> None:
    src = _create_account(client, "Sender Lab", "BR-01", "500.00")
    dst = _create_account(client, "Receiver Lab", "BR-03", "100.00")

    ok = client.post(
        "/api/v1/transactions/transfer",
        json={
            "source_account_id": src["account_id"],
            "destination_account_id": dst["account_id"],
            "amount": "150.00",
            "branch_id": "BR-01",
            "channel": "API",
        },
    )
    assert ok.status_code == 201
    entries = ok.json()["ledger_entries"]
    assert len(entries) == 2
    assert {e["entry_direction"] for e in entries} == {"DEBIT", "CREDIT"}

    assert client.get(f"/api/v1/accounts/{src['account_id']}/balance").json()["balance"] == "350.00"
    assert client.get(f"/api/v1/accounts/{dst['account_id']}/balance").json()["balance"] == "250.00"

    # Attempt transfer exceeding remaining balance -> must roll back both accounts
    fail = client.post(
        "/api/v1/transactions/transfer",
        json={
            "source_account_id": src["account_id"],
            "destination_account_id": dst["account_id"],
            "amount": "400.00",
            "branch_id": "BR-01",
            "channel": "API",
        },
    )
    assert fail.status_code == 409
    assert fail.json()["error_code"] == "INSUFFICIENT_FUNDS"
    assert client.get(f"/api/v1/accounts/{src['account_id']}/balance").json()["balance"] == "350.00"
    assert client.get(f"/api/v1/accounts/{dst['account_id']}/balance").json()["balance"] == "250.00"

    # Attempt transfer to missing account -> must roll back source account
    missing = client.post(
        "/api/v1/transactions/transfer",
        json={
            "source_account_id": src["account_id"],
            "destination_account_id": str(uuid.uuid4()),
            "amount": "50.00",
            "branch_id": "BR-01",
            "channel": "API",
        },
    )
    assert missing.status_code == 404
    assert client.get(f"/api/v1/accounts/{src['account_id']}/balance").json()["balance"] == "350.00"

    # Verify total balance across all accounts equals net ledger sum
    total_balance = db_session.scalar(select(func.sum(Account.balance)))
    assert Decimal(total_balance) == Decimal("600.00")
