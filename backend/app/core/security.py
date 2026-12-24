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

from app.core.config import (
    DEMO_EXPENSIVE_RATE_LIMIT_PER_MINUTE,
    DEMO_RATE_LIMIT_PER_MINUTE,
    settings,
)

_PRODUCTION_ENVIRONMENTS = {"production", "prod", "staging"}
_EXPENSIVE_PATH_SUFFIXES = (
    "/experiments",
    "/experiments/estimate",
    "/experiments/clone",  # placeholder, real clone matched by pattern below
    "/clone",
    "/redteam/run",
    "/evaluations/evaluate-single",
    "/evaluations/inspect-prompt",
    "/behaviors/translate",
    "/behaviors/seed",
    "/behaviors/custom",
    "/annotations",
    "/retrieval/search",
    "/demo/real-mini-run",
    "/retrieval/metrics",
    "/export/csv",
    "/export/redacted.csv",
    "/export/redacted.json",
    "/export/redacted.pdf",
    "/dpo-export",
)
_EXPENSIVE_GET_MARKERS = ("/analytics/report/", "/analytics/compare", "/analytics/rq1/", "/analytics/rq2/", "/analytics/remediation/", "/export/csv", "/export/redacted", "/dpo-export", "/results", "/metrics")


def _is_expensive(request: Request) -> bool:
    path = request.url.path
    if request.method == "POST":
        return path.endswith(_EXPENSIVE_PATH_SUFFIXES)
    if request.method == "GET":
        return any(marker in path for marker in _EXPENSIVE_GET_MARKERS)
    return False


def _is_production() -> bool:
    return settings.ENVIRONMENT.strip().lower() in _PRODUCTION_ENVIRONMENTS


async def require_api_key(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> None:
    if getattr(settings, "PUBLIC_DEMO_MODE", False):
        # Public demo is unauthenticated by design (startup refuses an
        # API_KEY alongside it). The demo route allowlist is enforced
        # again here so protected routers stay default-deny even if
        # the middleware stack is ever rearranged.
        from app.core.demo import is_demo_route_allowed

        if not is_demo_route_allowed(request.method, request.url.path):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This operation is disabled in public demo mode.",
            )
        return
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
        demo = bool(getattr(settings, "PUBLIC_DEMO_MODE", False))
        # CSRF-style guard for keyless deployments (dev and public
        # demo): a website the visitor opens could otherwise fire
        # simple cross-origin POSTs at the demo. Browsers send Origin
        # on such requests; native clients do not. Mutations are
        # allowed same-origin (the DEMO_STATIC_DIR Flutter build),
        # from an exact CORS-allowlisted origin, or loopback.
        if (
            (demo or (not settings.API_KEY.strip() and not _is_production()))
            and request.method in {"POST", "PUT", "DELETE", "PATCH"}
        ):
            origin = request.headers.get("origin")
            if origin:
                from urllib.parse import urlparse
                parsed = urlparse(origin)
                host = (parsed.hostname or "").lower()
                same_origin = (
                    parsed.netloc.lower()
                    == (request.headers.get("host") or "").lower()
                )
                allowed = same_origin or origin.rstrip("/") in {
                    o.rstrip("/") for o in settings.CORS_ORIGINS
                } or host in {"localhost", "127.0.0.1", "::1"}
                if not allowed:
                    return JSONResponse(
                        status_code=status.HTTP_403_FORBIDDEN,
                        content={"detail": "Cross-origin request rejected."},
                    )
        if not demo and not settings.API_KEY.strip() and not _is_production():
            return await call_next(request)
        if request.url.path in {"/health", "/ready", "/api/v1/health", "/api/v1/ready"}:
            return await call_next(request)

        expensive = _is_expensive(request)
        limit = settings.EXPENSIVE_RATE_LIMIT_PER_MINUTE if expensive else settings.RATE_LIMIT_PER_MINUTE
        if demo:
            # Rate limits are always active in public demo mode, even
            # if the operator disabled/raised them: clamp to the demo
            # ceilings (config validation also normalizes these).
            ceiling = (
                DEMO_EXPENSIVE_RATE_LIMIT_PER_MINUTE if expensive
                else DEMO_RATE_LIMIT_PER_MINUTE
            )
            limit = ceiling if limit <= 0 else min(limit, ceiling)
        if limit <= 0:
            return await call_next(request)

        # Key on the connection address only. Forwarded headers
        # (X-Forwarded-For etc.) are deliberately not trusted: any
        # direct client could spoof them to evade the limit. Behind a
        # hosting proxy (e.g. Render) this address may be the proxy's,
        # so visitors can share one bucket -- a shared safety brake,
        # not a per-visitor quota (see DEPLOYMENT.md section 12).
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
