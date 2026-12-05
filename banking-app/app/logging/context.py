"""Request-scoped logging context using contextvars."""

from contextvars import ContextVar
from typing import Any

_correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)
_log_context_var: ContextVar[dict[str, Any] | None] = ContextVar("log_context", default=None)


def set_correlation_id(correlation_id: str | None) -> None:
    """Bind correlation_id to the current execution context."""
    _correlation_id_var.set(correlation_id)


def get_correlation_id() -> str | None:
    """Return the active correlation_id, if set."""
    return _correlation_id_var.get()


def update_log_context(**fields: Any) -> None:
    """Merge non-None structured fields into the active request log context."""
    current = dict(_log_context_var.get() or {})
    for key, value in fields.items():
        if value is not None:
            current[key] = value
    _log_context_var.set(current)


def get_log_context() -> dict[str, Any]:
    """Return a copy of the active structured log context."""
    return dict(_log_context_var.get() or {})


def clear_log_context() -> None:
    """Reset request-scoped correlation and structured log fields."""
    _correlation_id_var.set(None)
    _log_context_var.set(None)
