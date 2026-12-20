"""FastAPI application entrypoint for the synthetic banking MVP."""

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.v1.router import api_v1_router
from app.core.config import get_settings
from app.core.exceptions import BankingError
from app.db.session import wait_for_database
from app.logging.context import get_correlation_id
from app.logging.json_logger import configure_logging
from app.observability.faults import router as faults_router
from app.observability.health import router as observability_router
from app.observability.middleware import CORRELATION_ID_HEADER, ObservabilityMiddleware
from app.schemas.health import ErrorResponse


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    configure_logging(
        service_name=settings.app_name,
        environment=settings.app_env,
        log_level=settings.log_level,
        log_file_path=settings.log_file_path,
    )
    if os.getenv("SKIP_DB_STARTUP_WAIT", "").lower() != "true":
        wait_for_database()
    yield


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()
    configure_logging(
        service_name=settings.app_name,
        environment=settings.app_env,
        log_level=settings.log_level,
        log_file_path=settings.log_file_path,
    )

    app = FastAPI(
        title="Synthetic Banking & Observability Prototype API",
        version="0.1.0",
        description=(
            "Educational banking-style API for network-observability lab simulations. "
            "Synthetic data only; not for production use."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(ObservabilityMiddleware)
    app.include_router(observability_router)
    app.include_router(faults_router)
    app.include_router(api_v1_router)

    @app.exception_handler(BankingError)
    async def banking_error_handler(_request: Request, exc: BankingError) -> JSONResponse:
        correlation_id = get_correlation_id()
        payload = ErrorResponse(
            error_code=exc.error_code,
            message=exc.message,
            correlation_id=correlation_id,
        )
        headers = {CORRELATION_ID_HEADER: correlation_id} if correlation_id else {}
        return JSONResponse(
            status_code=exc.status_code,
            content=payload.model_dump(),
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        correlation_id = get_correlation_id()
        errors = exc.errors()
        first_msg = (
            errors[0].get("msg", "Invalid request input.") if errors else "Invalid request input."
        )
        payload = ErrorResponse(
            error_code="VALIDATION_ERROR",
            message=str(first_msg),
            correlation_id=correlation_id,
        )
        headers = {CORRELATION_ID_HEADER: correlation_id} if correlation_id else {}
        return JSONResponse(
            status_code=422,
            content=payload.model_dump(),
            headers=headers,
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(_request: Request, _exc: Exception) -> JSONResponse:
        correlation_id = get_correlation_id()
        payload = ErrorResponse(
            error_code="INTERNAL_SERVER_ERROR",
            message="An internal error occurred.",
            correlation_id=correlation_id,
        )
        headers = {CORRELATION_ID_HEADER: correlation_id} if correlation_id else {}
        return JSONResponse(
            status_code=500,
            content=payload.model_dump(),
            headers=headers,
        )

    return app


app = create_app()
