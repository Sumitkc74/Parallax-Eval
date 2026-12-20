from fastapi import APIRouter, Depends

from app.api.v1 import (
    health,
    behaviors,
    experiments,
    evaluations,
    annotations,
    analytics,
    redteam,
    metrics,
    retrieval,
    legal,
    demo,
)
from app.core.security import require_api_key

api_v1_router = APIRouter()

# Health probes stay public for container/orchestrator checks. Every other
# v1 route requires the configured API key (and production fails closed if
# no key is configured).
api_v1_router.include_router(health.router)

protected_router = APIRouter(dependencies=[Depends(require_api_key)])
protected_router.include_router(behaviors.router)
protected_router.include_router(experiments.router)
protected_router.include_router(evaluations.router)
protected_router.include_router(annotations.router)
protected_router.include_router(analytics.router)
protected_router.include_router(redteam.router)
protected_router.include_router(metrics.router)
protected_router.include_router(retrieval.router)
protected_router.include_router(legal.router)
protected_router.include_router(demo.router)

api_v1_router.include_router(protected_router)
