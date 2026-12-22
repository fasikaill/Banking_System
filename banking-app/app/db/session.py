"""SQLAlchemy engine and session factory with database readiness retry."""

import logging
import time
from typing import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


def build_engine(settings: Settings | None = None) -> Engine:
    """Create a configured SQLAlchemy Engine for PostgreSQL or test databases."""
    cfg = settings or get_settings()
    kwargs: dict = {
        "pool_pre_ping": True,
        "future": True,
    }
    if not cfg.database_url.startswith("sqlite"):
        kwargs["pool_size"] = cfg.db_pool_size
        kwargs["max_overflow"] = cfg.db_max_overflow
        kwargs["pool_timeout"] = 5
        kwargs["pool_recycle"] = 300
        kwargs["connect_args"] = {"options": "-c idle_in_transaction_session_timeout=15000"}
    return create_engine(cfg.database_url, **kwargs)


engine = build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def wait_for_database(
    target_engine: Engine | None = None,
    *,
    max_retries: int | None = None,
    retry_delay_seconds: float | None = None,
) -> None:
    """Wait until the configured database accepts queries or raise the last error."""
    cfg = get_settings()
    eng = target_engine or engine
    retries = max_retries if max_retries is not None else cfg.db_connect_max_retries
    delay = (
        retry_delay_seconds
        if retry_delay_seconds is not None
        else cfg.db_connect_retry_delay_seconds
    )

    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            with eng.connect() as conn:
                conn.execute(text("SELECT 1"))
            logger.info("Database connectivity verified.", extra={"status": "ready"})
            return
        except SQLAlchemyError as exc:
            last_error = exc
            logger.warning(
                "Database not ready yet; retrying.",
                extra={"status": "retrying", "error_code": "DB_CONNECT_RETRY"},
            )
            if attempt < retries:
                time.sleep(delay)

    assert last_error is not None
    raise last_error


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency providing a scoped SQLAlchemy Session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
