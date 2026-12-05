"""Account request and response schemas."""

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import AccountStatus, BranchId, NonNegativeMoney


class AccountCreateRequest(BaseModel):
    """Create a synthetic customer and bank account for lab testing."""

    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=2, max_length=120)
    branch_id: BranchId
    currency: str = Field(default="ETB", min_length=3, max_length=3)
    initial_balance: NonNegativeMoney = Field(default=Decimal("0.00"))
    customer_number: str | None = Field(
        default=None, min_length=4, max_length=32, pattern=r"^[A-Za-z0-9_-]+$"
    )
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("full_name")
    @classmethod
    def strip_full_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("full_name must contain at least 2 non-whitespace characters.")
        return cleaned

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned.isalpha() or len(cleaned) != 3:
            raise ValueError("currency must be a 3-letter ISO-style code.")
        return cleaned


class AccountResponse(BaseModel):
    """Account metadata safe for lab demonstration."""

    account_id: uuid.UUID
    account_number: str
    customer_id: uuid.UUID
    customer_number: str
    full_name: str
    branch_id: BranchId
    currency: str
    balance: Decimal
    status: AccountStatus
    created_at: datetime
    updated_at: datetime


class AccountBalanceResponse(BaseModel):
    """Current balance snapshot for an account."""

    account_id: uuid.UUID
    account_number: str
    branch_id: BranchId
    currency: str
    balance: Decimal
    status: AccountStatus
    as_of: datetime
