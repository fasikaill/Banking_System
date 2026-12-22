"""HTTP correlation, device identity, structured logs, metrics, and lab fault hooks."""

import asyncio
import json
import logging
import random
import re
import time
import uuid
import weakref

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.config import get_settings
from app.logging.context import clear_log_context, set_correlation_id, update_log_context
from app.observability.faults import get_fault_state
from app.observability.metrics import (
    HTTP_REQUEST_DURATION_SECONDS,
    HTTP_REQUESTS_IN_FLIGHT,
    HTTP_REQUESTS_TOTAL,
    record_transaction_metrics,
    status_class_for_code,
)

logger = logging.getLogger("app.http")
CORRELATION_ID_HEADER = "X-Correlation-ID"
DEVICE_ID_HEADER = "X-Device-ID"
_SAFE_CORRELATION_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_SAFE_DEVICE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_TX_PATH_TO_TYPE = {
    "/api/v1/transactions/deposit": "DEPOSIT",
    "/api/v1/transactions/withdrawal": "WITHDRAWAL",
    "/api/v1/transactions/transfer": "TRANSFER",
}
_FAULT_EXEMPT_PREFIXES = ("/health/", "/metrics", "/admin/faults", "/docs", "/openapi.json")
_API_DB_SEMAPHORES: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    weakref.WeakKeyDictionary()
)


def _get_api_db_semaphore() -> asyncio.Semaphore:
    """Bound concurrent /api/v1/ DB calls below SQLAlchemy pool and AnyIO thread limits.

    Prevents FastAPI sync `yield` dependency teardown (`db.close()`) from starving
    behind blocked `QueuePool._do_get()` waiters under heavy burst traffic.
    """
    loop = asyncio.get_running_loop()
    sem = _API_DB_SEMAPHORES.get(loop)
    if sem is None:
        settings = get_settings()
        pool_total = settings.db_pool_size + settings.db_max_overflow
        limit = max(1, min(12, pool_total - 4))
        sem = asyncio.Semaphore(limit)
        _API_DB_SEMAPHORES[loop] = sem
    return sem


def _extract_or_generate_correlation_id(request: Request) -> str:
    candidate = request.headers.get(CORRELATION_ID_HEADER)
    if candidate and _SAFE_CORRELATION_PATTERN.match(candidate.strip()):
        return candidate.strip()
    return str(uuid.uuid4())


def _extract_device_id(request: Request) -> str | None:
    candidate = request.headers.get(DEVICE_ID_HEADER)
    if candidate and _SAFE_DEVICE_PATTERN.match(candidate.strip()):
        return candidate.strip()
    return None


def _resolve_route_template(request: Request) -> str:
    route = request.scope.get("route")
    if route is not None and hasattr(route, "path"):
        return str(route.path)
    return "unmatched"


class ObservabilityMiddleware(BaseHTTPMiddleware):
    """Attach correlation/device IDs, emit JSON logs, record HTTP metrics, and apply lab faults."""

    async def _maybe_inject_fault(
        self,
        request: Request,
        *,
        correlation_id: str,
        device_id: str | None,
        service_name: str,
        start: float,
    ) -> Response | None:
        settings = get_settings()
        if not settings.lab_fault_control_enabled:
            return None
        path = request.url.path
        if any(path.startswith(prefix) for prefix in _FAULT_EXEMPT_PREFIXES):
            return None

        fault = get_fault_state()
        if not fault.enabled:
            return None

        tx_type = _TX_PATH_TO_TYPE.get(path)
        branch_id: str | None = None
        channel: str = "API"
        body_device_id: str | None = device_id

        if tx_type and request.method == "POST":
            raw_body = await request.body()
            if raw_body:
                try:
                    parsed = json.loads(raw_body)
                    branch_id = parsed.get("branch_id")
                    channel = str(parsed.get("channel") or "API")
                    if not body_device_id and isinstance(parsed.get("device_id"), str):
                        cand = parsed["device_id"].strip()
                        if _SAFE_DEVICE_PATTERN.match(cand):
                            body_device_id = cand
                except (ValueError, TypeError):
                    pass

        if fault.branch_filter and branch_id != fault.branch_filter:
            return None

        if fault.latency_ms > 0:
            await asyncio.sleep(fault.latency_ms / 1000.0)

        inject_timeout = fault.timeout_rate > 0.0 and random.random() < fault.timeout_rate
        inject_error = (
            not inject_timeout and fault.error_rate > 0.0 and random.random() < fault.error_rate
        )
        if not inject_timeout and not inject_error:
            return None

        if inject_timeout:
            await asyncio.sleep(fault.timeout_seconds)
            code = 504
            error_code = "INJECTED_TIMEOUT"
            message = "Simulated lab API timeout (pre-commit; no ledger changes)."
        else:
            code = fault.error_status
            error_code = "INJECTED_API_ERROR"
            message = "Simulated lab API error (pre-commit; no ledger changes)."

        duration_seconds = time.perf_counter() - start
        if tx_type and branch_id:
            record_transaction_metrics(
                branch_id=branch_id,
                channel=channel,
                transaction_type=tx_type,
                outcome="FAILED",
                duration_seconds=duration_seconds,
                device_id=body_device_id,
            )
            update_log_context(
                branch_id=branch_id,
                device_id=body_device_id,
                channel=channel,
                transaction_type=tx_type,
                status="FAILED",
                error_code=error_code,
            )

        route_template = path if tx_type else _resolve_route_template(request)
        HTTP_REQUESTS_TOTAL.labels(
            method=request.method,
            route=route_template,
            status_class=status_class_for_code(code),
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
            status_code=code,
            duration_ms=round(duration_seconds * 1000, 2),
            error_code=error_code,
        )
        logger.error("Injected lab fault aborted request pre-commit.")
        return JSONResponse(
            status_code=code,
            content={
                "error_code": error_code,
                "message": message,
                "correlation_id": correlation_id,
            },
            headers={CORRELATION_ID_HEADER: correlation_id},
        )

    async def dispatch(self, request: Request, call_next) -> Response:
        settings = get_settings()
        service_name = settings.app_name
        correlation_id = _extract_or_generate_correlation_id(request)
        device_id = _extract_device_id(request)
        set_correlation_id(correlation_id)
        request.state.correlation_id = correlation_id
        request.state.device_id = device_id
        if device_id:
            update_log_context(device_id=device_id)

        start = time.perf_counter()
        HTTP_REQUESTS_IN_FLIGHT.labels(service=service_name).inc()
        status_code = 500
        try:
            fault_response = await self._maybe_inject_fault(
                request,
                correlation_id=correlation_id,
                device_id=device_id,
                service_name=service_name,
                start=start,
            )
            if fault_response is not None:
                status_code = fault_response.status_code
                return fault_response

            if request.url.path.startswith("/api/v1/"):
                async with _get_api_db_semaphore():
                    response = await call_next(request)
            else:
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
            if status_code >= 500:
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
