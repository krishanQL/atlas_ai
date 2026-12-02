"""
ATLAS Enterprise AI — HTTP Middleware
Request tracing, structured access logging, and baseline security headers.
"""

from __future__ import annotations

import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.observability import _trace_id, get_logger

logger = get_logger(__name__)


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Assigns a request trace ID, logs timing, and attaches X-Request-ID."""

    async def dispatch(self, request: Request, call_next) -> Response:  # noqa: ANN001
        incoming_id = request.headers.get("X-Request-ID")
        trace_id = incoming_id.strip() if incoming_id and incoming_id.strip() else uuid.uuid4().hex
        token = _trace_id.set(trace_id)
        start = time.perf_counter()

        try:
            response = await call_next(request)
        except Exception:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            logger.exception(
                "http_request_unhandled_error",
                method=request.method,
                path=request.url.path,
                duration_ms=duration_ms,
            )
            _trace_id.reset(token)
            raise

        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        response.headers["X-Request-ID"] = trace_id
        logger.info(
            "http_request",
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=duration_ms,
        )
        _trace_id.reset(token)
        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Adds baseline security headers to all HTTP responses."""

    async def dispatch(self, request: Request, call_next) -> Response:  # noqa: ANN001
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response
