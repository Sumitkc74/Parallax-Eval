from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.api.router import api_v1_router
from app.api.v1 import health
from app.core.config import settings
from app.core.middleware import (
    BodySizeLimitMiddleware,
    DocsProtectionMiddleware,
    RequestTracingMiddleware,
    SecurityHeadersMiddleware,
)
from app.core.security import RateLimitMiddleware
from app.core.database import engine, Base, async_session_maker
from app.core.demo import (
    DemoPolicyMiddleware,
    DemoStaticMiddleware,
    demo_info,
    is_public_demo,
    validate_demo_static_dir,
)
from app.core.logging import setup_logging, logger
from app.seed.seed_db import (
    seed_benchmark_dataset,
    seed_public_demo_real_precomputed,
    seed_public_demo_sample,
)
from app.services.worker_supervisor import (
    RedisQueueBackend,
    get_queue_backend,
    supervisor,
)
from app.services.experiment_runner import execute_experiment


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan event handler to initialize database tables, seed baseline data, and recover zombie jobs."""
    setup_logging()
    logger.info(f"Starting {settings.PROJECT_NAME} v{settings.VERSION} [{settings.ENVIRONMENT}]")
    if is_public_demo():
        # Fail startup on a missing/invalid Flutter build rather
        # than silently serving the API root instead of the demo.
        validate_demo_static_dir()
        logger.warning(
            "PUBLIC_DEMO_MODE is on: unauthenticated mixed demo "
            "(mock + real labels + capped real mini-run), capped routes."
        )

    # create_all is a dev/SQLite convenience only. Postgres/production
    # schema is owned by Alembic migrations (alembic upgrade head).
    if settings.DATABASE_URL.startswith("sqlite") or settings.ENVIRONMENT.strip().lower() in ("development", "dev", "local", "test"):
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    # Seed baseline benchmark data if empty. In public demo mode also
    # seed the completed mock sample experiment (idempotent).
    async with async_session_maker() as session:
        await seed_benchmark_dataset(session)
        if is_public_demo():
            await seed_public_demo_sample(session)
            await seed_public_demo_real_precomputed(session)

    # Startup recovery + worker loop: pending experiments and
    # expired-lease running experiments resume after a restart.
    # QUEUE_BACKEND=db (default) polls rows; =redis transports ids via
    # Redis (DB lease still claims) and fails startup explicitly when
    # Redis/the optional package is unavailable -- no silent fallback.
    queue_backend = get_queue_backend()
    await queue_backend.ensure_available()
    await supervisor.recover_zombie_experiments(async_session_maker)
    if isinstance(queue_backend, RedisQueueBackend):
        await queue_backend.recover_pending(async_session_maker)
    queue_backend.start_loop(async_session_maker, execute_experiment)

    yield

    await queue_backend.stop_loop()

    logger.info(f"Shutting down {settings.PROJECT_NAME}")
    await engine.dispose()


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description=(
        "Full-stack Cross-Lingual English–Nepali LLM Safety Evaluation Platform. "
        "Provides REST APIs for experiment orchestration, multi-agent LangGraph "
        "Judge–Critic safety classification, human annotations, and research analytics."
    ),
    lifespan=lifespan,
)

# Configure Middleware
# Note: In FastAPI/Starlette, the last added middleware is the outermost wrapper.
# Last added = outermost. Security headers outermost, CORS just
# inside it so 413/429 short-circuits still carry CORS headers and
# preflight OPTIONS is answered before the rate limiter.
# DemoPolicy is innermost (rate/body/docs checks run first, and its
# rejections still carry CORS/security headers); DemoStatic sits
# outside rate limiting so Flutter assets are not API-rate-limited,
# but passes /api, /health, /ready and docs paths through untouched.
app.add_middleware(DemoPolicyMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(DocsProtectionMiddleware)
app.add_middleware(DemoStaticMiddleware)
app.add_middleware(RequestTracingMiddleware)
# Compress large JSON/CSV payloads (results, analytics, exports);
# small responses stay uncompressed. Inside SecurityHeaders so its
# headers are added after compression.
app.add_middleware(GZipMiddleware, minimum_size=1024)
_demo_at_startup = bool(getattr(settings, "PUBLIC_DEMO_MODE", False))
app.add_middleware(
    CORSMiddleware,
    # Exact origins only (validated in config); same-origin demo
    # serving needs no CORS entry. No credentials, ever.
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=(
        ["GET", "POST", "OPTIONS"] if _demo_at_startup
        else ["GET", "POST", "PUT", "DELETE", "OPTIONS"]
    ),
    allow_headers=(
        ["Content-Type", "X-Idempotency-Key", "X-Request-ID"]
        if _demo_at_startup
        else ["Content-Type", "X-API-Key", "X-Idempotency-Key", "X-Request-ID"]
    ),
    expose_headers=[
        "X-Request-ID", "Content-Disposition",
        "X-Parallax-Demo", "X-Provider-Mode",
    ],
)
app.add_middleware(SecurityHeadersMiddleware)

# Mount API routes
app.include_router(api_v1_router, prefix=settings.API_V1_STR)
app.include_router(health.router, include_in_schema=False)


@app.get("/", include_in_schema=False)
async def root():
    if is_public_demo():
        # Reached only when no DEMO_STATIC_DIR build is configured
        # (otherwise the Flutter index.html is served here).
        return {
            "message": (
                f"Welcome to the {settings.PROJECT_NAME} public demo "
                "(mixed mock + real labels; mini-runs are not a benchmark)."
            ),
            "version": settings.VERSION,
            **demo_info(),
        }
    return {
        "message": f"Welcome to {settings.PROJECT_NAME} API. Visit /docs for OpenAPI documentation.",
        "version": settings.VERSION,
    }

