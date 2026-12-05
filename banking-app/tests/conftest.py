"""Shared pytest fixtures for unit and integration tests."""

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import get_db
from app.main import create_app


def _configure_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    dbapi_connection.isolation_level = None
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=10000")
    cursor.close()


def _sqlite_begin_immediate(conn) -> None:
    conn.exec_driver_sql("BEGIN IMMEDIATE")


@pytest.fixture(scope="session")
def test_db_url(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Use TEST_DATABASE_URL (e.g., PostgreSQL in Docker) or an isolated SQLite test DB."""
    env_url = os.getenv("TEST_DATABASE_URL")
    if env_url:
        return env_url
    db_file = tmp_path_factory.mktemp("db") / "banking_test.sqlite"
    return f"sqlite:///{db_file.as_posix()}"


@pytest.fixture(scope="session")
def db_engine(test_db_url: str) -> Generator[Engine, None, None]:
    """Create database engine and apply Alembic migrations."""
    is_sqlite = test_db_url.startswith("sqlite")
    kwargs: dict = {"future": True, "pool_pre_ping": True}
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}

    engine = create_engine(test_db_url, **kwargs)
    if is_sqlite:
        event.listen(engine, "connect", _configure_sqlite_pragmas)
        event.listen(engine, "begin", _sqlite_begin_immediate)

    alembic_ini = Path(__file__).resolve().parents[1] / "alembic.ini"
    alembic_cfg = Config(str(alembic_ini))
    os.environ["DATABASE_URL"] = test_db_url
    command.upgrade(alembic_cfg, "head")

    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def session_factory(db_engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=db_engine, autoflush=False, autocommit=False, expire_on_commit=False)


@pytest.fixture(autouse=True)
def clean_database(db_engine: Engine) -> Generator[None, None, None]:
    """Ensure each test runs against empty tables."""
    with db_engine.begin() as conn:
        for table_name in (
            "idempotency_records",
            "ledger_entries",
            "transactions",
            "accounts",
            "customers",
        ):
            conn.execute(text(f"DELETE FROM {table_name}"))
    yield


@pytest.fixture()
def db_session(session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    with session_factory() as session:
        yield session


@pytest.fixture()
def client(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[TestClient, None, None]:
    """FastAPI TestClient backed by the isolated test database."""
    monkeypatch.setenv("SKIP_DB_STARTUP_WAIT", "true")
    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
