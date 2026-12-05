"""HTTP correlation ID propagation, structured request logging, and metrics middleware."""

import logging
import re
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import get_settings
from app.logging.context import clear_log_context, set_correlation_id, update_log_context
from app.observability.metrics import (
    HTTP_REQUEST_DURATION_SECONDS,
    HTTP_REQUESTS_IN_FLIGHT,
    HTTP_REQUESTS_TOTAL,
    status_class_for_code,
)

logger = logging.getLogger("app.http")
CORRELATION_ID_HEADER = "X-Correlation-ID"
_SAFE_CORRELATION_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _extract_or_generate_correlation_id(request: Request) -> str:
    candidate = request.headers.get(CORRELATION_ID_HEADER)
    if candidate and _SAFE_CORRELATION_PATTERN.match(candidate.strip()):
        return candidate.strip()
    return str(uuid.uuid4())


def _resolve_route_template(request: Request) -> str:
    route = request.scope.get("route")
    if route is not None and hasattr(route, "path"):
        return str(route.path)
    return "unmatched"


class ObservabilityMiddleware(BaseHTTPMiddleware):
    """Attach correlation IDs, emit structured JSON logs, and record HTTP metrics."""

    async def dispatch(self, request: Request, call_next) -> Response:
        settings = get_settings()
        service_name = settings.app_name
        correlation_id = _extract_or_generate_correlation_id(request)
        set_correlation_id(correlation_id)
        request.state.correlation_id = correlation_id

        start = time.perf_counter()
        HTTP_REQUESTS_IN_FLIGHT.labels(service=service_name).inc()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
        except Exception:
            duration_seconds = time.perf_counter() - start
            route_template = _resolve_route_template(request)
            HTTP_REQUESTS_TOTAL.labels(
                method=request.method,
                route=route_template,
                status_class="5xx",
                service=service_name,
            ).inc()
            HTTP_REQUEST_DURATION_SECONDS.labels(
                method=request.method,
                route=route_template,
                service=service_name,
            ).observe(duration_seconds)
            update_log_context(
                http_method=request.method,
                route=route_template,
                status_code=500,
                duration_ms=round(duration_seconds * 1000, 2),
                error_code="UNHANDLED_EXCEPTION",
            )
            logger.exception("Unhandled exception during HTTP request.")
            raise
        finally:
            HTTP_REQUESTS_IN_FLIGHT.labels(service=service_name).dec()
            if status_code == 500:
                clear_log_context()

        duration_seconds = time.perf_counter() - start
        route_template = _resolve_route_template(request)
        HTTP_REQUESTS_TOTAL.labels(
            method=request.method,
            route=route_template,
            status_class=status_class_for_code(status_code),
            service=service_name,
        ).inc()
        HTTP_REQUEST_DURATION_SECONDS.labels(
            method=request.method,
            route=route_template,
            service=service_name,
        ).observe(duration_seconds)

        response.headers[CORRELATION_ID_HEADER] = correlation_id

        update_log_context(
            http_method=request.method,
            route=route_template,
            status_code=status_code,
            duration_ms=round(duration_seconds * 1000, 2),
        )
        log_level = (
            logging.DEBUG if route_template in ("/health/live", "/metrics") else logging.INFO
        )
        logger.log(log_level, "HTTP request completed.")
        clear_log_context()
        return response
