"""Synthetic banking transaction API endpoints."""

import uuid

from fastapi import APIRouter, Depends, Header, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.transaction import (
    DepositRequest,
    TransactionResponse,
    TransferRequest,
    WithdrawalRequest,
)
from app.services import transaction_service
from app.services.idempotency import resolve_idempotency_key

router = APIRouter(prefix="/transactions", tags=["transactions"])


@router.post("/deposit", response_model=TransactionResponse, status_code=status.HTTP_201_CREATED)
def deposit_endpoint(
    payload: DepositRequest,
    idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Deposit synthetic funds into an account."""
    idempotency_key = resolve_idempotency_key(idempotency_key_header, payload.idempotency_key)
    result = transaction_service.deposit(db, payload, idempotency_key=idempotency_key)
    return JSONResponse(
        status_code=result.status_code,
        content=result.body,
        headers={"X-Idempotent-Replay": "true" if result.replayed else "false"},
    )


@router.post(
    "/withdrawal",
    response_model=TransactionResponse,
    status_code=status.HTTP_201_CREATED,
)
def withdrawal_endpoint(
    payload: WithdrawalRequest,
    idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Withdraw synthetic funds from an account."""
    idempotency_key = resolve_idempotency_key(idempotency_key_header, payload.idempotency_key)
    result = transaction_service.withdraw(db, payload, idempotency_key=idempotency_key)
    return JSONResponse(
        status_code=result.status_code,
        content=result.body,
        headers={"X-Idempotent-Replay": "true" if result.replayed else "false"},
    )


@router.post("/transfer", response_model=TransactionResponse, status_code=status.HTTP_201_CREATED)
def transfer_endpoint(
    payload: TransferRequest,
    idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Atomically transfer synthetic funds between two accounts."""
    idempotency_key = resolve_idempotency_key(idempotency_key_header, payload.idempotency_key)
    result = transaction_service.transfer(db, payload, idempotency_key=idempotency_key)
    return JSONResponse(
        status_code=result.status_code,
        content=result.body,
        headers={"X-Idempotent-Replay": "true" if result.replayed else "false"},
    )


@router.get(
    "/{transaction_id}",
    response_model=TransactionResponse,
    status_code=status.HTTP_200_OK,
)
def get_transaction_endpoint(
    transaction_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> TransactionResponse:
    """Retrieve transaction details and ledger entries."""
    return transaction_service.get_transaction(db, transaction_id)
