"""CLI entrypoint for the 5-device (3 tellers + 2 ATMs) branch fleet simulator."""

from __future__ import annotations

import argparse
import logging
import os
import signal
import threading

from prometheus_client import start_http_server

from generator.fleet import (
    BranchFleet,
    default_branch_devices,
    devices_from_json,
    start_control_server,
)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="Run 3 tellers + 2 ATMs for one branch.")
    parser.add_argument("--base-url", default=os.getenv("API_URL", "http://10.250.0.1:8000"))
    parser.add_argument("--branch", default=os.getenv("BRANCH_ID", "BR-01"))
    parser.add_argument("--default-rate", type=float, default=float(os.getenv("RATE", "0.25")))
    parser.add_argument("--seed", type=int, default=int(os.getenv("SEED", "20261205")))
    parser.add_argument("--metrics-port", type=int, default=int(os.getenv("METRICS_PORT", "9105")))
    parser.add_argument("--control-port", type=int, default=int(os.getenv("CONTROL_PORT", "9106")))
    parser.add_argument("--no-bind-ips", action="store_true")
    parser.add_argument(
        "--start-paused",
        action="store_true",
        default=os.getenv("START_PAUSED", "1") == "1",
    )
    parser.add_argument(
        "--start-active",
        action="store_true",
        help="Override START_PAUSED=1 and run immediately",
    )
    args = parser.parse_args()

    raw_devices = os.getenv("DEVICES_JSON")
    bind_ips = not args.no_bind_ips
    if raw_devices:
        devices = devices_from_json(
            args.branch,
            raw_devices,
            default_rate=args.default_rate,
            base_seed=args.seed,
            bind_ips=bind_ips,
        )
    else:
        devices = default_branch_devices(
            args.branch,
            default_rate=args.default_rate,
            base_seed=args.seed,
            bind_ips=bind_ips,
        )

    if args.start_paused and not args.start_active:
        for d in devices:
            d.enabled = False

    start_http_server(args.metrics_port)
    fleet = BranchFleet(
        branch_id=args.branch,
        api_base_url=args.base_url,
        devices=devices,
    )
    control_server = start_control_server(fleet, port=args.control_port)
    fleet.start()

    stop_event = threading.Event()

    def _stop(_sig, _frame) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    logging.info(
        "Branch fleet %s started (%d devices, metrics=:%d, control=:%d)",
        args.branch,
        len(devices),
        args.metrics_port,
        args.control_port,
    )
    try:
        while not stop_event.is_set():
            stop_event.wait(timeout=1.0)
    finally:
        fleet.stop()
        control_server.shutdown()


if __name__ == "__main__":
    main()
