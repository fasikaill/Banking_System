"""Transaction and ledger entry schemas."""

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.common import (
    BranchId,
    Channel,
    LedgerDirection,
    PositiveMoney,
    TransactionStatus,
    TransactionType,
)


class _BaseTransactionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: PositiveMoney
    branch_id: BranchId
    device_id: str | None = Field(
        default=None, min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$"
    )
    channel: Channel = "API"
    currency: str = Field(default="ETB", min_length=3, max_length=3)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned.isalpha() or len(cleaned) != 3:
            raise ValueError("currency must be a 3-letter ISO-style code.")
        return cleaned


class DepositRequest(_BaseTransactionRequest):
    """Request payload to deposit synthetic funds into an account."""

    account_id: uuid.UUID


class WithdrawalRequest(_BaseTransactionRequest):
    """Request payload to withdraw synthetic funds from an account."""

    account_id: uuid.UUID


class TransferRequest(_BaseTransactionRequest):
    """Request payload to atomically transfer synthetic funds between accounts."""

    source_account_id: uuid.UUID
    destination_account_id: uuid.UUID

    @model_validator(mode="after")
    def validate_distinct_accounts(self) -> "TransferRequest":
        if self.source_account_id == self.destination_account_id:
            raise ValueError("source_account_id and destination_account_id must be different.")
        return self


class LedgerEntryResponse(BaseModel):
    """Single directional ledger entry."""

    ledger_entry_id: uuid.UUID
    account_id: uuid.UUID
    entry_direction: LedgerDirection
    amount: Decimal
    currency: str
    created_at: datetime


class TransactionResponse(BaseModel):
    """Transaction result and associated ledger entries."""

    transaction_id: uuid.UUID
    transaction_type: TransactionType
    status: TransactionStatus
    amount: Decimal
    currency: str
    source_account_id: uuid.UUID | None
    destination_account_id: uuid.UUID | None
    branch_id: BranchId
    device_id: str | None = None
    channel: Channel
    correlation_id: str
    failure_code: str | None = None
    failure_message: str | None = None
    created_at: datetime
    completed_at: datetime | None = None
    ledger_entries: list[LedgerEntryResponse] = Field(default_factory=list)
