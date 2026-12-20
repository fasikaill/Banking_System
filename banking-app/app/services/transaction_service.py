"""Atomic, concurrency-safe banking transaction service."""

import logging
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.exceptions import (
    AccountInactiveError,
    AccountNotFoundError,
    BankingError,
    InsufficientFundsError,
    TransactionNotFoundError,
    ValidationDomainError,
)
from app.logging.context import get_correlation_id, update_log_context
from app.models.account import Account
from app.models.idempotency_record import IdempotencyRecord
from app.models.ledger_entry import LedgerEntry
from app.models.transaction import Transaction
from app.observability.metrics import record_transaction_metrics
from app.schemas.transaction import (
    DepositRequest,
    LedgerEntryResponse,
    TransactionResponse,
    TransferRequest,
    WithdrawalRequest,
)
from app.services.idempotency import (
    IdempotentResult,
    compute_request_hash,
    lookup_idempotency_record,
)

logger = logging.getLogger(__name__)


def _to_transaction_response(
    tx: Transaction, ledger_entries: list[LedgerEntry]
) -> TransactionResponse:
    return TransactionResponse(
        transaction_id=tx.id,
        transaction_type=tx.transaction_type,  # type: ignore[arg-type]
        status=tx.status,  # type: ignore[arg-type]
        amount=tx.amount.quantize(Decimal("0.01")),
        currency=tx.currency,
        source_account_id=tx.source_account_id,
        destination_account_id=tx.destination_account_id,
        branch_id=tx.branch_id,  # type: ignore[arg-type]
        device_id=tx.device_id,
        channel=tx.channel,  # type: ignore[arg-type]
        correlation_id=tx.correlation_id,
        failure_code=tx.failure_code,
        failure_message=tx.failure_message,
        created_at=tx.created_at,
        completed_at=tx.completed_at,
        ledger_entries=[
            LedgerEntryResponse(
                ledger_entry_id=entry.id,
                account_id=entry.account_id,
                entry_direction=entry.entry_direction,  # type: ignore[arg-type]
                amount=entry.amount.quantize(Decimal("0.01")),
                currency=entry.currency,
                created_at=entry.created_at,
            )
            for entry in ledger_entries
        ],
    )


def _lock_accounts(db: Session, account_ids: list[uuid.UUID]) -> dict[uuid.UUID, Account]:
    """Lock accounts in deterministic ascending UUID order to prevent transfer deadlocks."""
    unique_ids = sorted(set(account_ids), key=lambda uid: str(uid))
    rows = db.scalars(
        select(Account)
        .where(Account.id.in_(unique_ids))
        .order_by(Account.id.asc())
        .with_for_update()
    ).all()
    return {acct.id: acct for acct in rows}


def _validate_account_for_tx(account: Account | None, expected_currency: str, role: str) -> Account:
    if account is None:
        raise AccountNotFoundError(f"{role} account not found.")
    if account.status != "ACTIVE":
        raise AccountInactiveError(f"{role} account is not active.")
    if account.currency != expected_currency:
        raise ValidationDomainError(
            error_code="CURRENCY_MISMATCH",
            message=f"{role} account currency does not match transaction currency.",
        )
    return account


def _finalize_tx_telemetry(
    *,
    branch_id: str,
    channel: str,
    transaction_type: str,
    outcome: str,
    start_time: float,
    transaction_id: uuid.UUID | None = None,
    error_code: str | None = None,
    device_id: str | None = None,
) -> None:
    duration = time.perf_counter() - start_time
    record_transaction_metrics(
        branch_id=branch_id,
        channel=channel,
        transaction_type=transaction_type,
        outcome=outcome,
        duration_seconds=duration,
        device_id=device_id,
    )
    update_log_context(
        branch_id=branch_id,
        device_id=device_id,
        channel=channel,
        transaction_type=transaction_type,
        transaction_id=str(transaction_id) if transaction_id else None,
        status=outcome,
        error_code=error_code,
    )
    if outcome == "COMPLETED":
        logger.info(f"{transaction_type} completed.")
    else:
        logger.warning(f"{transaction_type} rejected.")


