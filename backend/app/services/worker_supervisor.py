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
- The optional Redis backend only transports experiment ids; claiming
  still happens through the same DB lease in the runner, so duplicate
  Redis deliveries are harmless and keys never enter Redis.
"""
import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Protocol, runtime_checkable

from sqlalchemy import or_, select, update

from app.core.logging import logger
from app.models import Experiment

LEASE_SECONDS = 180
POLL_SECONDS = 5
# Idle backoff: consecutive empty polls double the sleep up to this
# cap (the creating request's BackgroundTask claims new work first;
# this loop is the restart backstop, with a 30s pending grace).
POLL_MAX_SECONDS = 30
# Bounded claim batch per pass: ids are run sequentially, so fetching
# an unbounded backlog only holds stale ids in memory.
CLAIM_BATCH_LIMIT = 20
# Creator-replica transient keys expire eventually even if the job is
# never claimed/cancelled on this process.
TRANSIENT_KEY_TTL_SECONDS = 3600.0
# Redis poison-job requeue cap (per process); after this the DB row is
# left PENDING for startup/periodic recovery instead of hot-looping.
REDIS_REQUEUE_MAX_FAILURES = 3


def _now() -> datetime:
    return datetime.now(timezone.utc)


class WorkerSupervisor:
    def __init__(self):
        self._queue_backend: Optional["DbQueueBackend"] = None
        self._cancellation_events: Dict[str, asyncio.Event] = {}
        self._transient_keys: Dict[str, tuple] = {}  # id -> (key, expires_at_monotonic)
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
    def register_transient_key(
        self, experiment_id: str, key: Optional[str],
        ttl_seconds: float = TRANSIENT_KEY_TTL_SECONDS,
    ) -> None:
        self.purge_expired_transient_keys()
        if key:
            self._transient_keys[experiment_id] = (
                key, time.monotonic() + max(0.0, float(ttl_seconds)),
            )

    def purge_expired_transient_keys(self) -> int:
        now = time.monotonic()
        expired = [
            exp_id for exp_id, (_key, expires) in self._transient_keys.items()
            if expires <= now
        ]
        for exp_id in expired:
            del self._transient_keys[exp_id]
        return len(expired)

    def peek_transient_key(self, experiment_id: str) -> Optional[str]:
        """Key without consuming it: the creator replica keeps it until
        the job reaches a terminal state (or TTL), so a claim by a
        replica without the key can requeue and this replica can still
        run it later."""
        self.purge_expired_transient_keys()
        entry = self._transient_keys.get(experiment_id)
        return entry[0] if entry else None

    def pop_transient_key(self, experiment_id: str) -> Optional[str]:
        self.purge_expired_transient_keys()
        entry = self._transient_keys.pop(experiment_id, None)
        return entry[0] if entry else None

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

    async def claimable_experiment_ids(
        self, session_factory, *, pending_grace_seconds: float = 0,
        limit: int = CLAIM_BATCH_LIMIT,
    ) -> List[str]:
        """Ids a worker may claim now: PENDING, or RUNNING with dead lease."""
        now = _now()
        cutoff = now - timedelta(seconds=pending_grace_seconds)
        async with session_factory() as session:
            stmt = select(Experiment.id).where(
                or_(
                    # Grace from last update: a requeued job (e.g.
                    # missing transient key on this replica) backs off
                    # instead of hot-looping, while a direct retry by
                    # the creator replica can still claim immediately.
                    (Experiment.status == "PENDING") & (Experiment.updated_at <= cutoff),
                    (Experiment.status == "RUNNING")
                    & or_(Experiment.lease_expires_at.is_(None), Experiment.lease_expires_at < now),
                )
            ).order_by(
                Experiment.created_at.asc(), Experiment.id.asc()
            ).limit(max(1, int(limit)))
            return list((await session.execute(stmt)).scalars().all())

    # --- DB-backed worker loop ---
    async def run_once(self, session_factory, runner: Callable[..., Awaitable[None]], *, pending_grace_seconds: float = 0) -> int:
        """Claim and run every currently-claimable experiment once. Returns count started."""
        ids = await self.claimable_experiment_ids(
            session_factory, pending_grace_seconds=pending_grace_seconds
        )
        self.purge_expired_transient_keys()
        started = 0
        for exp_id in ids:
            # Poison-job isolation: one raising job must not starve
            # later claimable jobs in the same pass.
            try:
                key = self.peek_transient_key(exp_id)
                await runner(exp_id, session_factory=session_factory, custom_api_key=key, recovered=True)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.error(
                    f"Worker run_once: experiment {exp_id} raised; continuing with later jobs.",
                    exc_info=True,
                )
            started += 1
        return started

    async def _loop(self, session_factory, runner) -> None:
        idle_seconds = POLL_SECONDS
        while True:
            try:
                # Grace period lets the creating request's BackgroundTask claim
                # first; the lease makes double-claim impossible either way.
                started = await self.run_once(
                    session_factory, runner, pending_grace_seconds=30
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # keep the loop alive
                logger.error(f"Worker loop error: {exc}", exc_info=True)
                started = 0
            if started:
                idle_seconds = POLL_SECONDS
            await asyncio.sleep(idle_seconds)
            if not started:
                idle_seconds = min(POLL_MAX_SECONDS, idle_seconds * 2)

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
# "db" (default) polls experiment rows. "redis" is an optional transport:
# only the experiment id travels through a Redis list, and the runner's
# DB-lease conditional UPDATE still decides who claims it, so duplicate
# deliveries cannot double-run an experiment. Redis is an optional
# dependency (backend/requirements-redis.txt); selecting it without the
# package, without REDIS_URL, or with Redis unreachable fails explicitly
# (QueueUnavailableError) -- never a silent fallback to the DB queue.


class QueueUnavailableError(RuntimeError):
    """The configured queue backend cannot be used (explicit failure)."""


@runtime_checkable
class QueueBackend(Protocol):
    """Interface an experiment queue backend must implement."""

    name: str
    implemented: bool

    async def ensure_available(self) -> None:
        """Raise QueueUnavailableError if the backend cannot be used."""
        ...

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

    async def ensure_available(self) -> None:
        return None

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
    """Redis list queue carrying only experiment ids.

    FIFO via RPUSH (enqueue) / BLPOP (worker loop) / LPOP (run_once
    drain). The DB row stays the source of truth and the runner's
    lease UPDATE is the claim, so a duplicated id is claimed once and
    ignored by other workers. Transient custom keys are popped from
    the in-process supervisor only -- they never enter Redis, so a
    job needing one must be consumed by this process or it fails
    explicitly in the runner.

    ``client`` is injectable for tests (any object with async
    ``rpush``/``lpop``/``blpop``/``ping``); without it, a redis-py
    asyncio client is built lazily from ``redis_url``.
    """

    name = "redis"
    implemented = True

    def __init__(
        self,
        redis_url: str = "",
        *,
        client: Any = None,
        supervisor_instance: Optional[WorkerSupervisor] = None,
        queue_key: str = "parallax:experiments",
        block_timeout_seconds: float = 5.0,
    ):
        self._redis_url = (redis_url or "").strip()
        self._client = client
        self._owns_client = client is None
        self._supervisor = supervisor_instance or supervisor
        self.queue_key = (queue_key or "").strip()
        if not self.queue_key:
            raise ValueError("REDIS_QUEUE_KEY must not be empty")
        if float(block_timeout_seconds) <= 0:
            raise ValueError("REDIS_BLOCK_TIMEOUT_SECONDS must be > 0")
        self.block_timeout_seconds = float(block_timeout_seconds)
        self._loop_task: Optional[asyncio.Task] = None
        self._failure_counts: Dict[str, int] = {}

    def _get_client(self):
        if self._client is not None:
            return self._client
        if not self._redis_url:
            raise QueueUnavailableError(
                "QUEUE_BACKEND=redis requires REDIS_URL to be set; "
                "refusing to fall back to the DB queue silently."
            )
        try:
            import redis.asyncio as redis_asyncio
        except ImportError as exc:
            raise QueueUnavailableError(
                "QUEUE_BACKEND=redis requires the optional redis package; "
                "install backend/requirements-redis.txt. Refusing to "
                "fall back to the DB queue silently."
            ) from exc
        # decode_responses: ids come back as str. The URL (which may
        # embed a password) is never logged or put in error messages.
        self._client = redis_asyncio.from_url(
            self._redis_url, decode_responses=True
        )
        return self._client

    async def _call(self, operation: str, awaitable):
        try:
            return await awaitable
        except asyncio.CancelledError:
            raise
        except QueueUnavailableError:
            raise
        except Exception as exc:
            raise QueueUnavailableError(
                f"Redis queue {operation} failed ({type(exc).__name__}); "
                "experiment rows remain PENDING in the DB and no DB-queue "
                "fallback was used."
            ) from exc

    async def ensure_available(self) -> None:
        client = self._get_client()
        await self._call("ping", client.ping())

    async def enqueue(self, experiment_id: str) -> None:
        if not experiment_id:
            raise ValueError("experiment_id must not be empty")
        client = self._get_client()
        await self._call("enqueue", client.rpush(self.queue_key, experiment_id))

    async def recover_pending(self, session_factory) -> int:
        """Re-enqueue claimable rows (startup recovery after a restart).

        Covers messages lost between LPOP and claim and rows whose
        enqueue failed earlier. Duplicates are harmless: the DB
        lease lets only one worker claim each experiment.
        """
        ids = await self._supervisor.claimable_experiment_ids(session_factory)
        for exp_id in ids:
            await self.enqueue(exp_id)
        return len(ids)

    async def _run_one(self, experiment_id: str, session_factory, runner) -> None:
        key = self._supervisor.peek_transient_key(experiment_id)
        await runner(
            experiment_id,
            session_factory=session_factory,
            custom_api_key=key,
            recovered=True,
        )

    @staticmethod
    def _decode(item) -> Optional[str]:
        if item is None:
            return None
        # BLPOP returns (key, value); LPOP returns the value.
        value = item[1] if isinstance(item, (tuple, list)) else item
        if isinstance(value, bytes):
            value = value.decode("utf-8", errors="replace")
        value = str(value).strip()
        return value or None

    async def run_once(self, session_factory, runner, *, pending_grace_seconds: float = 0) -> int:
        """Drain currently queued ids (non-blocking) and run each once.

        ``pending_grace_seconds`` is accepted for protocol parity; the
        Redis list has no creation timestamps, so it is not applied.
        """
        client = self._get_client()
        started = 0
        failed: List[str] = []
        while True:
            item = await self._call("dequeue", client.lpop(self.queue_key))
            exp_id = self._decode(item)
            if exp_id is None:
                break
            started += 1
            try:
                await self._run_one(exp_id, session_factory, runner)
                self._failure_counts.pop(exp_id, None)
            except asyncio.CancelledError:
                # Popped but not run: put it back before propagating.
                try:
                    await self.enqueue(exp_id)
                except Exception:
                    logger.error(f"Redis requeue on cancel failed for {exp_id}", exc_info=True)
                raise
            except Exception:
                # Poison isolation + pop-loss mitigation: collect and
                # requeue AFTER the drain so later jobs run first and
                # the failed job is not lost.
                logger.error(
                    f"Redis run_once: experiment {exp_id} raised; requeueing after drain.",
                    exc_info=True,
                )
                failed.append(exp_id)
        for exp_id in failed:
            count = self._failure_counts.get(exp_id, 0) + 1
            self._failure_counts[exp_id] = count
            if count <= REDIS_REQUEUE_MAX_FAILURES:
                await self.enqueue(exp_id)
            else:
                logger.error(
                    f"Redis: experiment {exp_id} failed {count} times; "
                    "leaving DB row PENDING for recovery instead of requeueing."
                )
        return started

    async def _loop(self, session_factory, runner) -> None:
        client = self._get_client()
        recovery_interval = POLL_SECONDS
        next_recovery = 0.0
        while True:
            exp_id = None
            try:
                item = await client.blpop(
                    self.queue_key, timeout=self.block_timeout_seconds
                )
                exp_id = self._decode(item)
                if exp_id is not None:
                    await self._run_one(exp_id, session_factory, runner)
                    self._failure_counts.pop(exp_id, None)
                    recovery_interval = POLL_SECONDS
                elif time.monotonic() >= next_recovery:
                    # Idle: periodically re-enqueue claimable DB rows.
                    # Covers messages lost between pop and claim (crash)
                    # and rows whose enqueue failed; duplicates are
                    # harmless under the DB lease. Grace avoids flooding
                    # duplicates for freshly-created rows.
                    try:
                        ids = await self._supervisor.claimable_experiment_ids(
                            session_factory, pending_grace_seconds=60
                        )
                        for pending_id in ids:
                            await self.enqueue(pending_id)
                    except Exception:
                        logger.warning("Redis periodic recovery failed", exc_info=True)
                    self._supervisor.purge_expired_transient_keys()
                    # Idle: back off the DB recovery scan (5s -> 60s).
                    next_recovery = time.monotonic() + recovery_interval
                    recovery_interval = min(60, recovery_interval * 2)
            except asyncio.CancelledError:
                if exp_id is not None:
                    try:
                        await self.enqueue(exp_id)
                    except Exception:
                        logger.error(f"Redis requeue on cancel failed for {exp_id}", exc_info=True)
                raise
            except Exception as exc:  # keep the loop alive, but loudly
                logger.error(f"Redis worker loop error: {exc}", exc_info=True)
                if exp_id is not None:
                    # Pop-loss mitigation: requeue to the tail (later
                    # jobs run first), capped per process.
                    count = self._failure_counts.get(exp_id, 0) + 1
                    self._failure_counts[exp_id] = count
                    if count <= REDIS_REQUEUE_MAX_FAILURES:
                        try:
                            await self.enqueue(exp_id)
                        except Exception:
                            logger.error(f"Redis requeue failed for {exp_id}", exc_info=True)
                await asyncio.sleep(POLL_SECONDS)

    def start_loop(self, session_factory, runner) -> None:
        # Resolve the client now so missing package/URL fails at
        # startup, not silently inside the background task.
        self._get_client()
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
        if self._owns_client and self._client is not None:
            client, self._client = self._client, None
            aclose = getattr(client, "aclose", None) or getattr(client, "close", None)
            if aclose is not None:
                result = aclose()
                if asyncio.iscoroutine(result):
                    await result


_configured_backend: Optional[QueueBackend] = None
_configured_backend_key: Optional[tuple] = None


def get_queue_backend(
    name: Optional[str] = None,
    supervisor_instance: Optional[WorkerSupervisor] = None,
) -> QueueBackend:
    """Resolve a queue backend by name (default: settings.QUEUE_BACKEND).

    "db" returns the DB-lease backend. "redis" returns the Redis
    backend built from settings (REDIS_URL etc.); the configured
    instance is cached so the API enqueue path and the worker loop
    share one client. Anything else raises ValueError. Missing
    REDIS_URL/package surfaces as QueueUnavailableError on use
    (ensure_available/enqueue/start_loop), never a DB fallback.
    """
    global _configured_backend, _configured_backend_key
    from app.core.config import settings

    if name is None:
        name = settings.QUEUE_BACKEND
    normalized = (name or "db").strip().lower()
    if normalized == "db":
        if supervisor_instance is not None:
            return supervisor_instance.queue_backend
        return supervisor.queue_backend
    if normalized == "redis":
        sup = supervisor_instance or supervisor
        key = (
            settings.REDIS_URL,
            settings.REDIS_QUEUE_KEY,
            settings.REDIS_BLOCK_TIMEOUT_SECONDS,
            id(sup),
        )
        if _configured_backend is None or _configured_backend_key != key:
            _configured_backend = RedisQueueBackend(
                settings.REDIS_URL,
                supervisor_instance=sup,
                queue_key=settings.REDIS_QUEUE_KEY,
                block_timeout_seconds=settings.REDIS_BLOCK_TIMEOUT_SECONDS,
            )
            _configured_backend_key = key
        return _configured_backend
    raise ValueError(
        f"QUEUE_BACKEND={name!r} is not implemented; use 'db' "
        "(default DB-lease worker) or 'redis' (optional, needs "
        "REDIS_URL). See docs/DEPLOYMENT.md."
    )
