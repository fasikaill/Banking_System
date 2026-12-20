"""Integration test verifying Alembic upgrade and downgrade roundtrip."""

import os
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect

from alembic import command


def test_alembic_upgrade_and_downgrade_roundtrip(tmp_path: Path) -> None:
    """Verify migrations apply cleanly to an empty DB and roll back cleanly."""
    db_file = tmp_path / "migration_roundtrip.sqlite"
    url = f"sqlite:///{db_file.as_posix()}"
    alembic_ini = Path(__file__).resolve().parents[2] / "alembic.ini"
    alembic_cfg = Config(str(alembic_ini))

    prev_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url
    try:
        command.upgrade(alembic_cfg, "head")
        engine = create_engine(url)
        tables_after_upgrade = set(inspect(engine).get_table_names())
        assert {
            "customers",
            "accounts",
            "transactions",
            "ledger_entries",
            "idempotency_records",
        }.issubset(tables_after_upgrade)
        engine.dispose()

        command.downgrade(alembic_cfg, "base")
        engine = create_engine(url)
        tables_after_downgrade = set(inspect(engine).get_table_names())
        assert "accounts" not in tables_after_downgrade
        assert "transactions" not in tables_after_downgrade
        engine.dispose()
    finally:
        if prev_url is not None:
            os.environ["DATABASE_URL"] = prev_url
        else:
            os.environ.pop("DATABASE_URL", None)
