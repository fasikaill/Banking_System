"""Unit tests for traffic generator determinism, configuration, and metrics."""

import httpx

from generator.config import GeneratorConfig
from generator.metrics import (
    TRAFFIC_GENERATOR_REQUEST_DURATION_SECONDS,
    TRAFFIC_GENERATOR_REQUESTS_TOTAL,
)
from generator.runner import run_traffic


def _mock_transport() -> httpx.MockTransport:
    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/accounts":
            return httpx.Response(201, json={"account_id": "00000000-0000-0000-0000-000000000001"})
        if request.url.path.endswith("/balance"):
            return httpx.Response(200, json={"balance": "500.00"})
        return httpx.Response(
            201,
            json={"transaction_id": "00000000-0000-0000-0000-000000000002", "status": "COMPLETED"},
        )

    return httpx.MockTransport(_handler)


def test_deterministic_mode_produces_identical_sequence() -> None:
    cfg = GeneratorConfig(
        target_base_url="http://mock",
        request_rate_per_sec=0.0,
        max_requests=25,
        random_seed=424242,
        deterministic=True,
        bootstrap_accounts_per_branch=2,
    )
    pool = {
        "BR-01": ["a1", "a2"],
        "BR-02": ["b1", "b2"],
        "BR-03": ["c1", "c2"],
    }
    with httpx.Client(transport=_mock_transport(), base_url="http://mock") as client:
        run1 = run_traffic(client, cfg, account_pool=pool, run_id="fixedrun")
        run2 = run_traffic(client, cfg, account_pool=pool, run_id="fixedrun")

    seq1 = [(r.branch_id, r.channel, r.operation, r.correlation_id) for r in run1.records]
    seq2 = [(r.branch_id, r.channel, r.operation, r.correlation_id) for r in run2.records]
    assert seq1 == seq2
    assert len(seq1) == 25


def test_concurrent_traffic_generation_completes_all_requests() -> None:
    cfg = GeneratorConfig(
        target_base_url="http://mock",
        request_rate_per_sec=0.0,
        concurrency=4,
        max_requests=40,
        random_seed=999,
        deterministic=True,
        bootstrap_accounts_per_branch=2,
    )
    pool = {
        "BR-01": ["a1", "a2"],
        "BR-02": ["b1", "b2"],
        "BR-03": ["c1", "c2"],
    }
    with httpx.Client(transport=_mock_transport(), base_url="http://mock") as client:
        stats = run_traffic(client, cfg, account_pool=pool, run_id="concrun")

    assert stats.total_attempts == 40
    corr_ids = {r.correlation_id for r in stats.records}
    assert len(corr_ids) == 40


def test_generator_metrics_avoid_high_cardinality_labels() -> None:
    forbidden = {"account_id", "transaction_id", "correlation_id", "customer_id"}
    assert forbidden.isdisjoint(set(TRAFFIC_GENERATOR_REQUESTS_TOTAL._labelnames))
    assert forbidden.isdisjoint(set(TRAFFIC_GENERATOR_REQUEST_DURATION_SECONDS._labelnames))
