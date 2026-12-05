"""Low-cardinality Prometheus metrics for client-side traffic generation."""

from prometheus_client import Counter, Gauge, Histogram

TRAFFIC_GENERATOR_REQUESTS_TOTAL = Counter(
    "traffic_generator_requests_total",
    "Total synthetic banking requests attempted by the traffic generator.",
    labelnames=("branch_id", "channel", "operation", "outcome"),
)

TRAFFIC_GENERATOR_REQUEST_DURATION_SECONDS = Histogram(
    "traffic_generator_request_duration_seconds",
    "Client-observed request latency in seconds.",
    labelnames=("branch_id", "channel", "operation"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

TRAFFIC_GENERATOR_ACTIVE = Gauge(
    "traffic_generator_active",
    "Whether the traffic generator loop is currently running (1=yes, 0=no).",
)


def record_client_observation(
    *,
    branch_id: str,
    channel: str,
    operation: str,
    outcome: str,
    duration_seconds: float,
) -> None:
    """Record client-side attempt outcome and latency without high-cardinality labels."""
    TRAFFIC_GENERATOR_REQUESTS_TOTAL.labels(
        branch_id=branch_id,
        channel=channel,
        operation=operation,
        outcome=outcome,
    ).inc()
    TRAFFIC_GENERATOR_REQUEST_DURATION_SECONDS.labels(
        branch_id=branch_id,
        channel=channel,
        operation=operation,
    ).observe(duration_seconds)
