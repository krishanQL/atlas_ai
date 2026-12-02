"""
ATLAS Enterprise AI — FastAPI application entry point
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.guardrails import GuardrailError
from app.middleware import RequestContextMiddleware, SecurityHeadersMiddleware
from app.observability import configure_logging, current_trace_id, get_logger
from app.routes import approvals, chat, documents, feedback, metrics
from app.schemas.common import ErrorResponse, HealthResponse, ReadyResponse
from app.storage import ensure_bucket_exists

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ----- Startup -----
    settings = get_settings()
    configure_logging()
    logger.info(
        "atlas_startup",
        app=settings.app_name,
        version=settings.app_version,
        debug=settings.debug,
    )
    try:
        ensure_bucket_exists()
    except Exception as exc:
        logger.warning("bucket_check_failed_on_startup", reason=str(exc))
    yield
    # ----- Shutdown -----
    logger.info("atlas_shutdown")


def _register_exception_handlers(app: FastAPI) -> None:
    """Register consistent JSON error handlers across all routes."""

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed"
        payload = ErrorResponse(
            error=detail,
            code=f"http_{exc.status_code}",
            detail=exc.detail,
            trace_id=current_trace_id(),
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=payload.model_dump(),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        payload = ErrorResponse(
            error="Request validation failed.",
            code="validation_error",
            detail=exc.errors(),
            trace_id=current_trace_id(),
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=payload.model_dump(),
        )

    @app.exception_handler(GuardrailError)
    async def guardrail_exception_handler(
        request: Request, exc: GuardrailError
    ) -> JSONResponse:
        payload = ErrorResponse(
            error=str(exc),
            code=exc.code,
            detail=str(exc),
            trace_id=current_trace_id(),
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=payload.model_dump(),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        logger.exception("unhandled_exception", path=request.url.path, reason=str(exc))
        payload = ErrorResponse(
            error="An unexpected internal error occurred.",
            code="internal_server_error",
            detail=None,
            trace_id=current_trace_id(),
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=payload.model_dump(),
        )


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Enterprise Knowledge and Workflow Assistant",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
        responses={
            401: {"model": ErrorResponse, "description": "Unauthorized"},
            422: {"model": ErrorResponse, "description": "Validation Error"},
            429: {"model": ErrorResponse, "description": "Rate Limit Exceeded"},
            500: {"model": ErrorResponse, "description": "Internal Server Error"},
        },
    )

    _register_exception_handlers(app)

    # ------------------------------------------------------------------ #
    # Middleware (outermost runs first)
    # ------------------------------------------------------------------ #
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RequestContextMiddleware)

    # ------------------------------------------------------------------ #
    # Routers
    # ------------------------------------------------------------------ #
    app.include_router(chat.router)
    app.include_router(documents.router)
    app.include_router(approvals.router)
    app.include_router(feedback.router)
    app.include_router(metrics.router)

    # ------------------------------------------------------------------ #
    # Health endpoints
    # ------------------------------------------------------------------ #
    @app.get("/health", response_model=HealthResponse, tags=["health"])
    async def health():
        return HealthResponse(
            status="ok",
            app=settings.app_name,
            version=settings.app_version,
        )

    @app.get("/api/health/ready", response_model=ReadyResponse, tags=["health"])
    async def ready():
        """Readiness probe — verifies database connectivity."""
        try:
            from app.db import get_supabase_service_client

            client = get_supabase_service_client()
            # Lightweight check
            client.table("documents").select("id").limit(1).execute()
            return ReadyResponse(status="ready", database="connected")
        except Exception as exc:
            logger.warning("readiness_check_failed", reason=str(exc))
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database connectivity check failed.",
            )

    return app


app = create_app()
