"""Synthetic account API endpoints."""

import uuid

from fastapi import APIRouter, Depends, Header, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.account import (
    AccountBalanceResponse,
    AccountCreateRequest,
    AccountResponse,
)
from app.services import account_service
from app.services.idempotency import resolve_idempotency_key

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.post("", response_model=AccountResponse, status_code=status.HTTP_201_CREATED)
def create_account_endpoint(
    payload: AccountCreateRequest,
    idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Create a synthetic customer and bank account."""
    idempotency_key = resolve_idempotency_key(idempotency_key_header, payload.idempotency_key)
    result = account_service.create_account(db, payload, idempotency_key=idempotency_key)
    return JSONResponse(
        status_code=result.status_code,
        content=result.body,
        headers={"X-Idempotent-Replay": "true" if result.replayed else "false"},
    )


@router.get("/{account_id}", response_model=AccountResponse, status_code=status.HTTP_200_OK)
def get_account_endpoint(
    account_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> AccountResponse:
    """Retrieve synthetic account metadata."""
    return account_service.get_account(db, account_id)


@router.get(
    "/{account_id}/balance",
    response_model=AccountBalanceResponse,
    status_code=status.HTTP_200_OK,
)
def get_account_balance_endpoint(
    account_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> AccountBalanceResponse:
    """Retrieve current account balance."""
    return account_service.get_account_balance(db, account_id)
