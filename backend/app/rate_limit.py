"""
ATLAS Enterprise AI — Rate limiting
Lightweight sliding-window in-memory rate limiter for API protection.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import HTTPException, Request, status

from app.config import get_settings
from app.observability import get_logger

logger = get_logger(__name__)


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int, int]:
        """
        Record a request for `key` and return (allowed, remaining, retry_after_seconds).
        """
        now = time.monotonic()
        cutoff = now - window_seconds

        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= limit:
                oldest = bucket[0]
                retry_after = max(1, int(window_seconds - (now - oldest)) + 1)
                return False, 0, retry_after

            bucket.append(now)
            remaining = max(0, limit - len(bucket))
            return True, remaining, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


rate_limiter = SlidingWindowRateLimiter()


async def enforce_rate_limit(request: Request) -> None:
    """FastAPI dependency enforcing per-client sliding-window rate limits."""
    settings = get_settings()
    client_host = request.client.host if request.client else "unknown"
    auth_header = request.headers.get("authorization", "")
    # Scope key by client IP + path prefix; if bearer present, include short hash
    if auth_header:
        import hashlib

        token_hash = hashlib.sha256(auth_header.encode("utf-8")).hexdigest()[:12]
        key = f"auth:{token_hash}:{request.url.path}"
    else:
        key = f"ip:{client_host}:{request.url.path}"

    allowed, _, retry_after = rate_limiter.check(
        key=key,
        limit=settings.rate_limit_requests,
        window_seconds=settings.rate_limit_window_seconds,
    )
    if not allowed:
        logger.warning("rate_limit_exceeded", key=key, retry_after=retry_after)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please retry later.",
            headers={"Retry-After": str(retry_after)},
        )
