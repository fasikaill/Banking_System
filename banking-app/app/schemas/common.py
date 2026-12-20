"""Shared schema types and exact Decimal money validators."""

from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import AfterValidator, BeforeValidator

BranchId = Literal["BR-01", "BR-02", "BR-03", "BR-04", "BR-05", "HO-01"]
Channel = Literal["BRANCH", "ATM", "POS", "API"]
AccountStatus = Literal["ACTIVE", "FROZEN", "CLOSED"]
TransactionType = Literal["DEPOSIT", "WITHDRAWAL", "TRANSFER"]
TransactionStatus = Literal["COMPLETED", "FAILED"]
LedgerDirection = Literal["DEBIT", "CREDIT"]

MAX_MONEY_AMOUNT = Decimal("1000000000.00")


def _parse_money_value(value: object) -> Decimal:
    """Parse monetary input without silent float precision loss."""
    if isinstance(value, bool):
        raise ValueError("Monetary amount cannot be a boolean.")
    if isinstance(value, float):
        raise ValueError(
            "Monetary amount must be provided as a decimal string or integer, not a float."
        )
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, (int, str)):
        try:
            dec = Decimal(str(value).strip())
        except InvalidOperation as exc:
            raise ValueError("Invalid decimal monetary amount.") from exc
    else:
        raise ValueError("Invalid monetary amount type.")

    if not dec.is_finite():
        raise ValueError("Monetary amount must be finite.")

    exponent = dec.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        raise ValueError("Monetary amount cannot have more than 2 decimal places.")

    return dec.quantize(Decimal("0.01"))


def _validate_positive_amount(value: Decimal) -> Decimal:
    if value <= Decimal("0.00"):
        raise ValueError("Monetary amount must be greater than zero.")
    if value > MAX_MONEY_AMOUNT:
        raise ValueError("Monetary amount exceeds maximum lab limit.")
    return value


def _validate_non_negative_amount(value: Decimal) -> Decimal:
    if value < Decimal("0.00"):
        raise ValueError("Monetary amount cannot be negative.")
    if value > MAX_MONEY_AMOUNT:
        raise ValueError("Monetary amount exceeds maximum lab limit.")
    return value


PositiveMoney = Annotated[
    Decimal,
    BeforeValidator(_parse_money_value),
    AfterValidator(_validate_positive_amount),
]

NonNegativeMoney = Annotated[
    Decimal,
    BeforeValidator(_parse_money_value),
    AfterValidator(_validate_non_negative_amount),
]
