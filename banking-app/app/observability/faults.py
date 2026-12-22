"""Lab-only controlled API fault injection with mandatory TTL auto-expiry.

Disabled by default (LAB_FAULT_CONTROL_ENABLED=false). Never mutates account
balances or ledger entries; faults are evaluated pre-commit in middleware so
database integrity is strictly preserved during error/latency/timeout experiments.
"""

from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.core.config import get_settings

router = APIRouter(prefix="/admin/faults", tags=["lab-faults"])

MAX_TTL_SECONDS = 300.0


@dataclass
class FaultState:
    enabled: bool = False
    error_rate: float = 0.0
    error_status: int = 503
    timeout_rate: float = 0.0
    timeout_seconds: float = 6.0
    latency_ms: int = 0
    branch_filter: str | None = None
    ttl_seconds: float = 0.0
    expires_at_monotonic: float | None = None
    expires_at_utc: str | None = None
    updated_at_utc: str | None = None


_LOCK = threading.Lock()
_STATE = FaultState()


class FaultUpdateRequest(BaseModel):
    error_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    error_status: int = Field(default=503, ge=500, le=504)
    timeout_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    timeout_seconds: float = Field(default=6.0, ge=0.5, le=15.0)
    latency_ms: int = Field(default=0, ge=0, le=10000)
    branch_filter: str | None = Field(default=None, pattern=r"^(BR-0[1-5]|HO-01)$")
    ttl_seconds: float = Field(default=180.0, ge=5.0, le=MAX_TTL_SECONDS)


def _require_enabled() -> None:
    if not get_settings().lab_fault_control_enabled:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Lab fault control is disabled.",
        )


def _expire_locked(now_mono: float) -> None:
    global _STATE
    if (
        _STATE.enabled
        and _STATE.expires_at_monotonic is not None
        and now_mono >= _STATE.expires_at_monotonic
    ):
        _STATE = FaultState()


def get_fault_state() -> FaultState:
    """Return active fault state, auto-expiring when TTL has elapsed."""
    with _LOCK:
        _expire_locked(time.monotonic())
        return FaultState(**asdict(_STATE))


def set_fault_state(req: FaultUpdateRequest) -> FaultState:
    """Activate controlled fault rules with mandatory automatic expiry."""
    global _STATE
    now_mono = time.monotonic()
    now_utc = datetime.now(timezone.utc)
    active = req.error_rate > 0.0 or req.timeout_rate > 0.0 or req.latency_ms > 0
    with _LOCK:
        if not active:
            _STATE = FaultState(updated_at_utc=now_utc.isoformat())
        else:
            expires_epoch = now_utc.timestamp() + req.ttl_seconds
            _STATE = FaultState(
                enabled=True,
                error_rate=req.error_rate,
                error_status=req.error_status,
                timeout_rate=req.timeout_rate,
                timeout_seconds=req.timeout_seconds,
                latency_ms=req.latency_ms,
                branch_filter=req.branch_filter,
                ttl_seconds=req.ttl_seconds,
                expires_at_monotonic=now_mono + req.ttl_seconds,
                expires_at_utc=datetime.fromtimestamp(expires_epoch, tz=timezone.utc).isoformat(),
                updated_at_utc=now_utc.isoformat(),
            )
        return FaultState(**asdict(_STATE))


def reset_fault_state() -> FaultState:
    """Immediately restore normal API operation."""
    global _STATE
    now_utc = datetime.now(timezone.utc).isoformat()
    with _LOCK:
        _STATE = FaultState(updated_at_utc=now_utc)
        return FaultState(**asdict(_STATE))


def _serialize(state: FaultState) -> dict:
    remaining = 0.0
    if state.enabled and state.expires_at_monotonic is not None:
        remaining = max(0.0, round(state.expires_at_monotonic - time.monotonic(), 2))
    return {
        "enabled": state.enabled,
        "error_rate": state.error_rate,
        "error_status": state.error_status,
        "timeout_rate": state.timeout_rate,
        "timeout_seconds": state.timeout_seconds,
        "latency_ms": state.latency_ms,
        "branch_filter": state.branch_filter,
        "ttl_seconds": state.ttl_seconds,
        "remaining_seconds": remaining,
        "expires_at_utc": state.expires_at_utc,
        "updated_at_utc": state.updated_at_utc,
    }


@router.get("")
async def read_faults() -> dict:
    _require_enabled()
    return _serialize(get_fault_state())


@router.post("")
async def update_faults(payload: FaultUpdateRequest) -> dict:
    _require_enabled()
    return _serialize(set_fault_state(payload))


@router.post("/reset")
async def clear_faults() -> dict:
    _require_enabled()
    return _serialize(reset_fault_state())
