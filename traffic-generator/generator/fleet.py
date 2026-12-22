"""Multi-device branch banking simulator (3 tellers + 2 ATMs per branch).

Each simulated teller and ATM runs its own independent worker loop, HTTP client
pool (optionally bound to its own virtual branch LAN IP via local_address),
deterministic RNG seed, unique device_id, and live rate/start/stop/surge control.
"""

from __future__ import annotations

import json
import logging
import random
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import httpx

from generator.metrics import (
    TRAFFIC_GENERATOR_ACTIVE,
    TRAFFIC_GENERATOR_DEVICE_ACTIVE,
    TRAFFIC_GENERATOR_DEVICE_RATE_TARGET,
    record_client_observation,
)

logger = logging.getLogger(__name__)

# Realistic per-channel operation distributions.
TELLER_OPERATIONS = ("BALANCE", "DEPOSIT", "WITHDRAWAL", "TRANSFER")
TELLER_WEIGHTS = (20, 35, 20, 25)

ATM_OPERATIONS = ("BALANCE", "WITHDRAWAL", "DEPOSIT", "TRANSFER")
ATM_WEIGHTS = (25, 60, 10, 5)


@dataclass
class DeviceState:
    device_id: str
    branch_id: str
    role: str  # "teller" | "atm"
    channel: str  # "BRANCH" | "ATM"
    source_ip: str | None = None
    enabled: bool = True
    rate_per_sec: float = 0.25
    baseline_rate_per_sec: float = 0.25
    concurrency: int = 1
    seed: int = 20261205
    attempts: int = 0
    completed: int = 0
    rejected: int = 0
    network_errors: int = 0
    last_status: int | None = None
    last_error: str | None = None
    last_duration_ms: float = 0.0
    latencies_ms: deque[float] = field(default_factory=lambda: deque(maxlen=400))
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def snapshot(self) -> dict:
        with self._lock:
            vals = sorted(self.latencies_ms)
            if vals:
                avg_ms = round(sum(vals) / len(vals), 2)
                p95_ms = round(vals[min(len(vals) - 1, int(0.95 * len(vals)))], 2)
                p99_ms = round(vals[min(len(vals) - 1, int(0.99 * len(vals)))], 2)
            else:
                avg_ms = p95_ms = p99_ms = 0.0
            return {
                "device_id": self.device_id,
                "branch_id": self.branch_id,
                "role": self.role,
                "channel": self.channel,
                "source_ip": self.source_ip,
                "enabled": self.enabled,
                "rate_per_sec": round(self.rate_per_sec, 3),
                "baseline_rate_per_sec": round(self.baseline_rate_per_sec, 3),
                "concurrency": self.concurrency,
                "attempts": self.attempts,
                "completed": self.completed,
                "rejected": self.rejected,
                "network_errors": self.network_errors,
                "last_status": self.last_status,
                "last_error": self.last_error,
                "avg_ms": avg_ms,
                "p95_ms": p95_ms,
                "p99_ms": p99_ms,
            }


def default_branch_devices(
    branch_id: str,
    *,
    default_rate: float = 0.25,
    base_seed: int = 20261205,
    bind_ips: bool = False,
) -> list[DeviceState]:
    """Return the standard 3 tellers + 2 ATMs for a given branch_id (BR-01..BR-05)."""
    try:
        idx = int(branch_id.split("-")[1])
    except (IndexError, ValueError):
        idx = 1
    specs = [
        (f"{branch_id}-T1", "teller", "BRANCH", f"10.252.{idx}.11"),
        (f"{branch_id}-T2", "teller", "BRANCH", f"10.252.{idx}.12"),
        (f"{branch_id}-T3", "teller", "BRANCH", f"10.252.{idx}.13"),
        (f"{branch_id}-ATM1", "atm", "ATM", f"10.252.{idx}.21"),
        (f"{branch_id}-ATM2", "atm", "ATM", f"10.252.{idx}.22"),
    ]
    return [
        DeviceState(
            device_id=did,
            branch_id=branch_id,
            role=role,
            channel=channel,
            source_ip=ip if bind_ips else None,
            rate_per_sec=default_rate,
            baseline_rate_per_sec=default_rate,
            seed=base_seed + idx * 100 + pos,
        )
        for pos, (did, role, channel, ip) in enumerate(specs, start=1)
    ]


