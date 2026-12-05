"""Integration test reconciling traffic generator outcomes with banking DB & API metrics."""

import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

# Make banking-app importable when running traffic-generator tests standalone.
REPO_ROOT = Path(__file__).resolve().parents[2]
BANKING_APP_DIR = REPO_ROOT / "banking-app"
if str(BANKING_APP_DIR) not in sys.path:
    sys.path.insert(0, str(BANKING_APP_DIR))

from app.db.session import get_db  # noqa: E402
from app.main import create_app  # noqa: E402

from generator.config import GeneratorConfig  # noqa: E402
from generator.reconcile import reconcile_with_session  # noqa: E402
from generator.runner import run_traffic  # noqa: E402


def _configure_sqlite(dbapi_connection, _record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def test_traffic_generator_reconciles_with_database_and_api_metrics(
    tmp_path: Path, monkeypatch
) -> None:
    db_url = os.getenv("TEST_DATABASE_URL")
    is_sqlite = not db_url
    if is_sqlite:
        db_url = f"sqlite:///{(tmp_path / 'tg_reconcile.sqlite').as_posix()}"

    engine = create_engine(
        db_url,
        future=True,
        connect_args={"check_same_thread": False} if is_sqlite else {},
    )
    if is_sqlite:
        event.listen(engine, "connect", _configure_sqlite)

    alembic_cfg = Config(str(BANKING_APP_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BANKING_APP_DIR / "alembic"))
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("SKIP_DB_STARTUP_WAIT", "true")
    command.upgrade(alembic_cfg, "head")

    # Clean tables when running against shared Postgres CI DB
    with engine.begin() as conn:
        for table in (
            "idempotency_records",
            "ledger_entries",
            "transactions",
            "accounts",
            "customers",
        ):
            conn.execute(text(f"DELETE FROM {table}"))

    session_factory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    app = create_app()

    def _override_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db

    cfg = GeneratorConfig(
        target_base_url="http://testserver",
        request_rate_per_sec=0.0,
        max_requests=48,
        random_seed=20261205,
        deterministic=True,
        bootstrap_accounts_per_branch=2,
    )

    with TestClient(app) as client:
        stats = run_traffic(client, cfg, run_id="ci_recon")
        metrics_resp = client.get("/metrics")
        assert metrics_resp.status_code == 200
        assert "banking_transactions_total" in metrics_resp.text

    assert stats.total_attempts == 48

    with Session(engine) as session:
        report = reconcile_with_session(session, stats)

    assert report.matched, f"Reconciliation mismatches: {report.mismatches}"
    assert report.client_network_errors == 0
    assert report.client_completed_writes == report.db_completed_writes
    assert report.client_rejected_writes == report.db_failed_writes
    assert report.ledger_balanced is True

    engine.dispose()


def test_reconcile_handles_ambiguous_network_timeouts(tmp_path: Path, monkeypatch) -> None:
    """Verify reconciliation classifies committed vs unreached network timeouts accurately."""
    import httpx

    from generator.runner import AttemptRecord, GeneratorStats

    db_url = os.getenv("TEST_DATABASE_URL")
    is_sqlite = not db_url
    if is_sqlite:
        db_url = f"sqlite:///{(tmp_path / 'tg_timeout_recon.sqlite').as_posix()}"

    engine = create_engine(
        db_url,
        future=True,
        connect_args={"check_same_thread": False} if is_sqlite else {},
    )
    if is_sqlite:
        event.listen(engine, "connect", _configure_sqlite)

    alembic_cfg = Config(str(BANKING_APP_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BANKING_APP_DIR / "alembic"))
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("SKIP_DB_STARTUP_WAIT", "true")
    command.upgrade(alembic_cfg, "head")

    with engine.begin() as conn:
        for table in (
            "idempotency_records",
            "ledger_entries",
            "transactions",
            "accounts",
            "customers",
        ):
            conn.execute(text(f"DELETE FROM {table}"))

    session_factory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    app = create_app()

    def _override_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db

    with TestClient(app) as client:
        acct = client.post(
            "/api/v1/accounts",
            json={"full_name": "Timeout Lab", "branch_id": "BR-01", "initial_balance": "100.00"},
        ).json()

        # Simulate a deposit that actually committed on server before client timed out.
        committed_corr = "tg-timeout-committed-1"
        dep = client.post(
            "/api/v1/transactions/deposit",
            json={
                "account_id": acct["account_id"],
                "amount": "50.00",
                "branch_id": "BR-01",
                "channel": "API",
            },
            headers={"X-Correlation-ID": committed_corr, "Idempotency-Key": "to-key-1"},
        )
        assert dep.status_code == 201

    stats = GeneratorStats(run_id="timeout_test")
    stats.add(
        AttemptRecord(
            sequence=1,
            branch_id="BR-01",
            channel="API",
            operation="DEPOSIT",
            outcome="NETWORK_ERROR",
            http_status=None,
            correlation_id=committed_corr,
            transaction_id=None,
            error_code=httpx.ReadTimeout.__name__,
            duration_ms=5000.0,
        )
    )
    stats.add(
        AttemptRecord(
            sequence=2,
            branch_id="BR-02",
            channel="ATM",
            operation="WITHDRAWAL",
            outcome="NETWORK_ERROR",
            http_status=None,
            correlation_id="tg-timeout-unreached-2",
            transaction_id=None,
            error_code=httpx.ConnectTimeout.__name__,
            duration_ms=5000.0,
        )
    )

    with Session(engine) as session:
        report = reconcile_with_session(session, stats)

    assert report.matched is True
    assert report.client_network_errors == 2
    assert report.ambiguous_committed_writes == 1
    assert report.ambiguous_unreached_writes == 1
    assert report.db_completed_writes == 1
    assert report.ledger_balanced is True

    engine.dispose()
