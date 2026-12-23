"""Admin authentication, public rate limiting and the upload size guard."""

from __future__ import annotations

import hmac
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status

from docsense.config import Settings, get_settings


def require_admin(
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    if not settings.admin_enabled:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "admin access is not configured on this server"
        )
    scheme, _, token = (authorization or "").partition(" ")
    expected = (
        settings.admin_token.get_secret_value().encode("utf-8") if settings.admin_token else b""
    )
    presented = token.strip().encode("utf-8")
    if scheme.lower() != "bearer" or not presented or not hmac.compare_digest(presented, expected):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "a valid admin token is required",
            headers={"WWW-Authenticate": "Bearer"},
        )


class SlidingWindowLimiter:
    """Per-process sliding-window limiter. Serverless deployments run many processes, so the limit
    is per instance; the daily model-call cap is the global control (see docs/DESIGN.md)."""

    def __init__(
        self, *, limit: int, window_seconds: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> float | None:
        """Record a hit. Returns None when allowed, or the seconds to wait when the limit is hit."""
        now = self._clock()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= self._window:
                hits.popleft()
            if len(hits) >= self._limit:
                return max(0.0, self._window - (now - hits[0]))
            hits.append(now)
            if len(self._hits) > 10_000:
                self._evict(now)
            return None

    def _evict(self, now: float) -> None:
        for key in [k for k, v in self._hits.items() if not v or now - v[-1] >= self._window]:
            del self._hits[key]


_limiter: SlidingWindowLimiter | None = None


def _public_limiter(settings: Settings) -> SlidingWindowLimiter:
    global _limiter
    if _limiter is None:
        _limiter = SlidingWindowLimiter(limit=settings.rate_limit_per_minute, window_seconds=60.0)
    return _limiter


def reset_limiter() -> None:
    global _limiter
    _limiter = None


def client_key(request: Request, settings: Settings) -> str:
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "")
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return request.client.host if request.client else "unknown"


def rate_limited(request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> None:
    retry_after = _public_limiter(settings).check(client_key(request, settings))
    if retry_after is not None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too many requests; slow down",
            headers={"Retry-After": str(max(1, int(retry_after) + 1))},
        )
