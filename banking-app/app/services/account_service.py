"""Synthetic account creation and inquiry service."""

import logging
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.exceptions import (
    AccountNotFoundError,
    DuplicateResourceError,
    ValidationDomainError,
)
from app.logging.context import get_correlation_id, update_log_context
from app.models.account import Account
from app.models.customer import Customer
from app.models.idempotency_record import IdempotencyRecord
from app.models.ledger_entry import LedgerEntry
from app.models.transaction import Transaction
from app.schemas.account import (
    AccountBalanceResponse,
    AccountCreateRequest,
    AccountResponse,
)
from app.services.idempotency import (
    IdempotentResult,
    compute_request_hash,
    lookup_idempotency_record,
)

logger = logging.getLogger(__name__)


def _to_account_response(account: Account, customer: Customer) -> AccountResponse:
    return AccountResponse(
        account_id=account.id,
        account_number=account.account_number,
        customer_id=customer.id,
        customer_number=customer.customer_number,
        full_name=customer.full_name,
        branch_id=account.branch_id,  # type: ignore[arg-type]
        currency=account.currency,
        balance=account.balance.quantize(Decimal("0.01")),
        status=account.status,  # type: ignore[arg-type]
        created_at=account.created_at,
        updated_at=account.updated_at,
    )


def create_account(
    db: Session,
    payload: AccountCreateRequest,
    *,
    idempotency_key: str | None = None,
) -> IdempotentResult:
    """Create a synthetic customer, account, and optional opening deposit ledger entry."""
    settings = get_settings()
    if payload.currency != settings.default_currency:
        raise ValidationDomainError(
            error_code="UNSUPPORTED_CURRENCY",
            message=f"Only demo currency {settings.default_currency} is enabled.",
        )

    fingerprint_payload = payload.model_dump(exclude={"idempotency_key"}, mode="json")
    request_hash = compute_request_hash(fingerprint_payload)

    if idempotency_key:
        existing = lookup_idempotency_record(
            db,
            idempotency_key=idempotency_key,
            operation="CREATE_ACCOUNT",
            request_hash=request_hash,
        )
        if existing is not None:
            return IdempotentResult(
                status_code=existing.response_status,
                body=existing.response_body,
                replayed=True,
            )

    now = datetime.now(timezone.utc)
    customer_number = payload.customer_number or f"CUST-{uuid.uuid4().hex[:10].upper()}"
    account_number = f"ACC-{uuid.uuid4().hex[:12].upper()}"
    correlation_id = get_correlation_id() or str(uuid.uuid4())

    customer = Customer(
        id=uuid.uuid4(),
        customer_number=customer_number,
        full_name=payload.full_name,
        branch_id=payload.branch_id,
        created_at=now,
    )
    account = Account(
        id=uuid.uuid4(),
        account_number=account_number,
        customer_id=customer.id,
        branch_id=payload.branch_id,
        currency=payload.currency,
        balance=payload.initial_balance.quantize(Decimal("0.01")),
        status="ACTIVE",
        created_at=now,
        updated_at=now,
    )
    opening_tx_id: uuid.UUID | None = None
    try:
        db.add(customer)
        db.flush()
        db.add(account)
        db.flush()

        if payload.initial_balance > Decimal("0.00"):
            tx = Transaction(
                id=uuid.uuid4(),
                transaction_type="DEPOSIT",
                status="COMPLETED",
                amount=payload.initial_balance.quantize(Decimal("0.01")),
                currency=payload.currency,
                source_account_id=None,
                destination_account_id=account.id,
                branch_id=payload.branch_id,
                channel="API",
                idempotency_key=f"acct-open-{idempotency_key}" if idempotency_key else None,
                correlation_id=correlation_id,
                created_at=now,
                completed_at=now,
            )
            ledger = LedgerEntry(
                id=uuid.uuid4(),
                transaction_id=tx.id,
                account_id=account.id,
                entry_direction="CREDIT",
                amount=payload.initial_balance.quantize(Decimal("0.01")),
                currency=payload.currency,
                created_at=now,
            )
            db.add(tx)
            db.flush()
            db.add(ledger)
            opening_tx_id = tx.id

        response_model = _to_account_response(account, customer)
        response_body = jsonable_encoder(response_model)

        if idempotency_key:
            db.add(
                IdempotencyRecord(
                    id=uuid.uuid4(),
                    idempotency_key=idempotency_key,
                    operation="CREATE_ACCOUNT",
                    request_hash=request_hash,
                    response_status=201,
                    response_body=response_body,
                    transaction_id=opening_tx_id,
                    created_at=now,
                )
            )

        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if idempotency_key:
            replay = lookup_idempotency_record(
                db,
                idempotency_key=idempotency_key,
                operation="CREATE_ACCOUNT",
                request_hash=request_hash,
            )
            if replay is not None:
                return IdempotentResult(
                    status_code=replay.response_status,
                    body=replay.response_body,
                    replayed=True,
                )
        raise DuplicateResourceError(
            error_code="DUPLICATE_CUSTOMER_NUMBER",
            message="Customer number or account number already exists.",
        ) from exc

    update_log_context(branch_id=payload.branch_id, status="CREATED")
    logger.info("Created synthetic account.")
    return IdempotentResult(status_code=201, body=response_body, replayed=False)


def get_account(db: Session, account_id: uuid.UUID) -> AccountResponse:
    """Retrieve synthetic account metadata."""
    account = db.scalar(
        select(Account).options(joinedload(Account.customer)).where(Account.id == account_id)
    )
    if account is None:
        raise AccountNotFoundError()
    return _to_account_response(account, account.customer)


def get_account_balance(db: Session, account_id: uuid.UUID) -> AccountBalanceResponse:
    """Retrieve current account balance snapshot."""
    account = db.scalar(select(Account).where(Account.id == account_id))
    if account is None:
        raise AccountNotFoundError()
    return AccountBalanceResponse(
        account_id=account.id,
        account_number=account.account_number,
        branch_id=account.branch_id,  # type: ignore[arg-type]
        currency=account.currency,
        balance=account.balance.quantize(Decimal("0.01")),
        status=account.status,  # type: ignore[arg-type]
        as_of=datetime.now(timezone.utc),
    )