def _record_failed_transaction(
    db: Session,
    *,
    transaction_type: str,
    amount: Decimal,
    currency: str,
    source_account_id: uuid.UUID | None,
    destination_account_id: uuid.UUID | None,
    branch_id: str,
    device_id: str | None = None,
    channel: str,
    correlation_id: str,
    idempotency_key: str | None,
    request_hash: str,
    error: BankingError,
) -> IdempotentResult | None:
    """Persist a FAILED transaction audit row (no ledger entries) after rollback.

    If a concurrent request with the same idempotency_key already committed,
    returns its IdempotentResult replay (or raises IdempotencyConflictError).
    """
    now = datetime.now(timezone.utc)
    try:
        tx = Transaction(
            id=uuid.uuid4(),
            transaction_type=transaction_type,
            status="FAILED",
            amount=amount,
            currency=currency,
            source_account_id=source_account_id,
            destination_account_id=destination_account_id,
            branch_id=branch_id,
            device_id=device_id,
            channel=channel,
            idempotency_key=idempotency_key,
            correlation_id=correlation_id,
            failure_code=error.error_code,
            failure_message=error.message[:255],
            created_at=now,
            completed_at=now,
        )
        db.add(tx)
        db.flush()
        if idempotency_key:
            error_payload = {
                "error_code": error.error_code,
                "message": error.message,
                "correlation_id": correlation_id,
            }
            db.add(
                IdempotencyRecord(
                    id=uuid.uuid4(),
                    idempotency_key=idempotency_key,
                    operation=transaction_type,
                    request_hash=request_hash,
                    response_status=error.status_code,
                    response_body=error_payload,
                    transaction_id=tx.id,
                    created_at=now,
                )
            )
        db.commit()
    except IntegrityError:
        db.rollback()
        if idempotency_key:
            return _check_replay(
                db,
                idempotency_key=idempotency_key,
                operation=transaction_type,
                request_hash=request_hash,
            )
    return None


def _check_replay(
    db: Session,
    *,
    idempotency_key: str | None,
    operation: str,
    request_hash: str,
) -> IdempotentResult | None:
    if not idempotency_key:
        return None
    record = lookup_idempotency_record(
        db,
        idempotency_key=idempotency_key,
        operation=operation,
        request_hash=request_hash,
    )
    if record is None:
        return None
    return IdempotentResult(
        status_code=record.response_status,
        body=record.response_body,
        replayed=True,
    )


def deposit(
    db: Session,
    payload: DepositRequest,
    *,
    idempotency_key: str | None = None,
) -> IdempotentResult:
    """Atomically credit an account and write transaction + ledger entry."""
    start = time.perf_counter()
    correlation_id = get_correlation_id() or str(uuid.uuid4())
    fingerprint = payload.model_dump(exclude={"idempotency_key"}, mode="json")
    request_hash = compute_request_hash(fingerprint)

    replay = _check_replay(
        db, idempotency_key=idempotency_key, operation="DEPOSIT", request_hash=request_hash
    )
    if replay is not None:
        return replay

    amount = payload.amount.quantize(Decimal("0.01"))
    try:
        locked = _lock_accounts(db, [payload.account_id])
        replay = _check_replay(
            db, idempotency_key=idempotency_key, operation="DEPOSIT", request_hash=request_hash
        )
        if replay is not None:
            db.rollback()
            return replay
        account = _validate_account_for_tx(
            locked.get(payload.account_id), payload.currency, "Destination"
        )

        now = datetime.now(timezone.utc)
        account.balance = (account.balance + amount).quantize(Decimal("0.01"))
        account.updated_at = now

        tx = Transaction(
            id=uuid.uuid4(),
            transaction_type="DEPOSIT",
            status="COMPLETED",
            amount=amount,
            currency=payload.currency,
            source_account_id=None,
            destination_account_id=account.id,
            branch_id=payload.branch_id,
            device_id=payload.device_id,
            channel=payload.channel,
            idempotency_key=idempotency_key,
            correlation_id=correlation_id,
            created_at=now,
            completed_at=now,
        )
        ledger = LedgerEntry(
            id=uuid.uuid4(),
            transaction_id=tx.id,
            account_id=account.id,
            entry_direction="CREDIT",
            amount=amount,
            currency=payload.currency,
            created_at=now,
        )
        db.add(tx)
        db.flush()
        db.add(ledger)

        response_body = jsonable_encoder(_to_transaction_response(tx, [ledger]))
        if idempotency_key:
            db.add(
                IdempotencyRecord(
                    id=uuid.uuid4(),
                    idempotency_key=idempotency_key,
                    operation="DEPOSIT",
                    request_hash=request_hash,
                    response_status=201,
                    response_body=response_body,
                    transaction_id=tx.id,
                    created_at=now,
                )
            )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        replay = _check_replay(
            db, idempotency_key=idempotency_key, operation="DEPOSIT", request_hash=request_hash
        )
        if replay is not None:
            return replay
        raise exc
    except BankingError as exc:
        db.rollback()
        _finalize_tx_telemetry(
            branch_id=payload.branch_id,
            channel=payload.channel,
            transaction_type="DEPOSIT",
            outcome="FAILED",
            start_time=start,
            error_code=exc.error_code,
            device_id=payload.device_id,
        )
        raise

    _finalize_tx_telemetry(
        branch_id=payload.branch_id,
        channel=payload.channel,
        transaction_type="DEPOSIT",
        outcome="COMPLETED",
        start_time=start,
        transaction_id=tx.id,
        device_id=payload.device_id,
    )
    return IdempotentResult(status_code=201, body=response_body, replayed=False)


