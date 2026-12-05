"""Repeatable failure-injection and baseline measurement harness (Phase 6).

This script records factual timestamps, API outcomes, and Prometheus alert state
transitions against a live Docker Compose stack. It never fabricates metrics.
"""

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _poll_alert_state(prom_url: str, alert_name: str) -> str:
    data = _get_json(f"{prom_url.rstrip('/')}/api/v1/alerts")
    for alert in data.get("data", {}).get("alerts", []):
        if alert.get("labels", {}).get("alertname") == alert_name:
            return str(alert.get("state", "unknown"))
    return "inactive"


def run_docker_service_fault(
    *,
    service: str,
    alert_name: str,
    prom_url: str,
    api_url: str,
    hold_seconds: int,
    timeout_seconds: int,
) -> dict:
    """Stop a Compose service, measure MTTD via Prometheus alerts, restore, and measure recovery."""
    fault_start = time.monotonic()
    fault_start_iso = _utc_now()
    subprocess.run(["docker", "compose", "stop", service], check=True)

    alert_fired_iso = None
    mttd_seconds = None
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        state = _poll_alert_state(prom_url, alert_name)
        if state == "firing":
            alert_fired_iso = _utc_now()
            mttd_seconds = round(time.monotonic() - fault_start, 2)
            break
        time.sleep(5)

    time.sleep(hold_seconds)

    restore_start = time.monotonic()
    subprocess.run(["docker", "compose", "start", service], check=True)

    service_ready_iso = None
    recovery_seconds = None
    ready_deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < ready_deadline:
        try:
            with urllib.request.urlopen(f"{api_url.rstrip('/')}/health/ready", timeout=3) as resp:
                if resp.status == 200:
                    service_ready_iso = _utc_now()
                    recovery_seconds = round(time.monotonic() - restore_start, 2)
                    break
        except OSError:
            pass
        time.sleep(3)

    return {
        "scenario": f"{service}_outage",
        "alert_name": alert_name,
        "fault_start_utc": fault_start_iso,
        "alert_fired_utc": alert_fired_iso,
        "mttd_seconds": mttd_seconds,
        "service_restored_utc": service_ready_iso,
        "service_recovery_seconds": recovery_seconds,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run live Phase 6 fault-injection experiment.")
    parser.add_argument("--scenario", choices=["api-outage", "postgres-outage"], required=True)
    parser.add_argument("--prom-url", default="http://127.0.0.1:9090")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--hold-seconds", type=int, default=15)
    parser.add_argument("--timeout-seconds", type=int, default=180)
    args = parser.parse_args()

    mapping = {
        "api-outage": ("api", "BankingAPIUnavailableOrHighErrorRate"),
        "postgres-outage": ("postgres", "PostgreSQLUnavailable"),
    }
    service, alert_name = mapping[args.scenario]
    try:
        result = run_docker_service_fault(
            service=service,
            alert_name=alert_name,
            prom_url=args.prom_url,
            api_url=args.api_url,
            hold_seconds=args.hold_seconds,
            timeout_seconds=args.timeout_seconds,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        sys.exit(1)

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
