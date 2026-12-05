"""Unit tests for Pydantic schemas and exact Decimal money validation."""

import uuid
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas.account import AccountCreateRequest
from app.schemas.transaction import DepositRequest, TransferRequest, WithdrawalRequest


def test_account_create_accepts_exact_decimal_string() -> None:
    req = AccountCreateRequest(
        full_name="  Abebe Lab  ",
        branch_id="BR-01",
        currency="etb",
        initial_balance="1250.50",
    )
    assert req.full_name == "Abebe Lab"
    assert req.currency == "ETB"
    assert req.initial_balance == Decimal("1250.50")


@pytest.mark.parametrize(
    "bad_amount", [0, "0.00", "-10.00", 10.5, "10.123", "NaN", "Infinity", True]
)
def test_transaction_schemas_reject_invalid_amounts(bad_amount) -> None:
    with pytest.raises(ValidationError):
        DepositRequest(
            account_id=uuid.uuid4(),
            amount=bad_amount,
            branch_id="BR-01",
            channel="BRANCH",
        )


def test_transfer_rejects_same_source_and_destination() -> None:
    acct_id = uuid.uuid4()
    with pytest.raises(ValidationError):
        TransferRequest(
            source_account_id=acct_id,
            destination_account_id=acct_id,
            amount="100.00",
            branch_id="BR-02",
            channel="ATM",
        )


def test_withdrawal_rejects_unknown_branch_or_channel() -> None:
    with pytest.raises(ValidationError):
        WithdrawalRequest(
            account_id=uuid.uuid4(),
            amount="50.00",
            branch_id="BR-99",  # type: ignore[arg-type]
            channel="BRANCH",
        )
    with pytest.raises(ValidationError):
        WithdrawalRequest(
            account_id=uuid.uuid4(),
            amount="50.00",
            branch_id="BR-01",
            channel="CRYPTO",  # type: ignore[arg-type]
        )
