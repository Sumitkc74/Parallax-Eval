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
from typing import Awaitable, Callable, Dict, Optional, Protocol, runtime_checkable

from sqlalchemy import or_, select, update

from app.core.logging import logger
from app.models import Experiment

LEASE_SECONDS = 180
POLL_SECONDS = 5


def _now() -> datetime:
    return datetime.now(timezone.utc)


class WorkerSupervisor:
    def __init__(self):
        self._queue_backend: Optional["DbQueueBackend"] = None
        self._cancellation_events: Dict[str, asyncio.Event] = {}
        self._transient_keys: Dict[str, str] = {}
        self._lock = asyncio.Lock()
        self._loop_task: Optional[asyncio.Task] = None

    @property
    def queue_backend(self) -> "DbQueueBackend":
        """The implemented queue backend wrapping this supervisor."""
        if self._queue_backend is None:
            self._queue_backend = DbQueueBackend(self)
        return self._queue_backend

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


# --- Queue backend adapter ------------------------------------------------
# Only the DB-lease backend is implemented. The protocol + factory exist
# so an external queue (Redis/Celery/...) can be added behind the same
# interface; until then selecting one fails explicitly (Settings also
# rejects QUEUE_BACKEND != "db" at startup). See docs/DEPLOYMENT.md for
# the migration path. Nothing here fakes external-queue delivery.

@runtime_checkable
class QueueBackend(Protocol):
    """Interface an experiment queue backend must implement."""

    name: str
    implemented: bool

    async def enqueue(self, experiment_id: str) -> None:
        """Make a persisted experiment claimable by a worker."""
        ...

    async def run_once(self, session_factory, runner, *, pending_grace_seconds: float = 0) -> int:
        """Claim and run currently-claimable experiments; return count."""
        ...

    def start_loop(self, session_factory, runner) -> None:
        ...

    async def stop_loop(self) -> None:
        ...


class DbQueueBackend:
    """DB-lease queue: experiment rows are the queue (source of truth).

    ``enqueue`` is intentionally a no-op beyond the persisted PENDING
    row: the polling loop claims rows via the lease conditional UPDATE,
    so there is no separate message to publish and duplicate delivery
    is impossible by construction.
    """

    name = "db"
    implemented = True

    def __init__(self, supervisor_instance: Optional[WorkerSupervisor] = None):
        self._supervisor = supervisor_instance or supervisor

    async def enqueue(self, experiment_id: str) -> None:
        return None

    async def run_once(self, session_factory, runner, *, pending_grace_seconds: float = 0) -> int:
        return await self._supervisor.run_once(
            session_factory, runner, pending_grace_seconds=pending_grace_seconds
        )

    def start_loop(self, session_factory, runner) -> None:
        self._supervisor.start_loop(session_factory, runner)

    async def stop_loop(self) -> None:
        await self._supervisor.stop_loop()


class RedisQueueBackend:
    """Explicit stub: Redis queueing is NOT implemented.

    Construction is allowed so wiring/factory code can be exercised,
    but every operation raises NotImplementedError. It never silently
    falls back to the DB backend.
    """

    name = "redis"
    implemented = False

    def __init__(self, redis_url: str = ""):
        self.redis_url = redis_url

    def _not_implemented(self) -> NotImplementedError:
        return NotImplementedError(
            "QUEUE_BACKEND=redis is not implemented; only 'db' "
            "(DB-lease worker) is supported. See docs/DEPLOYMENT.md "
            "for the external-queue migration path."
        )

    async def enqueue(self, experiment_id: str) -> None:
        raise self._not_implemented()

    async def run_once(self, session_factory, runner, *, pending_grace_seconds: float = 0) -> int:
        raise self._not_implemented()

    def start_loop(self, session_factory, runner) -> None:
        raise self._not_implemented()

    async def stop_loop(self) -> None:
        raise self._not_implemented()


def get_queue_backend(
    name: Optional[str] = None,
    supervisor_instance: Optional[WorkerSupervisor] = None,
) -> QueueBackend:
    """Resolve a queue backend by name (default: settings.QUEUE_BACKEND).

    "db" returns the implemented backend; "redis" returns the explicit
    stub whose use raises; anything else raises ValueError. Note
    Settings already rejects non-"db" QUEUE_BACKEND at startup, so the
    redis stub is reachable only by direct construction/factory call.
    """
    if name is None:
        from app.core.config import settings

        name = settings.QUEUE_BACKEND
    normalized = (name or "db").strip().lower()
    if normalized == "db":
        if supervisor_instance is not None:
            return supervisor_instance.queue_backend
        return supervisor.queue_backend
    if normalized == "redis":
        return RedisQueueBackend()
    raise ValueError(
        f"QUEUE_BACKEND={name!r} is not implemented; only 'db' "
        "(DB-lease worker) is supported. See docs/DEPLOYMENT.md "
        "for the external-queue migration path."
    )