def devices_from_json(
    branch_id: str,
    raw_json: str,
    *,
    default_rate: float = 0.25,
    base_seed: int = 20261205,
    bind_ips: bool = True,
) -> list[DeviceState]:
    """Build DeviceState objects from topology DEVICES_JSON array."""
    items = json.loads(raw_json)
    devices: list[DeviceState] = []
    for pos, item in enumerate(items, start=1):
        ip_raw = item.get("ip")
        src_ip = ip_raw.split("/")[0] if (bind_ips and ip_raw) else None
        devices.append(
            DeviceState(
                device_id=item["device_id"],
                branch_id=branch_id,
                role=item["role"],
                channel=item["channel"],
                source_ip=src_ip,
                rate_per_sec=default_rate,
                baseline_rate_per_sec=default_rate,
                seed=base_seed + pos * 17,
            )
        )
    return devices


def _choose_amount(rng: random.Random, role: str, operation: str) -> str:
    # Realistic insufficient-funds / cash-limit failures: slightly higher on ATMs.
    fail_prob = 0.18 if role == "atm" else 0.08
    if operation in ("WITHDRAWAL", "TRANSFER") and rng.random() < fail_prob:
        return "7500.00"
    if role == "atm" and operation == "WITHDRAWAL":
        # Standard ATM bill multiples
        return f"{rng.choice((50, 100, 200, 300, 500, 1000))}.00"
    cents = rng.randint(1000, 20000)
    return str((Decimal(cents) / Decimal("100")).quantize(Decimal("0.01")))


