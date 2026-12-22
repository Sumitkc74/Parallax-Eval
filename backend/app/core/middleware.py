import time
import uuid
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.logging import logger, request_id_ctx_var


class RequestTracingMiddleware(BaseHTTPMiddleware):
    """
    Middleware that:
    1. Extracts incoming X-Request-ID header or generates a new UUID.
    2. Stores the request_id in an async ContextVar for automatic log correlation.
    3. Injects X-Request-ID into the outgoing response headers.
    4. Logs execution latency and status codes for API observability.
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        token = request_id_ctx_var.set(req_id)
        start_time = time.perf_counter()

        try:
            response = await call_next(request)
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            response.headers["X-Request-ID"] = req_id

            # Avoid log flooding for frequent readiness/liveness polling unless error occurred
            is_health_check = request.url.path in (
                "/health",
                "/ready",
                "/api/v1/health",
                "/api/v1/ready",
            )
            if not is_health_check or response.status_code >= 400:
                logger.info(
                    f"{request.method} {request.url.path} -> {response.status_code} ({duration_ms}ms)",
                    extra={
                        "request_id": req_id,
                        "method": request.method,
                        "path": request.url.path,
                        "status_code": response.status_code,
                        "duration_ms": duration_ms,
                    },
                )
            return response
        except Exception as exc:
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            logger.error(
                f"Unhandled error in {request.method} {request.url.path}: {exc}",
                exc_info=True,
                extra={
                    "request_id": req_id,
                    "method": request.method,
                    "path": request.url.path,
                    "duration_ms": duration_ms,
                },
            )
            raise
        finally:
            request_id_ctx_var.reset(token)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """
    Injects OWASP-recommended security headers into all outgoing HTTP responses:
    - X-Content-Type-Options: nosniff (Blocks MIME-type sniffing)
    - X-Frame-Options: DENY (Prevents Clickjacking)
    - Referrer-Policy: strict-origin-when-cross-origin
    - Cross-Origin-Opener-Policy: same-origin (origin isolation)
    - X-XSS-Protection: 0 (legacy auditor disabled; CSP is set in demo mode, see demo.DEMO_CSP)
    - Permissions-Policy: Restricts browser features
    - Strict-Transport-Security: Enforces HTTPS connections
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["X-XSS-Protection"] = "0"
        response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
        if request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response



MAX_BODY_BYTES = 1024 * 1024  # 1 MiB; largest legitimate JSON payloads are far smaller


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    """Reject oversized request bodies (413) before route handling."""

    def __init__(self, app, max_bytes: int = MAX_BODY_BYTES):
        super().__init__(app)
        self.max_bytes = int(max_bytes)

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.method in {"POST", "PUT", "PATCH"}:
            raw_length = request.headers.get("content-length")
            if raw_length is not None:
                try:
                    length = int(raw_length)
                except ValueError:
                    return Response(
                        content='{"detail":"Invalid Content-Length header."}',
                        status_code=400, media_type="application/json",
                    )
                if length > self.max_bytes:
                    return Response(
                        content='{"detail":"Request body too large."}',
                        status_code=413, media_type="application/json",
                    )
            else:
                # Chunked / no length: buffer with a hard cap. Starlette
                # caches the body, so downstream handlers still see it.
                body = await request.body()
                if len(body) > self.max_bytes:
                    return Response(
                        content='{"detail":"Request body too large."}',
                        status_code=413, media_type="application/json",
                    )
        return await call_next(request)


class DocsProtectionMiddleware(BaseHTTPMiddleware):
    """In production/staging, /docs, /redoc and /openapi.json require the
    configured API key (and are 404 when no key is configured), instead
    of being publicly readable. Checked per-request so an environment
    change is honoured without rebuilding the app."""

    _DOC_PATHS = {"/docs", "/redoc", "/openapi.json"}

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.url.path in self._DOC_PATHS or request.url.path.startswith("/docs/"):
            from app.core.config import settings
            import secrets as _secrets

            if settings.is_production_like or getattr(
                settings, "PUBLIC_DEMO_MODE", False
            ):
                # Public demo has no API key by design, so docs are
                # simply not served there (404 below).
                configured = settings.API_KEY.strip()
                supplied = request.headers.get("x-api-key", "")
                if not configured or not _secrets.compare_digest(supplied, configured):
                    return Response(
                        content='{"detail":"Not Found"}',
                        status_code=404, media_type="application/json",
                    )
        return await call_next(request)
