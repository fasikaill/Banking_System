"""Structured JSON logger configuration safe for Loki and Grafana Alloy."""

import json
import logging
import sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from app.logging.context import get_correlation_id, get_log_context

_ALLOWED_EXTRA_FIELDS = (
    "branch_id",
    "device_id",
    "channel",
    "transaction_type",
    "transaction_id",
    "status",
    "error_code",
    "http_method",
    "route",
    "status_code",
    "duration_ms",
)


_DEFAULT_RECORD_FACTORY = logging.getLogRecordFactory()


def _context_record_factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
    """Attach correlation_id and structured context onto every LogRecord at emit time."""
    record = _DEFAULT_RECORD_FACTORY(*args, **kwargs)
    if getattr(record, "correlation_id", None) is None:
        corr = get_correlation_id()
        if corr is not None:
            record.correlation_id = corr

    context = get_log_context()
    for field in _ALLOWED_EXTRA_FIELDS:
        if getattr(record, field, None) is None and field in context:
            setattr(record, field, context[field])
    return record


class CorrelationContextFilter(logging.Filter):
    """Capture correlation_id and structured context onto LogRecord at emit time."""

    def filter(self, record: logging.LogRecord) -> bool:
        if getattr(record, "correlation_id", None) is None:
            corr = get_correlation_id()
            if corr is not None:
                record.correlation_id = corr

        context = get_log_context()
        for field in _ALLOWED_EXTRA_FIELDS:
            if getattr(record, field, None) is None and field in context:
                setattr(record, field, context[field])
        return True


class JsonLogFormatter(logging.Formatter):
    """Format log records as single-line JSON without secrets."""

    def __init__(self, *, service_name: str, environment: str) -> None:
        super().__init__()
        self._service_name = service_name
        self._environment = environment

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "service": self._service_name,
            "environment": self._environment,
            "logger": record.name,
            "message": record.getMessage(),
        }

        correlation_id = getattr(record, "correlation_id", None) or get_correlation_id()
        if correlation_id:
            payload["correlation_id"] = correlation_id

        context = get_log_context()
        for field in _ALLOWED_EXTRA_FIELDS:
            value = getattr(record, field, None)
            if value is None:
                value = context.get(field)
            if value is not None:
                payload[field] = str(value) if not isinstance(value, (int, float)) else value

        if record.exc_info:
            payload["exception_type"] = (
                record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
            )

        return json.dumps(payload, separators=(",", ":"), ensure_ascii=True)


def configure_logging(
    *,
    service_name: str,
    environment: str,
    log_level: str,
    log_file_path: str | None = None,
) -> None:
    """Configure root and app loggers to emit structured JSON to stdout and optional file."""
    if logging.getLogRecordFactory() is not _context_record_factory:
        logging.setLogRecordFactory(_context_record_factory)

    formatter = JsonLogFormatter(service_name=service_name, environment=environment)
    context_filter = CorrelationContextFilter()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    handler.addFilter(context_filter)
    handler._is_app_json_handler = True  # type: ignore[attr-defined]

    handlers: list[logging.Handler] = [handler]
    if log_file_path:
        path = Path(log_file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            path,
            maxBytes=10 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        file_handler.addFilter(context_filter)
        file_handler._is_app_json_handler = True  # type: ignore[attr-defined]
        handlers.append(file_handler)

    root_logger = logging.getLogger()
    root_logger.handlers = [
        h for h in root_logger.handlers if not getattr(h, "_is_app_json_handler", False)
    ]
    for h in handlers:
        root_logger.addHandler(h)
    root_logger.setLevel(getattr(logging, log_level.upper(), logging.INFO))

    for noisy_logger in ("uvicorn.access",):
        logging.getLogger(noisy_logger).handlers.clear()
        logging.getLogger(noisy_logger).propagate = False