class BranchFleet:
    """Runs independent simulated teller & ATM workers for one branch."""

    def __init__(
        self,
        *,
        branch_id: str,
        api_base_url: str,
        devices: list[DeviceState],
        request_timeout: float = 5.0,
        accounts_per_branch: int = 5,
        transport_factory=None,
    ) -> None:
        self.branch_id = branch_id
        self.api_base_url = api_base_url.rstrip("/")
        self.devices = {d.device_id: d for d in devices}
        self.request_timeout = request_timeout
        self.accounts_per_branch = accounts_per_branch
        self._transport_factory = transport_factory
        self._run_id = uuid.uuid4().hex[:8]
        self._started_at_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self._stop_event = threading.Event()
        self._threads: list[threading.Thread] = []
        self._pool_lock = threading.Lock()
        self._account_pool: list[str] = []
        self._recent_writes: deque[dict] = deque(maxlen=1500)
        self._writes_lock = threading.Lock()
        self._surge_until: float = 0.0
        self._surge_timer: threading.Timer | None = None
        self._clients: dict[str, httpx.Client] = {}

    def _make_client(self, device: DeviceState) -> httpx.Client:
        kwargs: dict = {
            "base_url": self.api_base_url,
            "timeout": self.request_timeout,
            "limits": httpx.Limits(max_connections=8, max_keepalive_connections=4),
        }
        if self._transport_factory is not None:
            kwargs["transport"] = self._transport_factory(device)
        elif device.source_ip:
            kwargs["transport"] = httpx.HTTPTransport(local_address=device.source_ip)
        return httpx.Client(**kwargs)

    def _ensure_accounts(self, client: httpx.Client) -> list[str]:
        with self._pool_lock:
            if len(self._account_pool) >= 2:
                return list(self._account_pool)
        created: list[str] = []
        for idx in range(self.accounts_per_branch):
            try:
                resp = client.post(
                    "/api/v1/accounts",
                    json={
                        "full_name": f"Fleet {self.branch_id} Account {idx + 1}",
                        "branch_id": self.branch_id,
                        "currency": "ETB",
                        "initial_balance": "50000.00",
                    },
                    headers={
                        "X-Correlation-ID": (
                            f"fl-boot-{self.branch_id}-{idx + 1}-{uuid.uuid4().hex[:8]}"
                        )
                    },
                )
                if resp.status_code in (200, 201):
                    created.append(resp.json()["account_id"])
            except httpx.HTTPError:
                break
        if created:
            with self._pool_lock:
                self._account_pool.extend(aid for aid in created if aid not in self._account_pool)
                return list(self._account_pool)
        return []

    def _execute_one(
        self, client: httpx.Client, device: DeviceState, seq: int, rng: random.Random
    ) -> None:
        pool = self._ensure_accounts(client)
        if len(pool) < 2:
            with device._lock:
                device.last_error = "BOOTSTRAP_UNAVAILABLE"
                device.network_errors += 1
            record_client_observation(
                branch_id=device.branch_id,
                channel=device.channel,
                operation="BOOTSTRAP",
                outcome="NETWORK_ERROR",
                duration_seconds=0.0,
                device_id=device.device_id,
            )
            return

        ops = ATM_OPERATIONS if device.role == "atm" else TELLER_OPERATIONS
        weights = ATM_WEIGHTS if device.role == "atm" else TELLER_WEIGHTS
        operation = rng.choices(ops, weights=weights, k=1)[0]

        corr_id = f"fl-{device.device_id}-{self._run_id}-{seq:06d}"
        idem_key = f"fl-idem-{device.device_id}-{self._run_id}-{seq:06d}"
        headers = {
            "X-Correlation-ID": corr_id,
            "X-Device-ID": device.device_id,
            "Idempotency-Key": idem_key,
        }

        start = time.perf_counter()
        outcome = "NETWORK_ERROR"
        http_status: int | None = None
        tx_id: str | None = None
        error_code: str | None = None

        try:
            if operation == "BALANCE":
                acct_id = rng.choice(pool)
                resp = client.get(
                    f"/api/v1/accounts/{acct_id}/balance",
                    headers={"X-Correlation-ID": corr_id, "X-Device-ID": device.device_id},
                )
            elif operation == "DEPOSIT":
                acct_id = rng.choice(pool)
                resp = client.post(
                    "/api/v1/transactions/deposit",
                    json={
                        "account_id": acct_id,
                        "amount": _choose_amount(rng, device.role, operation),
                        "branch_id": device.branch_id,
                        "device_id": device.device_id,
                        "channel": device.channel,
                    },
                    headers=headers,
                )
            elif operation == "WITHDRAWAL":
                acct_id = rng.choice(pool)
                resp = client.post(
                    "/api/v1/transactions/withdrawal",
                    json={
                        "account_id": acct_id,
                        "amount": _choose_amount(rng, device.role, operation),
                        "branch_id": device.branch_id,
                        "device_id": device.device_id,
                        "channel": device.channel,
                    },
                    headers=headers,
                )
            else:
                src_id = rng.choice(pool)
                dst_id = rng.choice([aid for aid in pool if aid != src_id])
                resp = client.post(
                    "/api/v1/transactions/transfer",
                    json={
                        "source_account_id": src_id,
                        "destination_account_id": dst_id,
                        "amount": _choose_amount(rng, device.role, operation),
                        "branch_id": device.branch_id,
                        "device_id": device.device_id,
                        "channel": device.channel,
                    },
                    headers=headers,
                )

            http_status = resp.status_code
            if 200 <= resp.status_code < 300:
                outcome = "COMPLETED"
                if operation != "BALANCE":
                    tx_id = resp.json().get("transaction_id")
            else:
                outcome = "REJECTED"
                try:
                    error_code = resp.json().get("error_code")
                except (ValueError, KeyError):
                    error_code = f"HTTP_{resp.status_code}"
        except httpx.HTTPError as exc:
            outcome = "NETWORK_ERROR"
            error_code = type(exc).__name__

        duration_s = time.perf_counter() - start
        duration_ms = round(duration_s * 1000.0, 2)

        with device._lock:
            device.attempts += 1
            device.last_status = http_status
            device.last_error = error_code
            device.last_duration_ms = duration_ms
            device.latencies_ms.append(duration_ms)
            if outcome == "COMPLETED":
                device.completed += 1
            elif outcome == "REJECTED":
                device.rejected += 1
            else:
                device.network_errors += 1

        record_client_observation(
            branch_id=device.branch_id,
            channel=device.channel,
            operation=operation,
            outcome=outcome,
            duration_seconds=duration_s,
            device_id=device.device_id,
        )

        if operation != "BALANCE":
            with self._writes_lock:
                self._recent_writes.append(
                    {
                        "correlation_id": corr_id,
                        "device_id": device.device_id,
                        "branch_id": device.branch_id,
                        "channel": device.channel,
                        "operation": operation,
                        "outcome": outcome,
                        "http_status": http_status,
                        "transaction_id": tx_id,
                        "error_code": error_code,
                    }
                )

    def _device_loop(self, device: DeviceState) -> None:
        rng = random.Random(device.seed)
        client = self._make_client(device)
        self._clients[device.device_id] = client
        seq = 0
        try:
            while not self._stop_event.is_set():
                with device._lock:
                    enabled = device.enabled
                    rate = device.rate_per_sec
                TRAFFIC_GENERATOR_DEVICE_ACTIVE.labels(
                    branch_id=device.branch_id,
                    device_id=device.device_id,
                    channel=device.channel,
                ).set(1 if enabled and rate > 0 else 0)
                TRAFFIC_GENERATOR_DEVICE_RATE_TARGET.labels(
                    branch_id=device.branch_id,
                    device_id=device.device_id,
                    channel=device.channel,
                ).set(rate if enabled else 0.0)

                if not enabled or rate <= 0.0:
                    self._stop_event.wait(timeout=0.25)
                    continue

                interval = 1.0 / min(rate, 25.0)  # Safe per-device ceiling
                t0 = time.monotonic()
                seq += 1
                self._execute_one(client, device, seq, rng)
                elapsed = time.monotonic() - t0
                sleep_for = max(0.0, interval - elapsed)
                if sleep_for > 0:
                    self._stop_event.wait(timeout=sleep_for)
        finally:
            TRAFFIC_GENERATOR_DEVICE_ACTIVE.labels(
                branch_id=device.branch_id,
                device_id=device.device_id,
                channel=device.channel,
            ).set(0)
            client.close()

    def start(self) -> None:
        self._stop_event.clear()
        TRAFFIC_GENERATOR_ACTIVE.set(1)
        for device in self.devices.values():
            TRAFFIC_GENERATOR_DEVICE_ACTIVE.labels(
                branch_id=device.branch_id,
                device_id=device.device_id,
                channel=device.channel,
            ).set(1 if device.enabled and device.rate_per_sec > 0 else 0)
            TRAFFIC_GENERATOR_DEVICE_RATE_TARGET.labels(
                branch_id=device.branch_id,
                device_id=device.device_id,
                channel=device.channel,
            ).set(device.rate_per_sec if device.enabled else 0.0)
            t = threading.Thread(
                target=self._device_loop,
                args=(device,),
                name=f"fleet-{device.device_id}",
                daemon=True,
            )
            self._threads.append(t)
            t.start()

    def stop(self) -> None:
        if self._surge_timer is not None:
            self._surge_timer.cancel()
        self._stop_event.set()
        for t in self._threads:
            t.join(timeout=5.0)
        self._threads.clear()
        TRAFFIC_GENERATOR_ACTIVE.set(0)

    def set_branch_enabled(self, enabled: bool) -> None:
        for d in self.devices.values():
            with d._lock:
                d.enabled = enabled

    def set_rate(
        self, rate_per_sec: float, *, device_id: str | None = None, update_baseline: bool = True
    ) -> None:
        clamped = max(0.0, min(25.0, float(rate_per_sec)))
        targets = (
            [self.devices[device_id]]
            if device_id and device_id in self.devices
            else list(self.devices.values())
        )
        for d in targets:
            with d._lock:
                d.rate_per_sec = clamped
                if update_baseline:
                    d.baseline_rate_per_sec = clamped

    def update_device(
        self, device_id: str, *, enabled: bool | None = None, rate_per_sec: float | None = None
    ) -> bool:
        d = self.devices.get(device_id)
        if d is None:
            return False
        with d._lock:
            if enabled is not None:
                d.enabled = enabled
            if rate_per_sec is not None:
                clamped = max(0.0, min(25.0, float(rate_per_sec)))
                d.rate_per_sec = clamped
                d.baseline_rate_per_sec = clamped
        return True

    def trigger_surge(self, *, multiplier: float = 4.0, duration_seconds: float = 30.0) -> None:
        mult = max(1.0, min(20.0, float(multiplier)))
        dur = max(5.0, min(180.0, float(duration_seconds)))
        if self._surge_timer is not None:
            self._surge_timer.cancel()
        for d in self.devices.values():
            with d._lock:
                d.rate_per_sec = min(25.0, max(0.5, d.baseline_rate_per_sec * mult))
        self._surge_until = time.monotonic() + dur

        def _revert() -> None:
            for d in self.devices.values():
                with d._lock:
                    d.rate_per_sec = d.baseline_rate_per_sec
            self._surge_until = 0.0

        self._surge_timer = threading.Timer(dur, _revert)
        self._surge_timer.daemon = True
        self._surge_timer.start()

    def status(self) -> dict:
        devs = [d.snapshot() for d in self.devices.values()]
        return {
            "branch_id": self.branch_id,
            "healthy": True,
            "started_at_utc": self._started_at_utc,
            "run_id": self._run_id,
            "api_base_url": self.api_base_url,
            "device_count": len(devs),
            "enabled_count": sum(1 for d in devs if d["enabled"]),
            "total_rate_target": round(sum(d["rate_per_sec"] for d in devs if d["enabled"]), 3),
            "surge_remaining_seconds": max(0.0, round(self._surge_until - time.monotonic(), 1))
            if self._surge_until
            else 0.0,
            "total_attempts": sum(d["attempts"] for d in devs),
            "total_completed": sum(d["completed"] for d in devs),
            "total_rejected": sum(d["rejected"] for d in devs),
            "total_network_errors": sum(d["network_errors"] for d in devs),
            "devices": devs,
        }

    def recent_writes(self, limit: int = 500) -> list[dict]:
        with self._writes_lock:
            items = list(self._recent_writes)
        return items[-max(1, min(1500, limit)) :]


