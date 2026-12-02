"""
ATLAS Enterprise AI — Observability
Provider-independent logging, span tracing, in-process telemetry aggregation,
and optional GlassFlow RIUS integration.
The application continues functioning seamlessly when RIUS is disabled or absent.
"""

from __future__ import annotations

import logging
import sys
import time
import uuid
from collections import defaultdict
from contextvars import ContextVar
from threading import Lock
from typing import Any, Protocol, runtime_checkable

import structlog

from app.config import get_settings

# ------------------------------------------------------------------ #
# Request-scoped trace & span context
# ------------------------------------------------------------------ #
_trace_id: ContextVar[str] = ContextVar("trace_id", default="")
_span_id: ContextVar[str] = ContextVar("span_id", default="")


def new_trace() -> str:
    tid = uuid.uuid4().hex
    _trace_id.set(tid)
    return tid


def current_trace_id() -> str:
    return _trace_id.get() or "no-trace"


def current_span_id() -> str:
    return _span_id.get() or "no-span"


# ------------------------------------------------------------------ #
# structlog configuration
# ------------------------------------------------------------------ #
def _add_trace_context(
    logger: Any, method: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    event_dict["trace_id"] = current_trace_id()
    sid = current_span_id()
    if sid != "no-span":
        event_dict["span_id"] = sid
    return event_dict


def configure_logging() -> None:
    settings = get_settings()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            _add_trace_context,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.add_log_level,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.dev.ConsoleRenderer()
            if settings.debug
            else structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(sys.stdout),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str = "atlas") -> structlog.BoundLogger:
    return structlog.get_logger(name)


# ------------------------------------------------------------------ #
# Provider-independent Tracer & Span protocols
# ------------------------------------------------------------------ #
@runtime_checkable
class SpanProtocol(Protocol):
    def __enter__(self) -> "SpanProtocol": ...

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None: ...

    def set_attribute(self, key: str, value: Any) -> None: ...


@runtime_checkable
class TracerProtocol(Protocol):
    def trace(self, name: str, **kwargs: Any) -> SpanProtocol: ...

    def record_event(self, name: str, **kwargs: Any) -> None: ...


class _StructlogSpan:
    """Span that records execution duration and outcome via structlog."""

    def __init__(self, name: str, attributes: dict[str, Any], downstream: Any = None) -> None:
        self.name = name
        self.attributes = dict(attributes)
        self._downstream = downstream
        self._start = 0.0
        self._span_token: Any = None

    def __enter__(self) -> "_StructlogSpan":
        self._start = time.perf_counter()
        self._span_token = _span_id.set(uuid.uuid4().hex[:16])
        if self._downstream is not None:
            try:
                self._downstream.__enter__()
            except Exception:
                pass
        return self

    def set_attribute(self, key: str, value: Any) -> None:
        self.attributes[key] = value
        if self._downstream is not None:
            try:
                self._downstream.set_attribute(key, value)
            except Exception:
                pass

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        duration_ms = round((time.perf_counter() - self._start) * 1000, 2)
        if self._downstream is not None:
            try:
                self._downstream.__exit__(exc_type, exc_val, exc_tb)
            except Exception:
                pass
        get_logger("atlas.trace").info(
            "trace_span",
            span_name=self.name,
            duration_ms=duration_ms,
            status="error" if exc_type else "ok",
            **self.attributes,
        )
        if self._span_token is not None:
            _span_id.reset(self._span_token)


class StructlogTracer:
    """Provider-independent default tracer backed by structlog."""

    def trace(self, name: str, **kwargs: Any) -> _StructlogSpan:
        return _StructlogSpan(name=name, attributes=kwargs)

    def record_event(self, name: str, **kwargs: Any) -> None:
        get_logger("atlas.trace").info("trace_event", event_name=name, **kwargs)


class CompositeTracer:
    """Forwards tracing to structlog plus an optional external SDK (e.g. RIUS)."""

    def __init__(self, external_tracer: Any) -> None:
        self._external = external_tracer

    def trace(self, name: str, **kwargs: Any) -> _StructlogSpan:
        downstream = None
        try:
            downstream = self._external.trace(name, **kwargs)
        except Exception:
            downstream = None
        return _StructlogSpan(name=name, attributes=kwargs, downstream=downstream)

    def record_event(self, name: str, **kwargs: Any) -> None:
        StructlogTracer().record_event(name, **kwargs)
        try:
            self._external.record_event(name, **kwargs)
        except Exception:
            pass


# ------------------------------------------------------------------ #
# In-process Telemetry Collector (latency & error rates)
# ------------------------------------------------------------------ #
class TelemetryCollector:
    """Thread-safe metrics aggregator for real request latency and error rates."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._stats: dict[str, dict[str, float]] = defaultdict(
            lambda: {"requests": 0.0, "errors": 0.0, "total_latency_ms": 0.0}
        )

    def record_request(self, user_id: str, latency_ms: float, success: bool) -> None:
        with self._lock:
            entry = self._stats[user_id]
            entry["requests"] += 1.0
            entry["total_latency_ms"] += max(0.0, float(latency_ms))
            if not success:
                entry["errors"] += 1.0

    def snapshot(self, user_id: str) -> dict[str, float | int | None]:
        with self._lock:
            entry = self._stats.get(user_id)
            if not entry or entry["requests"] == 0:
                return {
                    "total_requests": 0,
                    "error_count": 0,
                    "average_latency_ms": None,
                    "error_rate": None,
                }
            req = entry["requests"]
            errs = entry["errors"]
            return {
                "total_requests": int(req),
                "error_count": int(errs),
                "average_latency_ms": round(entry["total_latency_ms"] / req, 2),
                "error_rate": round(errs / req, 4),
            }

    def reset(self) -> None:
        with self._lock:
            self._stats.clear()


telemetry_collector = TelemetryCollector()


# ------------------------------------------------------------------ #
# Tracer Factory & RIUS Optional Adapter
# ------------------------------------------------------------------ #
def get_tracer() -> TracerProtocol:
    """
    Return a provider-independent tracer.
    When RIUS_DISABLED=false and the GlassFlow RIUS SDK is installed, wraps it
    via CompositeTracer; otherwise falls back cleanly to StructlogTracer.
    """
    settings = get_settings()
    if settings.rius_disabled:
        return StructlogTracer()
    try:
        import importlib

        rius = importlib.import_module("glassflow_rius")
        external = rius.Tracer(
            api_key=settings.rius_api_key,
            service_name=settings.rius_service_name,
        )
        get_logger().info("rius_tracer_initialized", service=settings.rius_service_name)
        return CompositeTracer(external)
    except (ImportError, Exception) as exc:
        get_logger().warning(
            "rius_tracer_unavailable",
            reason=str(exc),
            fallback="structlog_tracer",
        )
        return StructlogTracer()


_tracer: TracerProtocol | None = None


def tracer() -> TracerProtocol:
    global _tracer
    if _tracer is None:
        _tracer = get_tracer()
    return _tracer


def reset_tracer() -> None:
    """Clear cached tracer singleton (used in tests or config reload)."""
    global _tracer
    _tracer = None
