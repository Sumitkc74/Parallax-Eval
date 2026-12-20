from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.demo import demo_info, is_public_demo, real_mini_run_status
from app.core.logging import logger

router = APIRouter(tags=["Health"])


@router.get("/health")
async def health_check():
    """Liveness probe: verifies the API process is alive and responsive."""
    payload = {
        "status": "ok",
        "project": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "environment": settings.ENVIRONMENT,
        "mock_llm": settings.effective_use_mock_llm(),
        "public_demo": is_public_demo(),
    }
    if is_public_demo():
        payload.update(demo_info())
        try:
            from app.core.database import async_session_maker
            from app.services.demo_real_mini import remaining_runs_today

            async with async_session_maker() as session:
                remaining = await remaining_runs_today(session)
            payload["real_mini_run"] = real_mini_run_status(remaining)
            payload["demo_info"] = {
                **demo_info(),
                "real_mini_run": payload["real_mini_run"],
            }
        except Exception:
            payload["demo_info"] = demo_info()
    return payload


@router.get("/ready")
async def readiness_check(db: AsyncSession = Depends(get_db)):
    """Readiness probe: verifies essential dependencies (PostgreSQL / SQLite) are connected."""
    try:
        await db.execute(text("SELECT 1"))
        payload = {
            "status": "ready",
            "database": "connected",
            "project": settings.PROJECT_NAME,
            "version": settings.VERSION,
            "environment": settings.ENVIRONMENT,
            "mock_llm": settings.effective_use_mock_llm(),
            "public_demo": is_public_demo(),
        }
        if is_public_demo():
            payload.update(demo_info())
        return payload
    except Exception as exc:
        # Generic client-facing error: exception text can embed the
        # database URL/credentials. Log only the exception type.
        logger.error(
            f"Readiness check failed - database unreachable ({type(exc).__name__})"
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "unready",
                "database": "disconnected",
                "error": "database unavailable",
            },
        )

