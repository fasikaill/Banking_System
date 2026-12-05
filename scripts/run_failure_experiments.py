"""Repeatable failure-injection and baseline measurement harness (Phase 6).

Records factual timestamps, API outcomes, container resource snapshots, and
Prometheus alert state transitions against a live Docker Compose stack.
Always restores affected services in a finally block and exits non-zero on
missing alerts, recovery timeouts, or failed assertions.
"""

import argparse
import json
import subprocess
import sys
import time
import urllib.error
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


def _capture_docker_stats() -> list[dict[str, str]]:
    """Capture a non-blocking snapshot of running container CPU/memory usage."""
    try:
        proc = subprocess.run(
            [
                "docker",
                "stats",
                "--no-stream",
                "--format",
                "{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}|{{.MemPerc}}",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    except (subprocess.SubprocessError, OSError):
        return []

    snapshots: list[dict[str, str]] = []
    for line in proc.stdout.strip().splitlines():
        parts = line.split("|")
        if len(parts) == 4:
            snapshots.append(
                {
                    "container": parts[0],
                    "cpu_percent": parts[1],
                    "mem_usage": parts[2],
                    "mem_percent": parts[3],
                }
            )
    return snapshots


def run_docker_service_fault(
    *,
    service: str,
    alert_name: str,
    prom_url: str,
    api_url: str,
    hold_seconds: int,
    timeout_seconds: int,
    poll_interval_seconds: float = 5.0,
) -> dict:
    """Stop a Compose service, verify alert firing, always restore service, and measure recovery."""
    fault_start = time.monotonic()
    fault_start_iso = _utc_now()
    alert_fired_iso: str | None = None
    mttd_seconds: float | None = None
    service_ready_iso: str | None = None
    recovery_seconds: float | None = None
    failure_reasons: list[str] = []
    service_stopped = False

    try:
        subprocess.run(["docker", "compose", "stop", service], check=True)
        service_stopped = True

        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            try:
                state = _poll_alert_state(prom_url, alert_name)
            except (urllib.error.URLError, OSError, ValueError):
                state = "error"
            if state == "firing":
                alert_fired_iso = _utc_now()
                mttd_seconds = round(time.monotonic() - fault_start, 2)
                break
            time.sleep(poll_interval_seconds)

        if alert_fired_iso is None:
            failure_reasons.append(
                f"Alert '{alert_name}' did not reach 'firing' within {timeout_seconds}s."
            )

        if hold_seconds > 0:
            time.sleep(hold_seconds)
    finally:
        if service_stopped:
            restore_start = time.monotonic()
            subprocess.run(["docker", "compose", "start", service], check=True)
            ready_deadline = time.monotonic() + timeout_seconds
            while time.monotonic() < ready_deadline:
                try:
                    with urllib.request.urlopen(
                        f"{api_url.rstrip('/')}/health/ready", timeout=3
                    ) as resp:
                        if resp.status == 200:
                            service_ready_iso = _utc_now()
                            recovery_seconds = round(time.monotonic() - restore_start, 2)
                            break
                except (urllib.error.URLError, OSError):
                    pass
                time.sleep(min(3.0, poll_interval_seconds))

            if service_ready_iso is None:
                failure_reasons.append(
                    f"Service '{service}' did not pass /health/ready within {timeout_seconds}s."
                )

    passed = len(failure_reasons) == 0
    return {
        "scenario": f"{service}_outage",
        "alert_name": alert_name,
        "passed": passed,
        "failure_reasons": failure_reasons,
        "fault_start_utc": fault_start_iso,
        "alert_fired_utc": alert_fired_iso,
        "mttd_seconds": mttd_seconds,
        "service_restored_utc": service_ready_iso,
        "service_recovery_seconds": recovery_seconds,
        "container_resources": _capture_docker_stats(),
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
        print(json.dumps({"passed": False, "error": str(exc)}), file=sys.stderr)
        sys.exit(1)

    print(json.dumps(result, indent=2))
    if not result["passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
