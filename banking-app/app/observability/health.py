"""Health, readiness, and Prometheus metrics endpoints."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Response, status
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db
from app.schemas.health import LivenessResponse, ReadinessResponse

router = APIRouter(tags=["observability"])


@router.get("/health/live", response_model=LivenessResponse, status_code=status.HTTP_200_OK)
async def health_live() -> LivenessResponse:
    """Process liveness check."""
    settings = get_settings()
    return LivenessResponse(
        status="alive",
        service=settings.app_name,
        environment=settings.app_env,
        timestamp=datetime.now(timezone.utc),
    )


@router.get("/health/ready", response_model=ReadinessResponse)
def health_ready(response: Response, db: Session = Depends(get_db)) -> ReadinessResponse:
    """Readiness check verifying database connectivity."""
    settings = get_settings()
    try:
        db.execute(text("SELECT 1"))
        return ReadinessResponse(
            status="ready",
            database="up",
            service=settings.app_name,
            timestamp=datetime.now(timezone.utc),
        )
    except SQLAlchemyError:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadinessResponse(
            status="not_ready",
            database="down",
            service=settings.app_name,
            timestamp=datetime.now(timezone.utc),
        )


@router.get("/metrics")
async def prometheus_metrics() -> Response:
    """Expose Prometheus metrics in text exposition format."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
