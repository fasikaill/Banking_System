"""Low-cardinality Prometheus metrics for HTTP and banking operations."""

from prometheus_client import Counter, Gauge, Histogram

HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total HTTP requests processed by the banking API.",
    labelnames=("method", "route", "status_class", "service"),
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "http_request_duration_seconds",
    "HTTP request duration in seconds.",
    labelnames=("method", "route", "service"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

HTTP_REQUESTS_IN_FLIGHT = Gauge(
    "http_requests_in_flight",
    "Current number of in-flight HTTP requests.",
    labelnames=("service",),
)

BANKING_TRANSACTIONS_TOTAL = Counter(
    "banking_transactions_total",
    "Total banking transactions by branch, channel, transaction type, and outcome.",
    labelnames=("branch_id", "channel", "transaction_type", "outcome"),
)

BANKING_TRANSACTION_DURATION_SECONDS = Histogram(
    "banking_transaction_duration_seconds",
    "Banking transaction processing duration in seconds.",
    labelnames=("branch_id", "channel", "transaction_type"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

# Bounded lab device metrics (15 tellers + 10 ATMs across 5 branches = 25 fixed IDs).
BANKING_DEVICE_TRANSACTIONS_TOTAL = Counter(
    "banking_device_transactions_total",
    "Total banking transactions by branch, simulated device_id, channel, type, and outcome.",
    labelnames=("branch_id", "device_id", "channel", "transaction_type", "outcome"),
)

BANKING_DEVICE_TRANSACTION_DURATION_SECONDS = Histogram(
    "banking_device_transaction_duration_seconds",
    "Banking transaction processing duration by simulated device_id in seconds.",
    labelnames=("branch_id", "device_id", "channel", "transaction_type"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)


def status_class_for_code(status_code: int) -> str:
    """Convert numeric HTTP status code to a bounded status class label."""
    if 100 <= status_code < 600:
        return f"{status_code // 100}xx"
    return "unknown"


def record_transaction_metrics(
    *,
    branch_id: str,
    channel: str,
    transaction_type: str,
    outcome: str,
    duration_seconds: float,
    device_id: str | None = None,
) -> None:
    """Record low-cardinality banking transaction metrics (plus bounded device metrics)."""
    BANKING_TRANSACTIONS_TOTAL.labels(
        branch_id=branch_id,
        channel=channel,
        transaction_type=transaction_type,
        outcome=outcome,
    ).inc()
    BANKING_TRANSACTION_DURATION_SECONDS.labels(
        branch_id=branch_id,
        channel=channel,
        transaction_type=transaction_type,
    ).observe(duration_seconds)
    if device_id:
        BANKING_DEVICE_TRANSACTIONS_TOTAL.labels(
            branch_id=branch_id,
            device_id=device_id,
            channel=channel,
            transaction_type=transaction_type,
            outcome=outcome,
        ).inc()
        BANKING_DEVICE_TRANSACTION_DURATION_SECONDS.labels(
            branch_id=branch_id,
            device_id=device_id,
            channel=channel,
            transaction_type=transaction_type,
        ).observe(duration_seconds)