def start_control_server(
    fleet: BranchFleet, *, host: str = "0.0.0.0", port: int = 9106
) -> ThreadingHTTPServer:
    """Expose lightweight HTTP JSON controls for the local lab experiment panel."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _fmt: str, *_args) -> None:
            return

        def _send_json(self, code: int, payload: dict) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0:
                return {}
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path == "/status":
                self._send_json(200, fleet.status())
            elif path == "/recent-writes":
                self._send_json(
                    200, {"branch_id": fleet.branch_id, "writes": fleet.recent_writes()}
                )
            elif path == "/health":
                self._send_json(200, {"status": "ok", "branch_id": fleet.branch_id})
            else:
                self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            try:
                body = self._read_json()
            except ValueError:
                self._send_json(400, {"error": "invalid_json"})
                return

            if path == "/start":
                fleet.set_branch_enabled(True)
                self._send_json(200, fleet.status())
            elif path == "/stop":
                fleet.set_branch_enabled(False)
                self._send_json(200, fleet.status())
            elif path == "/rate":
                if "rate_per_sec" not in body:
                    self._send_json(400, {"error": "rate_per_sec_required"})
                    return
                fleet.set_rate(body["rate_per_sec"], device_id=body.get("device_id"))
                self._send_json(200, fleet.status())
            elif path == "/device":
                did = body.get("device_id")
                if not did or not fleet.update_device(
                    did, enabled=body.get("enabled"), rate_per_sec=body.get("rate_per_sec")
                ):
                    self._send_json(404, {"error": "device_not_found"})
                    return
                self._send_json(200, fleet.status())
            elif path == "/surge":
                fleet.trigger_surge(
                    multiplier=body.get("multiplier", 4.0),
                    duration_seconds=body.get("duration_seconds", 30.0),
                )
                self._send_json(200, fleet.status())
            else:
                self._send_json(404, {"error": "not_found"})

    class _ReusableServer(ThreadingHTTPServer):
        allow_reuse_address = True

    server = _ReusableServer((host, port), Handler)
    thread = threading.Thread(
        target=server.serve_forever, name=f"ctrl-{fleet.branch_id}", daemon=True
    )
    thread.start()
    return server
