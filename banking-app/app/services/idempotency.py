"""Idempotency key validation, hashing, and replay helpers."""

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import IdempotencyConflictError, ValidationDomainError
from app.models.idempotency_record import IdempotencyRecord


@dataclass
class IdempotentResult:
    """Result wrapper indicating HTTP status and JSON-serializable payload."""

    status_code: int
    body: dict[str, Any]
    replayed: bool = False


def resolve_idempotency_key(header_key: str | None, body_key: str | None) -> str | None:
    """Resolve optional idempotency key from header and/or body consistently."""
    h = header_key.strip() if header_key else None
    b = body_key.strip() if body_key else None
    if h == "":
        h = None
    if b == "":
        b = None

    if h and b and h != b:
        raise ValidationDomainError(
            error_code="IDEMPOTENCY_KEY_MISMATCH",
            message=(
                "Idempotency-Key header and body idempotency_key must match when both are provided."
            ),
        )

    resolved = h or b
    if resolved is not None and len(resolved) > 128:
        raise ValidationDomainError(
            error_code="INVALID_IDEMPOTENCY_KEY",
            message="Idempotency key length must not exceed 128 characters.",
        )
    return resolved


def compute_request_hash(payload: dict[str, Any]) -> str:
    """Compute deterministic SHA-256 hash of canonicalized request payload."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def lookup_idempotency_record(
    db: Session,
    *,
    idempotency_key: str,
    operation: str,
    request_hash: str,
) -> IdempotencyRecord | None:
    """Look up an existing idempotency record and verify payload consistency."""
    record = db.scalar(
        select(IdempotencyRecord).where(IdempotencyRecord.idempotency_key == idempotency_key)
    )
    if record is None:
        return None
    if record.operation != operation or record.request_hash != request_hash:
        raise IdempotencyConflictError()
    return record
