"""
Worker lifecycle supervisor.

Restart-safe execution model:
- Experiments are rows in the DB (PENDING). A worker claims one by setting
  status=RUNNING plus a lease (owner + expiry) in a single conditional UPDATE,
  so two workers/processes cannot claim the same experiment.
- If a process dies, its lease expires; the next worker reclaims the RUNNING
  row and resumes (already-recorded responses are skipped, and a unique
  constraint prevents duplicates).
- Cancellation is DB state: the runner checks it and never overwrites
  CANCELLED with COMPLETED/FAILED.
- Transient custom API keys live only in this process's memory. A job that
  needs one and is recovered after a restart fails explicitly instead of
  silently running without the key.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable, Dict, Optional

from sqlalchemy import or_, select, update

from app.core.logging import logger
from app.models import Experiment

LEASE_SECONDS = 180
POLL_SECONDS = 5


def _now() -> datetime:
    return datetime.now(timezone.utc)


class WorkerSupervisor:
    def __init__(self):
        self._cancellation_events: Dict[str, asyncio.Event] = {}
        self._transient_keys: Dict[str, str] = {}
        self._lock = asyncio.Lock()
        self._loop_task: Optional[asyncio.Task] = None

    # --- cooperative cancellation (in-process fast path; DB is truth) ---
    async def register_experiment(self, experiment_id: str) -> asyncio.Event:
        async with self._lock:
            event = self._cancellation_events.get(experiment_id)
            if event is None:
                event = asyncio.Event()
                self._cancellation_events[experiment_id] = event
            return event

    async def unregister_experiment(self, experiment_id: str) -> None:
        async with self._lock:
            self._cancellation_events.pop(experiment_id, None)

    async def request_cancellation(self, experiment_id: str) -> bool:
        async with self._lock:
            event = self._cancellation_events.get(experiment_id)
            if event:
                event.set()
                return True
            return False

    def is_cancelled(self, experiment_id: str) -> bool:
        event = self._cancellation_events.get(experiment_id)
        return event.is_set() if event is not None else False

    # --- transient custom keys (never persisted) ---
    def register_transient_key(self, experiment_id: str, key: Optional[str]) -> None:
        if key:
            self._transient_keys[experiment_id] = key

    def pop_transient_key(self, experiment_id: str) -> Optional[str]:
        return self._transient_keys.pop(experiment_id, None)

    # --- recovery ---
    async def recover_zombie_experiments(self, session_factory) -> int:
        """Requeue RUNNING experiments whose lease expired (or legacy no lease)."""
        now = _now()
        async with session_factory() as session:
            result = await session.execute(
                update(Experiment)
                .where(
                    Experiment.status == "RUNNING",
                    or_(Experiment.lease_expires_at.is_(None), Experiment.lease_expires_at < now),
                )
                .values(status="PENDING", lease_owner=None, lease_expires_at=None, updated_at=now),
                execution_options={"synchronize_session": False},
            )
            await session.commit()
            count = result.rowcount or 0
        if count:
            logger.warning(f"WorkerSupervisor: requeued {count} expired-lease experiment(s).")
        return count

    # --- DB-backed worker loop ---
    async def run_once(self, session_factory, runner: Callable[..., Awaitable[None]], *, pending_grace_seconds: float = 0) -> int:
        """Claim and run every currently-claimable experiment once. Returns count started."""
        now = _now()
        cutoff = now - timedelta(seconds=pending_grace_seconds)
        async with session_factory() as session:
            stmt = select(Experiment.id).where(
                or_(
                    (Experiment.status == "PENDING") & (Experiment.created_at <= cutoff),
                    (Experiment.status == "RUNNING")
                    & or_(Experiment.lease_expires_at.is_(None), Experiment.lease_expires_at < now),
                )
            )
            ids = list((await session.execute(stmt)).scalars().all())
        started = 0
        for exp_id in ids:
            key = self.pop_transient_key(exp_id)
            await runner(exp_id, session_factory=session_factory, custom_api_key=key, recovered=True)
            started += 1
        return started

    async def _loop(self, session_factory, runner) -> None:
        while True:
            try:
                # Grace period lets the creating request's BackgroundTask claim
                # first; the lease makes double-claim impossible either way.
                await self.run_once(session_factory, runner, pending_grace_seconds=30)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # keep the loop alive
                logger.error(f"Worker loop error: {exc}", exc_info=True)
            await asyncio.sleep(POLL_SECONDS)

    def start_loop(self, session_factory, runner) -> None:
        if self._loop_task is None or self._loop_task.done():
            self._loop_task = asyncio.create_task(self._loop(session_factory, runner))

    async def stop_loop(self) -> None:
        if self._loop_task and not self._loop_task.done():
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
        self._loop_task = None


supervisor = WorkerSupervisor()
