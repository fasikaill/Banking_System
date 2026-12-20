"""Configurable synthetic banking traffic runner."""

import json
import logging
import random
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import Decimal

import httpx

from generator.config import GeneratorConfig
from generator.metrics import TRAFFIC_GENERATOR_ACTIVE, record_client_observation

logger = logging.getLogger(__name__)

OPERATIONS = ("BALANCE", "DEPOSIT", "WITHDRAWAL", "TRANSFER")
OPERATION_WEIGHTS = (25, 25, 25, 25)


@dataclass
class AttemptRecord:
    """Single client-observed request result."""

    sequence: int
    branch_id: str
    channel: str
    operation: str
    outcome: str
    http_status: int | None
    correlation_id: str
    transaction_id: str | None
    error_code: str | None
    duration_ms: float
    device_id: str | None = None


@dataclass
class GeneratorStats:
    """Thread-safe aggregated client-side outcomes and timings for reconciliation."""

    run_id: str
    total_attempts: int = 0
    counts_by_key: dict[tuple[str, str, str, str], int] = field(default_factory=dict)
    latencies_ms_by_branch: dict[str, list[float]] = field(default_factory=dict)
    records: list[AttemptRecord] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def add(self, rec: AttemptRecord) -> None:
        with self._lock:
            self.total_attempts += 1
            key = (rec.branch_id, rec.channel, rec.operation, rec.outcome)
            self.counts_by_key[key] = self.counts_by_key.get(key, 0) + 1
            self.latencies_ms_by_branch.setdefault(rec.branch_id, []).append(rec.duration_ms)
            self.records.append(rec)

    @property
    def write_records(self) -> list[AttemptRecord]:
        with self._lock:
            return [r for r in self.records if r.operation in ("DEPOSIT", "WITHDRAWAL", "TRANSFER")]

    def summary(self) -> dict:
        with self._lock:
            branch_latency = {}
            for branch_id, values in sorted(self.latencies_ms_by_branch.items()):
                ordered = sorted(values)
                p95_idx = min(len(ordered) - 1, int(0.95 * len(ordered)))
                branch_latency[branch_id] = {
                    "count": len(ordered),
                    "avg_ms": round(sum(ordered) / len(ordered), 2),
                    "p95_ms": round(ordered[p95_idx], 2),
                    "max_ms": round(ordered[-1], 2),
                }
            breakdown = {
                f"{b}|{c}|{op}|{out}": cnt
                for (b, c, op, out), cnt in sorted(self.counts_by_key.items())
            }
            return {
                "run_id": self.run_id,
                "total_attempts": self.total_attempts,
                "breakdown": breakdown,
                "branch_latency_ms": branch_latency,
            }


def bootstrap_accounts(
    client: httpx.Client,
    config: GeneratorConfig,
    *,
    initial_balance: str = "500.00",
) -> dict[str, list[str]]:
    """Create a synthetic working pool of accounts per configured branch via the API."""
    pool: dict[str, list[str]] = {branch: [] for branch in config.branches}
    for branch in config.branches:
        for idx in range(config.bootstrap_accounts_per_branch):
            resp = client.post(
                "/api/v1/accounts",
                json={
                    "full_name": f"TG {branch} User {idx + 1}",
                    "branch_id": branch,
                    "currency": "ETB",
                    "initial_balance": initial_balance,
                },
                headers={"X-Correlation-ID": f"tg-boot-{branch}-{idx + 1}-{uuid.uuid4().hex[:8]}"},
            )
            resp.raise_for_status()
            pool[branch].append(resp.json()["account_id"])
    return pool


def _choose_amount(rng: random.Random, operation: str) -> str:
    # 15% of withdrawals/transfers intentionally try a large amount to exercise INSUFFICIENT_FUNDS.
    if operation in ("WITHDRAWAL", "TRANSFER") and rng.random() < 0.15:
        return "5000.00"
    cents = rng.randint(1000, 15000)
    return str((Decimal(cents) / Decimal("100")).quantize(Decimal("0.01")))


