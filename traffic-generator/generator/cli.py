"""CLI entrypoint for the synthetic banking traffic generator."""

import argparse
import json
import logging
import signal
import sys
import threading

import httpx
from prometheus_client import start_http_server

from generator.config import GeneratorConfig
from generator.reconcile import reconcile_with_database_url
from generator.runner import run_traffic


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    cfg = GeneratorConfig()

    parser = argparse.ArgumentParser(description="Synthetic banking traffic generator.")
    parser.add_argument("--base-url", default=cfg.target_base_url)
    parser.add_argument("--rate", type=float, default=cfg.request_rate_per_sec)
    parser.add_argument("--concurrency", type=int, default=cfg.concurrency)
    parser.add_argument("--max-requests", type=int, default=cfg.max_requests)
    parser.add_argument("--duration", type=float, default=cfg.duration_seconds)
    parser.add_argument("--seed", type=int, default=cfg.random_seed)
    parser.add_argument("--branches", nargs="+", default=list(cfg.branches))
    parser.add_argument("--metrics-port", type=int, default=cfg.metrics_port)
    parser.add_argument(
        "--enable-metrics-server",
        action="store_true",
        default=cfg.enable_metrics_server,
    )
    parser.add_argument("--reconcile-db-url", default=cfg.database_url)
    args = parser.parse_args()

    runtime_cfg = GeneratorConfig(
        target_base_url=args.base_url,
        branches=tuple(args.branches),
        request_rate_per_sec=args.rate,
        concurrency=args.concurrency,
        max_requests=args.max_requests,
        duration_seconds=args.duration,
        random_seed=args.seed,
        metrics_port=args.metrics_port,
        enable_metrics_server=args.enable_metrics_server,
        database_url=args.reconcile_db_url,
    )

    if runtime_cfg.enable_metrics_server:
        start_http_server(runtime_cfg.metrics_port)

    stop_event = threading.Event()

    def _handle_signal(_signum, _frame) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    limits = httpx.Limits(
        max_connections=max(20, runtime_cfg.concurrency * 2),
        max_keepalive_connections=max(10, runtime_cfg.concurrency),
    )
    with httpx.Client(
        base_url=runtime_cfg.target_base_url.rstrip("/"),
        timeout=runtime_cfg.request_timeout_seconds,
        limits=limits,
    ) as client:
        stats = run_traffic(client, runtime_cfg, stop_event=stop_event)

    print(json.dumps(stats.summary(), indent=2))

    if runtime_cfg.database_url:
        report = reconcile_with_database_url(runtime_cfg.database_url, stats)
        print(
            json.dumps(
                {
                    "reconciliation_matched": report.matched,
                    "client_completed_writes": report.client_completed_writes,
                    "db_completed_writes": report.db_completed_writes,
                    "client_rejected_writes": report.client_rejected_writes,
                    "db_failed_writes": report.db_failed_writes,
                    "client_network_errors": report.client_network_errors,
                    "ambiguous_committed_writes": report.ambiguous_committed_writes,
                    "ambiguous_failed_writes": report.ambiguous_failed_writes,
                    "ambiguous_unreached_writes": report.ambiguous_unreached_writes,
                    "ledger_balanced": report.ledger_balanced,
                    "mismatches": report.mismatches,
                },
                indent=2,
            )
        )
        if not report.matched:
            sys.exit(1)


if __name__ == "__main__":
    main()