def withdraw(
    db: Session,
    payload: WithdrawalRequest,
    *,
    idempotency_key: str | None = None,
) -> IdempotentResult:
    """Atomically debit an account when funds are sufficient."""
    start = time.perf_counter()
    correlation_id = get_correlation_id() or str(uuid.uuid4())
    fingerprint = payload.model_dump(exclude={"idempotency_key"}, mode="json")
    request_hash = compute_request_hash(fingerprint)

    replay = _check_replay(
        db, idempotency_key=idempotency_key, operation="WITHDRAWAL", request_hash=request_hash
    )
    if replay is not None:
        return replay

    amount = payload.amount.quantize(Decimal("0.01"))
    try:
        locked = _lock_accounts(db, [payload.account_id])
        replay = _check_replay(
            db, idempotency_key=idempotency_key, operation="WITHDRAWAL", request_hash=request_hash
        )
        if replay is not None:
            db.rollback()
            return replay
        account = _validate_account_for_tx(
            locked.get(payload.account_id), payload.currency, "Source"
        )
        if account.balance < amount:
            raise InsufficientFundsError()

        now = datetime.now(timezone.utc)
        account.balance = (account.balance - amount).quantize(Decimal("0.01"))
        account.updated_at = now

        tx = Transaction(
            id=uuid.uuid4(),
            transaction_type="WITHDRAWAL",
            status="COMPLETED",
            amount=amount,
            currency=payload.currency,
            source_account_id=account.id,
            destination_account_id=None,
            branch_id=payload.branch_id,
            device_id=payload.device_id,
            channel=payload.channel,
            idempotency_key=idempotency_key,
            correlation_id=correlation_id,
            created_at=now,
            completed_at=now,
        )
        ledger = LedgerEntry(
            id=uuid.uuid4(),
            transaction_id=tx.id,
            account_id=account.id,
            entry_direction="DEBIT",
            amount=amount,
            currency=payload.currency,
            created_at=now,
        )
        db.add(tx)
        db.flush()
        db.add(ledger)

        response_body = jsonable_encoder(_to_transaction_response(tx, [ledger]))
        if idempotency_key:
            db.add(
                IdempotencyRecord(
                    id=uuid.uuid4(),
                    idempotency_key=idempotency_key,
                    operation="WITHDRAWAL",
                    request_hash=request_hash,
                    response_status=201,
                    response_body=response_body,
                    transaction_id=tx.id,
                    created_at=now,
                )
            )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        replay = _check_replay(
            db, idempotency_key=idempotency_key, operation="WITHDRAWAL", request_hash=request_hash
        )
        if replay is not None:
            return replay
        raise exc
    except BankingError as exc:
        db.rollback()
        if isinstance(exc, (InsufficientFundsError, AccountInactiveError)):
            replay = _record_failed_transaction(
                db,
                transaction_type="WITHDRAWAL",
                amount=amount,
                currency=payload.currency,
                source_account_id=payload.account_id,
                destination_account_id=None,
                branch_id=payload.branch_id,
                device_id=payload.device_id,
                channel=payload.channel,
                correlation_id=correlation_id,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                error=exc,
            )
            if replay is not None:
                return replay
        _finalize_tx_telemetry(
            branch_id=payload.branch_id,
            channel=payload.channel,
            transaction_type="WITHDRAWAL",
            outcome="FAILED",
            start_time=start,
            error_code=exc.error_code,
            device_id=payload.device_id,
        )
        raise

    _finalize_tx_telemetry(
        branch_id=payload.branch_id,
        channel=payload.channel,
        transaction_type="WITHDRAWAL",
        outcome="COMPLETED",
        start_time=start,
        transaction_id=tx.id,
        device_id=payload.device_id,
    )
    return IdempotentResult(status_code=201, body=response_body, replayed=False)


