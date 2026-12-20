"""Reconcile client-observed traffic generator outcomes against database records."""

from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from generator.runner import GeneratorStats


@dataclass
class ReconciliationReport:
    """Comparison between traffic-generator write records and database state."""

    run_id: str
    client_completed_writes: int
    client_rejected_writes: int
    client_network_errors: int
    db_completed_writes: int
    db_failed_writes: int
    ambiguous_committed_writes: int = 0
    ambiguous_failed_writes: int = 0
    ambiguous_unreached_writes: int = 0
    ledger_balanced: bool = True
    ambiguous_details: list[str] = field(default_factory=list)
    mismatches: list[str] = field(default_factory=list)

    @property
    def matched(self) -> bool:
        return len(self.mismatches) == 0 and self.ledger_balanced


def reconcile_with_session(session: Session, stats: GeneratorStats) -> ReconciliationReport:
    """Compare generated write operations with stored transaction and ledger rows."""
    write_records = stats.write_records
    corr_ids = [r.correlation_id for r in write_records]

    client_completed = [r for r in write_records if r.outcome == "COMPLETED"]
    client_rejected = [r for r in write_records if r.outcome == "REJECTED"]
    client_net_err = [r for r in write_records if r.outcome == "NETWORK_ERROR"]

    db_rows: dict[str, tuple[str, str, str, str, str, str | None]] = {}
    for offset in range(0, len(corr_ids), 200):
        chunk = corr_ids[offset : offset + 200]
        placeholders = ", ".join(f":c{i}" for i in range(len(chunk)))
        params = {f"c{i}": cid for i, cid in enumerate(chunk)}
        rows = session.execute(
            text(
                f"SELECT id, correlation_id, status, branch_id, channel, transaction_type, "
                f"device_id FROM transactions WHERE correlation_id IN ({placeholders})"
            ),
            params,
        ).all()
        for row in rows:
            db_rows[row.correlation_id] = (
                str(row.id),
                row.status,
                row.branch_id,
                row.channel,
                row.transaction_type,
                row.device_id,
            )

    mismatches: list[str] = []
    db_completed_count = 0
    db_failed_count = 0

    for rec in client_completed:
        db_row = db_rows.get(rec.correlation_id)
        if db_row is None:
            mismatches.append(f"Missing COMPLETED DB transaction for {rec.correlation_id}")
            continue
        tx_id, status, branch_id, channel, tx_type, db_device_id = db_row
        if status != "COMPLETED":
            mismatches.append(f"{rec.correlation_id}: client COMPLETED vs DB {status}")
        else:
            db_completed_count += 1
        if rec.transaction_id and tx_id.replace("-", "") != rec.transaction_id.replace("-", ""):
            mismatches.append(
                f"{rec.correlation_id}: tx_id mismatch {rec.transaction_id} vs {tx_id}"
            )
        if (branch_id, channel, tx_type) != (rec.branch_id, rec.channel, rec.operation):
            mismatches.append(f"{rec.correlation_id}: metadata mismatch")
        if rec.device_id and db_device_id != rec.device_id:
            mismatches.append(
                f"{rec.correlation_id}: device_id mismatch {rec.device_id} vs {db_device_id}"
            )

    for rec in client_rejected:
        db_row = db_rows.get(rec.correlation_id)
        if db_row is None:
            mismatches.append(f"Missing FAILED DB transaction for {rec.correlation_id}")
            continue
        _, status, _, _, _, _ = db_row
        if status != "FAILED":
            mismatches.append(f"{rec.correlation_id}: client REJECTED vs DB {status}")
        else:
            db_failed_count += 1

    ambiguous_committed = 0
    ambiguous_failed = 0
    ambiguous_unreached = 0
    ambiguous_details: list[str] = []

    for rec in client_net_err:
        db_row = db_rows.get(rec.correlation_id)
        if db_row is None:
            ambiguous_unreached += 1
            err = rec.error_code or "NETWORK_ERROR"
            ambiguous_details.append(f"{rec.correlation_id}: {err} -> unreached (no DB row)")
            continue
        tx_id, status, _, _, _, _ = db_row
        if status == "COMPLETED":
            ambiguous_committed += 1
            db_completed_count += 1
            ambiguous_details.append(
                f"{rec.correlation_id}: {rec.error_code or 'NETWORK_ERROR'} -> committed ({tx_id})"
            )
        elif status == "FAILED":
            ambiguous_failed += 1
            db_failed_count += 1
            ambiguous_details.append(
                f"{rec.correlation_id}: {rec.error_code or 'NETWORK_ERROR'} -> failed ({tx_id})"
            )
        else:
            mismatches.append(f"{rec.correlation_id}: unexpected DB status {status} on timeout")

    # Verify global ledger reconciliation: SUM(CREDIT) - SUM(DEBIT) == SUM(accounts.balance)
    acct_sum = Decimal(
        str(session.execute(text("SELECT COALESCE(SUM(balance), 0) FROM accounts")).scalar_one())
    ).quantize(Decimal("0.01"))
    credit_sum = Decimal(
        str(
            session.execute(
                text(
                    "SELECT COALESCE(SUM(amount), 0) FROM ledger_entries "
                    "WHERE entry_direction = 'CREDIT'"
                )
            ).scalar_one()
        )
    ).quantize(Decimal("0.01"))
    debit_sum = Decimal(
        str(
            session.execute(
                text(
                    "SELECT COALESCE(SUM(amount), 0) FROM ledger_entries "
                    "WHERE entry_direction = 'DEBIT'"
                )
            ).scalar_one()
        )
    ).quantize(Decimal("0.01"))
    ledger_balanced = (credit_sum - debit_sum) == acct_sum
    if not ledger_balanced:
        mismatches.append(
            f"Ledger imbalance: credits({credit_sum}) - debits({debit_sum}) != balances({acct_sum})"
        )

    return ReconciliationReport(
        run_id=stats.run_id,
        client_completed_writes=len(client_completed),
        client_rejected_writes=len(client_rejected),
        client_network_errors=len(client_net_err),
        db_completed_writes=db_completed_count,
        db_failed_writes=db_failed_count,
        ambiguous_committed_writes=ambiguous_committed,
        ambiguous_failed_writes=ambiguous_failed,
        ambiguous_unreached_writes=ambiguous_unreached,
        ledger_balanced=ledger_balanced,
        ambiguous_details=ambiguous_details,
        mismatches=mismatches,
    )


def reconcile_with_database_url(database_url: str, stats: GeneratorStats) -> ReconciliationReport:
    """Open a SQLAlchemy session from database_url and reconcile outcomes."""
    engine = create_engine(database_url, future=True)
    try:
        with Session(engine) as session:
            return reconcile_with_session(session, stats)
    finally:
        engine.dispose()
