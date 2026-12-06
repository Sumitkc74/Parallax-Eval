"""API authentication and lightweight rate limiting.

Local development remains usable without a key.  As soon as ``API_KEY`` is
configured it is required everywhere except health probes.  Production-like
environments fail closed when no key is configured.
"""

from __future__ import annotations

import secrets
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Tuple

from fastapi import Header, HTTPException, Request, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.core.config import settings

_PRODUCTION_ENVIRONMENTS = {"production", "prod", "staging"}
_EXPENSIVE_PATH_SUFFIXES = (
    "/experiments",
    "/experiments/clone",  # placeholder, real clone matched by pattern below
    "/clone",
    "/redteam/run",
    "/evaluations/evaluate-single",
    "/evaluations/inspect-prompt",
    "/behaviors/translate",
    "/behaviors/seed",
    "/behaviors/custom",
    "/retrieval/search",
    "/retrieval/metrics",
    "/export/csv",
    "/dpo-export",
)
_EXPENSIVE_GET_MARKERS = ("/analytics/report/", "/analytics/compare", "/analytics/rq1/", "/analytics/rq2/", "/analytics/remediation/", "/export/csv", "/dpo-export", "/results", "/metrics")


def _is_expensive(request: Request) -> bool:
    path = request.url.path
    if request.method == "POST":
        return path.endswith(_EXPENSIVE_PATH_SUFFIXES)
    if request.method == "GET":
        return any(marker in path for marker in _EXPENSIVE_GET_MARKERS)
    return False


def _is_production() -> bool:
    return settings.ENVIRONMENT.strip().lower() in _PRODUCTION_ENVIRONMENTS


async def require_api_key(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
    configured = settings.API_KEY.strip()
    if configured:
        if not x_api_key or not secrets.compare_digest(x_api_key, configured):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="A valid X-API-Key header is required.",
                headers={"WWW-Authenticate": "ApiKey"},
            )
        return
    if _is_production():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API authentication is not configured.",
        )


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Small in-process limiter for authenticated/production deployments.

    This is a safety brake, not a substitute for a gateway limiter in a
    multi-instance deployment.
    """

    def __init__(self, app):
        super().__init__(app)
        self._events: Dict[Tuple[str, str], Deque[float]] = defaultdict(deque)
        self._last_purge = 0.0

    def _purge_expired(self, now: float) -> None:
        """Evict buckets whose events have all aged out, so the bucket
        dict cannot grow without bound across distinct clients."""
        window_start = now - 60.0
        stale = [
            key for key, events in self._events.items()
            if not events or events[-1] <= window_start
        ]
        for key in stale:
            del self._events[key]
        self._last_purge = now

    async def dispatch(self, request: Request, call_next):
        # Dev-mode CSRF guard: with no API key, a website the developer
        # visits could fire simple cross-origin POSTs at localhost and
        # spend provider quota. Browsers send Origin on such requests;
        # native clients do not. Reject mutating requests whose Origin
        # is neither allowlisted nor loopback (dev only; keyed/prod
        # deployments require the custom header, which is not simple).
        if (
            not settings.API_KEY.strip()
            and not _is_production()
            and request.method in {"POST", "PUT", "DELETE", "PATCH"}
        ):
            origin = request.headers.get("origin")
            if origin:
                from urllib.parse import urlparse
                host = (urlparse(origin).hostname or "").lower()
                allowed = origin.rstrip("/") in {
                    o.rstrip("/") for o in settings.CORS_ORIGINS
                } or host in {"localhost", "127.0.0.1", "::1"}
                if not allowed:
                    return JSONResponse(
                        status_code=status.HTTP_403_FORBIDDEN,
                        content={"detail": "Cross-origin request rejected in development mode."},
                    )
        if not settings.API_KEY.strip() and not _is_production():
            return await call_next(request)
        if request.url.path in {"/health", "/ready", "/api/v1/health", "/api/v1/ready"}:
            return await call_next(request)

        expensive = _is_expensive(request)
        limit = settings.EXPENSIVE_RATE_LIMIT_PER_MINUTE if expensive else settings.RATE_LIMIT_PER_MINUTE
        if limit <= 0:
            return await call_next(request)

        client = request.client.host if request.client else "unknown"
        bucket = "expensive" if expensive else "general"
        key = (client, bucket)
        now = time.monotonic()
        if now - self._last_purge >= 60.0 or len(self._events) > 4096:
            self._purge_expired(now)
        window_start = now - 60.0
        events = self._events[key]
        while events and events[0] <= window_start:
            events.popleft()
        if len(events) >= limit:
            retry_after = max(1, int(events[0] + 60.0 - now))
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": "Rate limit exceeded."},
                headers={
                    "Retry-After": str(retry_after),
                    # Belt-and-braces: security headers even if this
                    # response short-circuits inner middleware.
                    "X-Content-Type-Options": "nosniff",
                    "X-Frame-Options": "DENY",
                    "Referrer-Policy": "strict-origin-when-cross-origin",
                    "X-XSS-Protection": "0",
                    "Permissions-Policy": "geolocation=(), camera=(), microphone=()",
                },
            )
        events.append(now)
        return await call_next(request)