def transfer(
    db: Session,
    payload: TransferRequest,
    *,
    idempotency_key: str | None = None,
) -> IdempotentResult:
    """Atomically transfer funds between two accounts using deterministic row locks."""
    start = time.perf_counter()
    correlation_id = get_correlation_id() or str(uuid.uuid4())
    fingerprint = payload.model_dump(exclude={"idempotency_key"}, mode="json")
    request_hash = compute_request_hash(fingerprint)

    replay = _check_replay(
        db, idempotency_key=idempotency_key, operation="TRANSFER", request_hash=request_hash
    )
    if replay is not None:
        return replay

    amount = payload.amount.quantize(Decimal("0.01"))
    try:
        locked = _lock_accounts(db, [payload.source_account_id, payload.destination_account_id])
        replay = _check_replay(
            db, idempotency_key=idempotency_key, operation="TRANSFER", request_hash=request_hash
        )
        if replay is not None:
            db.rollback()
            return replay
        source = _validate_account_for_tx(
            locked.get(payload.source_account_id), payload.currency, "Source"
        )
        destination = _validate_account_for_tx(
            locked.get(payload.destination_account_id), payload.currency, "Destination"
        )
        if source.balance < amount:
            raise InsufficientFundsError()

        now = datetime.now(timezone.utc)
        source.balance = (source.balance - amount).quantize(Decimal("0.01"))
        source.updated_at = now
        destination.balance = (destination.balance + amount).quantize(Decimal("0.01"))
        destination.updated_at = now

        tx = Transaction(
            id=uuid.uuid4(),
            transaction_type="TRANSFER",
            status="COMPLETED",
            amount=amount,
            currency=payload.currency,
            source_account_id=source.id,
            destination_account_id=destination.id,
            branch_id=payload.branch_id,
            device_id=payload.device_id,
            channel=payload.channel,
            idempotency_key=idempotency_key,
            correlation_id=correlation_id,
            created_at=now,
            completed_at=now,
        )
        debit_entry = LedgerEntry(
            id=uuid.uuid4(),
            transaction_id=tx.id,
            account_id=source.id,
            entry_direction="DEBIT",
            amount=amount,
            currency=payload.currency,
            created_at=now,
        )
        credit_entry = LedgerEntry(
            id=uuid.uuid4(),
            transaction_id=tx.id,
            account_id=destination.id,
            entry_direction="CREDIT",
            amount=amount,
            currency=payload.currency,
            created_at=now,
        )
        db.add(tx)
        db.flush()
        db.add(debit_entry)
        db.add(credit_entry)

        response_body = jsonable_encoder(_to_transaction_response(tx, [debit_entry, credit_entry]))
        if idempotency_key:
            db.add(
                IdempotencyRecord(
                    id=uuid.uuid4(),
                    idempotency_key=idempotency_key,
                    operation="TRANSFER",
                    request_hash=request_hash,
                    response_status=201,
                    response_body=response_body,
                    transaction_id=tx.id,
                    created_at=now,
                )
            )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        replay = _check_replay(
            db, idempotency_key=idempotency_key, operation="TRANSFER", request_hash=request_hash
        )
        if replay is not None:
            return replay
        raise exc
    except BankingError as exc:
        db.rollback()
        if isinstance(exc, (InsufficientFundsError, AccountInactiveError)):
            replay = _record_failed_transaction(
                db,
                transaction_type="TRANSFER",
                amount=amount,
                currency=payload.currency,
                source_account_id=payload.source_account_id,
                destination_account_id=payload.destination_account_id,
                branch_id=payload.branch_id,
                device_id=payload.device_id,
                channel=payload.channel,
                correlation_id=correlation_id,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                error=exc,
            )
            if replay is not None:
                return replay
        _finalize_tx_telemetry(
            branch_id=payload.branch_id,
            channel=payload.channel,
            transaction_type="TRANSFER",
            outcome="FAILED",
            start_time=start,
            error_code=exc.error_code,
            device_id=payload.device_id,
        )
        raise

    _finalize_tx_telemetry(
        branch_id=payload.branch_id,
        channel=payload.channel,
        transaction_type="TRANSFER",
        outcome="COMPLETED",
        start_time=start,
        transaction_id=tx.id,
        device_id=payload.device_id,
    )
    return IdempotentResult(status_code=201, body=response_body, replayed=False)


def get_transaction(db: Session, transaction_id: uuid.UUID) -> TransactionResponse:
    """Retrieve transaction details and associated ledger entries."""
    tx = db.scalar(
        select(Transaction)
        .options(joinedload(Transaction.ledger_entries))
        .where(Transaction.id == transaction_id)
    )
    if tx is None:
        raise TransactionNotFoundError()
    return _to_transaction_response(tx, tx.ledger_entries)
