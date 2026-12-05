"""Unit tests for structured JSON logging and low-cardinality metrics."""

import json
import logging

from app.logging.context import clear_log_context, set_correlation_id, update_log_context
from app.logging.json_logger import JsonLogFormatter
from app.observability.metrics import (
    BANKING_TRANSACTIONS_TOTAL,
    HTTP_REQUESTS_TOTAL,
    status_class_for_code,
)


def test_json_formatter_includes_correlation_and_excludes_arbitrary_extras() -> None:
    formatter = JsonLogFormatter(service_name="banking-test", environment="lab")
    set_correlation_id("corr-test-123")
    update_log_context(
        branch_id="BR-01", channel="ATM", transaction_type="DEPOSIT", status="COMPLETED"
    )
    try:
        record = logging.LogRecord(
            name="app.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="Deposit completed.",
            args=(),
            exc_info=None,
        )
        # Simulate extra secret attribute that must not be serialized by formatter
        record.password = "super-secret"  # type: ignore[attr-defined]
        rendered = formatter.format(record)
        parsed = json.loads(rendered)

        assert parsed["level"] == "INFO"
        assert parsed["service"] == "banking-test"
        assert parsed["environment"] == "lab"
        assert parsed["correlation_id"] == "corr-test-123"
        assert parsed["branch_id"] == "BR-01"
        assert parsed["channel"] == "ATM"
        assert parsed["transaction_type"] == "DEPOSIT"
        assert parsed["status"] == "COMPLETED"
        assert "password" not in parsed
        assert "super-secret" not in rendered
    finally:
        clear_log_context()


def test_prometheus_metric_labels_are_low_cardinality() -> None:
    forbidden = {"account_id", "transaction_id", "correlation_id", "customer_id"}
    assert forbidden.isdisjoint(set(HTTP_REQUESTS_TOTAL._labelnames))
    assert forbidden.isdisjoint(set(BANKING_TRANSACTIONS_TOTAL._labelnames))
    assert status_class_for_code(201) == "2xx"
    assert status_class_for_code(409) == "4xx"
    assert status_class_for_code(503) == "5xx"