def _execute_single_request(
    client: httpx.Client,
    *,
    seq: int,
    run_id: str,
    branch_id: str,
    channel: str,
    operation: str,
    account_pool: dict[str, list[str]],
    rng: random.Random,
) -> AttemptRecord:
    all_accounts = [aid for aids in account_pool.values() for aid in aids]
    branch_accounts = account_pool.get(branch_id) or all_accounts
    correlation_id = f"tg-{run_id}-{seq:06d}"
    idem_key = f"tg-idem-{run_id}-{seq:06d}"
    headers = {"X-Correlation-ID": correlation_id, "Idempotency-Key": idem_key}

    start = time.perf_counter()
    http_status: int | None = None
    tx_id: str | None = None
    error_code: str | None = None
    outcome = "NETWORK_ERROR"

    try:
        if operation == "BALANCE":
            acct_id = rng.choice(branch_accounts)
            resp = client.get(
                f"/api/v1/accounts/{acct_id}/balance",
                headers={"X-Correlation-ID": correlation_id},
            )
        elif operation == "DEPOSIT":
            acct_id = rng.choice(branch_accounts)
            resp = client.post(
                "/api/v1/transactions/deposit",
                json={
                    "account_id": acct_id,
                    "amount": _choose_amount(rng, operation),
                    "branch_id": branch_id,
                    "channel": channel,
                },
                headers=headers,
            )
        elif operation == "WITHDRAWAL":
            acct_id = rng.choice(branch_accounts)
            resp = client.post(
                "/api/v1/transactions/withdrawal",
                json={
                    "account_id": acct_id,
                    "amount": _choose_amount(rng, operation),
                    "branch_id": branch_id,
                    "channel": channel,
                },
                headers=headers,
            )
        else:
            src_id = rng.choice(branch_accounts)
            candidates = [aid for aid in all_accounts if aid != src_id]
            dst_id = rng.choice(candidates)
            resp = client.post(
                "/api/v1/transactions/transfer",
                json={
                    "source_account_id": src_id,
                    "destination_account_id": dst_id,
                    "amount": _choose_amount(rng, operation),
                    "branch_id": branch_id,
                    "channel": channel,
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

    duration_seconds = time.perf_counter() - start
    record_client_observation(
        branch_id=branch_id,
        channel=channel,
        operation=operation,
        outcome=outcome,
        duration_seconds=duration_seconds,
    )
    return AttemptRecord(
        sequence=seq,
        branch_id=branch_id,
        channel=channel,
        operation=operation,
        outcome=outcome,
        http_status=http_status,
        correlation_id=correlation_id,
        transaction_id=tx_id,
        error_code=error_code,
        duration_ms=round(duration_seconds * 1000.0, 2),
    )


def run_traffic(
    client: httpx.Client,
    config: GeneratorConfig,
    *,
    account_pool: dict[str, list[str]] | None = None,
    stop_event: threading.Event | None = None,
    run_id: str | None = None,
) -> GeneratorStats:
    """Execute synthetic banking workload with configurable concurrency and rate pacing."""
    active_run_id = run_id or uuid.uuid4().hex[:10]
    pool = account_pool or bootstrap_accounts(client, config)
    stats = GeneratorStats(run_id=active_run_id)

    interval = 1.0 / config.request_rate_per_sec if config.request_rate_per_sec > 0 else 0.0
    deadline = time.monotonic() + config.duration_seconds if config.duration_seconds > 0 else None

    seq_lock = threading.Lock()
    seq_counter = 0
    next_slot = time.monotonic()

    def _claim_next_slot() -> int | None:
        nonlocal seq_counter, next_slot
        while True:
            if stop_event is not None and stop_event.is_set():
                return None
            if deadline is not None and time.monotonic() >= deadline:
                return None
            with seq_lock:
                if config.max_requests > 0 and seq_counter >= config.max_requests:
                    return None
                if interval <= 0:
                    seq_counter += 1
                    return seq_counter
                now = time.monotonic()
                if now >= next_slot:
                    seq_counter += 1
                    next_slot = max(now, next_slot) + interval
                    return seq_counter
                wait_for = next_slot - now
            if stop_event is not None:
                stop_event.wait(timeout=min(wait_for, 0.05))
            else:
                time.sleep(min(wait_for, 0.05))

    def _worker(worker_idx: int) -> None:
        rng = (
            random.Random(config.random_seed + worker_idx)
            if config.deterministic
            else random.Random()
        )
        while True:
            seq = _claim_next_slot()
            if seq is None:
                break
            branch_id = rng.choice(config.branches)
            channel = rng.choice(config.channels)
            operation = rng.choices(OPERATIONS, weights=OPERATION_WEIGHTS, k=1)[0]
            rec = _execute_single_request(
                client,
                seq=seq,
                run_id=active_run_id,
                branch_id=branch_id,
                channel=channel,
                operation=operation,
                account_pool=pool,
                rng=rng,
            )
            stats.add(rec)

    TRAFFIC_GENERATOR_ACTIVE.set(1)
    try:
        if config.concurrency <= 1:
            _worker(0)
        else:
            with ThreadPoolExecutor(max_workers=config.concurrency) as executor:
                futures = [executor.submit(_worker, idx) for idx in range(config.concurrency)]
                for future in futures:
                    future.result()
    finally:
        TRAFFIC_GENERATOR_ACTIVE.set(0)

    logger.info(json.dumps({"event": "traffic_run_finished", **stats.summary()}))
    return stats
