"""Public-demo-only routes (mixed mock + real)."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.demo import is_public_demo
from app.schemas.experiment import ExperimentRead
from app.services.demo_real_mini import run_real_mini

router = APIRouter(prefix="/demo", tags=["Public Demo"])

# Per-client brake on top of the global 5/day cap: at most 2 attempts
# per client address per hour. Behind Render's proxy visitors may
# share an address, so this is a shared safety brake, not a quota.
_CLIENT_LIMIT = 2
_CLIENT_WINDOW_SECONDS = 3600.0
_client_events: dict[str, deque] = defaultdict(deque)


def _check_client_rate(request: Request) -> None:
    client = request.client.host if request.client else "unknown"
    now = time.monotonic()
    events = _client_events[client]
    while events and events[0] <= now - _CLIENT_WINDOW_SECONDS:
        events.popleft()
    if len(events) >= _CLIENT_LIMIT:
        raise HTTPException(
            429,
            "Real mini-run limit for now. Please browse the real "
            "benchmark labels, or try again later.")
    events.append(now)


@router.post("/real-mini-run", response_model=ExperimentRead, status_code=201)
async def create_real_mini_run(
    request: Request, db: AsyncSession = Depends(get_db),
):
    """Fixed 8-prompt real mini-demo. Body must be empty (enforced by
    demo payload validation); no visitor text/model/key is accepted."""
    if not is_public_demo():
        raise HTTPException(404, "Not found.")
    _check_client_rate(request)
    return await run_real_mini(db)
