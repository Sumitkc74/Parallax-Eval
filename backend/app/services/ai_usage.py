"""Central AI-usage monitoring: one ledger for every AI request.

Every dispatched logical AI request -- target/judge/critic/mutator/
translate generation and semantic/retrieval embeddings -- is recorded
exactly once by the monitored wrappers below:

* in-process Prometheus-style counters (provider/model/role/status,
  tokens, cost, latency, retries, errors, quota), cardinality-capped;
* a per-context recorder buffer that callers flush to the
  ``ai_usage_events`` table (experiment runs and standalone endpoints),
  giving persisted per-experiment and aggregate usage that survives
  restart/resume;
* optional DB-backed global daily caps (calls/tokens/cost), shared
  across replicas: a conservative reservation is atomically charged to
  ``ai_usage_daily_counters`` before dispatch and reconciled to actual
  tokens/cost afterwards (released when an inner budget/limit blocks
  before dispatch). Caps unset = no DB access at all. Per-experiment
  ``max_ai_calls`` budget enforcement stays in
  ``ai_budget.BudgetTracker``; embedding requests now also acquire from
  that tracker when they run inside an experiment context.

Privacy: events carry only bounded labels + numbers. Prompt/response
text, API keys, endpoint URLs, and provider error bodies are never
recorded or logged here.
"""
from __future__ import annotations

import asyncio
import contextvars
import math
import random
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional, Sequence

from sqlalchemy import func, select, update

from app.core.config import settings
from app.core.logging import logger

MAX_SERIES = 512
_BLOCKED_STATUSES = {"budget_blocked", "limit_blocked"}


class AIUsageLimitError(RuntimeError):
    """Daily AI usage cap reached; raised before dispatch (HTTP 429).

    Also raised (``status_code=503``, ``cap_unavailable=True``) when
    caps are configured but the cap database cannot be reached: the
    request fails closed and is not dispatched. The type name is kept
    identical for both so existing callers that re-raise
    ``AIUsageLimitError`` by name never swallow a cap outage as a
    degradable provider error.
    """

    status_code = 429

    def __init__(
        self,
        message: str,
        *,
        attempts: int = 0,
        model: str = "",
        status_code: Optional[int] = None,
        cap_unavailable: bool = False,
    ):
        super().__init__(message)
        self.attempts = attempts
        self.model = model
        if status_code is not None:
            self.status_code = status_code
        self.cap_unavailable = cap_unavailable


@dataclass
class UsageContext:
    experiment_id: Optional[str] = None
    role: Optional[str] = None
    recorder: Optional["UsageRecorder"] = None
    budget_tracker: Any = None


_context: contextvars.ContextVar[Optional[UsageContext]] = contextvars.ContextVar(
    "parallax_ai_usage_context", default=None
)


def current_context() -> Optional[UsageContext]:
    return _context.get()


@contextmanager
def usage_context(
    *,
    experiment_id: Optional[str] = None,
    role: Optional[str] = None,
    recorder: Optional["UsageRecorder"] = None,
    budget_tracker: Any = None,
) -> Iterator[UsageContext]:
    """Set/merge the ambient usage context (experiment, role, sink)."""
    parent = _context.get()
    ctx = UsageContext(
        experiment_id=experiment_id if experiment_id is not None else (parent.experiment_id if parent else None),
        role=role if role is not None else (parent.role if parent else None),
        recorder=recorder if recorder is not None else (parent.recorder if parent else None),
        budget_tracker=budget_tracker if budget_tracker is not None else (parent.budget_tracker if parent else None),
    )
    token = _context.set(ctx)
    try:
        yield ctx
    finally:
        _context.reset(token)


def _clean_label(value: Any, default: str, limit: int = 200) -> str:
    text = str(value or "").strip()
    return (text[:limit] if text else default)


def infer_provider(model: str, provider_hint: Optional[str] = None) -> str:
    if provider_hint:
        return _clean_label(provider_hint, "unknown", 50).lower()
    m = (model or "").lower()
    if "mock" in m:
        return "mock"
    # Shared canonical inference (gateway routing / benchmark
    # independence use the same mapping, incl. nvidia/groq).
    from app.services.model_providers import infer_model_provider

    provider = infer_model_provider(model)
    if provider:
        return provider
    return "custom" if m else "unknown"


class UsageRegistry:
    """Thread-safe in-process counters (Prometheus source) + daily caps."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._series: Dict[tuple, Dict[str, float]] = {}
        self._day: Optional[str] = None
        self._day_totals = {"calls": 0, "tokens": 0, "cost_usd": 0.0}
        self.flush_failures = 0

    def reset(self) -> None:
        with self._lock:
            self._series.clear()
            self._day = None
            self._day_totals = {"calls": 0, "tokens": 0, "cost_usd": 0.0}
            self.flush_failures = 0

    def _roll_day_locked(self) -> None:
        today = datetime.now(timezone.utc).date().isoformat()
        if self._day != today:
            self._day = today
            self._day_totals = {"calls": 0, "tokens": 0, "cost_usd": 0.0}

    def check_daily_caps(self) -> None:
        """Local fast-path pre-check against this process's day totals.

        The authoritative global check is the DB reservation
        (``reserve_daily_cap`` / ``reserve_daily_cap_sync``), which
        counts every replica. This pre-check only avoids a DB round
        trip when this process alone has already reached a cap (for
        example usage recorded before caps were enabled that day).
        Caps are opt-in (None = disabled).
        """
        max_calls = getattr(settings, "AI_USAGE_DAILY_MAX_CALLS", None)
        max_tokens = getattr(settings, "AI_USAGE_DAILY_MAX_TOKENS", None)
        max_cost = getattr(settings, "AI_USAGE_DAILY_MAX_COST_USD", None)
        if max_calls is None and max_tokens is None and max_cost is None:
            return
        with self._lock:
            self._roll_day_locked()
            totals = dict(self._day_totals)
        if max_calls is not None and totals["calls"] >= int(max_calls):
            raise AIUsageLimitError(
                f"Daily AI call cap reached ({totals['calls']}/{int(max_calls)}); "
                "request not dispatched."
            )
        if max_tokens is not None and totals["tokens"] >= int(max_tokens):
            raise AIUsageLimitError(
                f"Daily AI token cap reached ({totals['tokens']}/{int(max_tokens)}); "
                "request not dispatched."
            )
        if max_cost is not None and totals["cost_usd"] >= float(max_cost):
            raise AIUsageLimitError(
                f"Daily AI cost cap reached (${totals['cost_usd']:.4f}/"
                f"${float(max_cost):.4f}); request not dispatched."
            )

    def record(self, event: Dict[str, Any]) -> None:
        key = (
            event["provider"], event["model"], event["role"],
            event["operation"], event["status"],
        )
        with self._lock:
            self._roll_day_locked()
            if key not in self._series and len(self._series) >= MAX_SERIES:
                key = (event["provider"], "other", event["role"],
                       event["operation"], event["status"])
            bucket = self._series.setdefault(key, {
                "calls": 0, "attempts": 0, "retries": 0, "input_count": 0,
                "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
                "cost_usd": 0.0, "latency_ms_total": 0, "latency_count": 0,
            })
            dispatched = event["status"] not in _BLOCKED_STATUSES
            if dispatched:
                bucket["calls"] += 1
                self._day_totals["calls"] += 1
            bucket["attempts"] += int(event.get("attempts") or 0)
            bucket["retries"] += max(0, int(event.get("attempts") or 0) - 1) if dispatched else 0
            bucket["input_count"] += int(event.get("input_count") or 0)
            for field_name in ("prompt_tokens", "completion_tokens", "total_tokens"):
                bucket[field_name] += int(event.get(field_name) or 0)
            bucket["cost_usd"] += float(event.get("cost_usd") or 0.0)
            if dispatched:
                bucket["latency_ms_total"] += int(event.get("latency_ms") or 0)
                bucket["latency_count"] += 1
                self._day_totals["tokens"] += int(event.get("total_tokens") or 0)
                self._day_totals["cost_usd"] += float(event.get("cost_usd") or 0.0)

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            self._roll_day_locked()
            return {
                "series": [
                    {
                        "provider": k[0], "model": k[1], "role": k[2],
                        "operation": k[3], "status": k[4], **dict(v),
                    }
                    for k, v in sorted(self._series.items())
                ],
                "today_utc": dict(self._day_totals),
                "flush_failures": self.flush_failures,
            }

    def note_flush_failure(self) -> None:
        with self._lock:
            self.flush_failures += 1


registry = UsageRegistry()

# --- DB-backed global daily caps ---------------------------------------
#
# One ai_usage_daily_counters row per UTC day, shared by every replica.
# Before dispatch a reservation (1 call + conservative token/cost
# estimate) is charged with a single conditional UPDATE, so concurrent
# replicas cannot collectively pass a configured cap: the update only
# applies while calls/tokens/cost stay within every configured cap.
# After dispatch the reservation is reconciled to the actual reported
# tokens/cost (delta may be negative); a call blocked before dispatch
# by an inner budget/limit releases the whole reservation. Failures
# with no reported usage reconcile tokens/cost to 0 but keep the call.
# Cancellation (or a crash) after reserving leaves the estimate
# charged for the rest of the UTC day -- dispatch/billing is unknown,
# so caps fail closed rather than refunding; there is no expiry sweep.
# A provider reporting actuals above the estimate (retries billed
# separately, max_tokens ignored) can push the counter over a cap
# after the fact; subsequent calls are then blocked.
#
# Estimates are deliberately conservative: prompt/input tokens are
# bounded by UTF-8 byte length (+ fixed template overhead) and
# generate adds the full max_tokens completion allowance, priced with
# the gateway pricing table. A single call whose estimate alone
# exceeds a token/cost cap is therefore blocked even if its actual
# usage would have fit. Embedding cost uses
# EMBEDDING_PRICE_PER_1K_TOKENS_USD; unset price reserves/records 0
# (unknown, not free), so a cost cap cannot account embeddings until
# a price is configured.
#
# When no cap is configured nothing here touches the DB (no session
# factory resolution, no bridge thread). When caps are configured and
# the DB is unreachable the request fails closed with
# AIUsageLimitError(cap_unavailable=True) before dispatch.

_RESERVATION_OVERHEAD_TOKENS = 64
_SYNC_BRIDGE_TIMEOUT_SECONDS = 30.0
# Shared-cache SQLite reports SQLITE_LOCKED ("database table is
# locked") immediately -- busy_timeout does not apply -- and
# PostgreSQL can deadlock/serialization-fail under replica contention.
# Retry those transient errors with jittered exponential backoff for a
# bounded window instead of a few synchronized attempts: the atomic
# conditional UPDATE is simply re-run, so the cap is never weakened,
# and only a lock/outage lasting the whole window fails closed as
# cap_unavailable.
_CAP_DB_RETRY_DEADLINE_SECONDS = 10.0


def _daily_caps():
    """(max_calls, max_tokens, max_cost_micro_usd); None = uncapped."""
    max_calls = getattr(settings, "AI_USAGE_DAILY_MAX_CALLS", None)
    max_tokens = getattr(settings, "AI_USAGE_DAILY_MAX_TOKENS", None)
    max_cost = getattr(settings, "AI_USAGE_DAILY_MAX_COST_USD", None)
    return (
        int(max_calls) if max_calls is not None else None,
        int(max_tokens) if max_tokens is not None else None,
        int(round(float(max_cost) * 1_000_000)) if max_cost is not None else None,
    )


def daily_caps_configured() -> bool:
    return any(cap is not None for cap in _daily_caps())


def _utc_day() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _micro_ceil(cost_usd: float) -> int:
    return max(0, math.ceil(round(float(cost_usd or 0.0) * 1_000_000, 6)))


def _micro_round(cost_usd: float) -> int:
    return max(0, int(round(float(cost_usd or 0.0) * 1_000_000)))


def _embedding_price_per_1k() -> Optional[float]:
    price = getattr(settings, "EMBEDDING_PRICE_PER_1K_TOKENS_USD", None)
    if price is None:
        return None
    price = float(price)
    # Config validation rejects negative/non-finite; a monkeypatched
    # invalid price is treated as unconfigured rather than recorded.
    return price if math.isfinite(price) and price > 0 else None


def calculate_embedding_cost(tokens: int):
    """(cost_usd, cost_estimated) for an embedding token count.

    Unset/zero price -> (0.0, False): unknown or explicitly free.
    A positive configured price -> cost from that price, flagged
    estimated (operator pricing, not a provider invoice), whether or
    not the token count itself was estimated.
    """
    price = _embedding_price_per_1k()
    if price is None:
        return 0.0, False
    return round(max(0, int(tokens or 0)) / 1000.0 * price, 6), True


def _embedding_reservation_cost_micro(est_tokens: int) -> int:
    price = _embedding_price_per_1k()
    if price is None:
        return 0
    return max(0, math.ceil(round(est_tokens / 1000.0 * price * 1_000_000, 6)))


def _utf8_len(value: Any) -> int:
    if value is None:
        return 0
    text = value if isinstance(value, str) else str(value)
    return len(text.encode("utf-8", "ignore"))


def _estimated_text_tokens(texts: Sequence[str]) -> int:
    """Fallback recorded token estimate (~4 chars/token) when the
    provider reports no usage. Flagged usage_estimated by callers."""
    total = 0
    for text in texts:
        text = str(text or "")
        if text:
            total += max(1, math.ceil(len(text) / 4))
    return total


# Session-factory injection: per-provider constructor argument wins,
# then this process-wide override, then the app async_session_maker
# (read dynamically so tests/deployments swapping it are honoured).
_cap_session_factory_override: Any = None


def set_daily_cap_session_factory(session_factory: Any) -> Any:
    """Set/clear (None) the process-wide cap session factory.

    Returns the previous override. The factory must return an async
    context manager yielding an AsyncSession (async_sessionmaker).
    """
    global _cap_session_factory_override
    previous = _cap_session_factory_override
    _cap_session_factory_override = session_factory
    return previous


def _explicit_cap_session_factory(session_factory: Any) -> Any:
    if session_factory is not None:
        return session_factory
    return _cap_session_factory_override


def _default_cap_session_factory() -> Any:
    from app.core import database

    return database.async_session_maker


# Dedicated engine for the synchronous embedding path when no factory
# is injected: the app engine's pooled connections belong to the main
# event loop and must not be used from the bridge loop, so the bridge
# owns an engine created in its own loop from DATABASE_URL. A
# file/PG database is shared with other replicas as intended; an
# in-memory SQLite DATABASE_URL is a separate empty database here and
# caps fail closed (inject a factory to share an in-memory DB).
_dedicated_sync_engine: Any = None
_dedicated_sync_factory: Any = None
_dedicated_sync_url: Optional[str] = None


async def _dedicated_sync_session_factory() -> Any:
    """Bridge-loop only: session factory on a bridge-owned engine."""
    global _dedicated_sync_engine, _dedicated_sync_factory, _dedicated_sync_url
    url = settings.DATABASE_URL
    if _dedicated_sync_factory is not None and url == _dedicated_sync_url:
        return _dedicated_sync_factory
    if _dedicated_sync_engine is not None:
        await _dedicated_sync_engine.dispose()
    from sqlalchemy import event
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    connect_args: Dict[str, Any] = {}
    if url.startswith("sqlite"):
        connect_args = {"check_same_thread": False, "timeout": 30.0}
    engine = create_async_engine(url, connect_args=connect_args)
    if url.startswith("sqlite"):

        @event.listens_for(engine.sync_engine, "connect")
        def _cap_sqlite_pragma(dbapi_connection, _record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA busy_timeout=30000;")
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.close()

    _dedicated_sync_engine = engine
    _dedicated_sync_factory = async_sessionmaker(
        bind=engine, expire_on_commit=False, autoflush=False
    )
    _dedicated_sync_url = url
    return _dedicated_sync_factory


class _SyncCapBridge:
    """Persistent daemon thread + event loop running cap DB work for
    the synchronous embedding path. Started lazily, only when caps
    are configured and a sync embed actually reserves."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None

    def _ensure_started(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is not None and self._loop.is_running():
                return self._loop
            loop = asyncio.new_event_loop()
            ready = threading.Event()

            def _run() -> None:
                asyncio.set_event_loop(loop)
                ready.set()
                loop.run_forever()

            thread = threading.Thread(
                target=_run, name="ai-usage-cap-bridge", daemon=True
            )
            thread.start()
            ready.wait(timeout=5.0)
            self._loop, self._thread = loop, thread
            return loop

    def run(self, coro_factory, timeout: float = _SYNC_BRIDGE_TIMEOUT_SECONDS):
        loop = self._ensure_started()
        future = asyncio.run_coroutine_threadsafe(coro_factory(), loop)
        try:
            return future.result(timeout)
        except TimeoutError:
            future.cancel()
            raise


_sync_bridge_instance: Optional[_SyncCapBridge] = None
_sync_bridge_lock = threading.Lock()


def _sync_bridge() -> _SyncCapBridge:
    global _sync_bridge_instance
    with _sync_bridge_lock:
        if _sync_bridge_instance is None:
            _sync_bridge_instance = _SyncCapBridge()
        return _sync_bridge_instance


def _is_transient_cap_db_error(exc: BaseException) -> bool:
    message = f"{type(exc).__name__}: {exc}".lower()
    return any(
        marker in message
        for marker in ("locked", "busy", "deadlock", "serialization",
                       "could not serialize")
    )


async def _cap_retry_backoff(attempt: int, deadline: float) -> bool:
    """Sleep before retrying a transient cap-DB error.

    Returns False once the retry deadline has passed. Jitter keeps
    contending replicas from retrying in lockstep and re-colliding.
    """
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return False
    base = min(0.25, 0.01 * (2 ** min(attempt, 5)))
    await asyncio.sleep(min(remaining, base + random.uniform(0, base)))
    return time.monotonic() < deadline


def _cap_unavailable_error(exc: BaseException) -> AIUsageLimitError:
    return AIUsageLimitError(
        f"Daily AI cap check unavailable ({type(exc).__name__}); "
        "request not dispatched.",
        status_code=503,
        cap_unavailable=True,
    )


def _cap_exceeded_message(row, caps, est_tokens: int, est_cost_micro: int) -> str:
    max_calls, max_tokens, max_cost_micro = caps
    calls, tokens, cost_micro = row if row is not None else (0, 0, 0)
    parts = []
    if max_calls is not None and int(calls) + 1 > max_calls:
        parts.append(f"calls {int(calls)}+1/{max_calls}")
    if max_tokens is not None and int(tokens) + est_tokens > max_tokens:
        parts.append(f"tokens {int(tokens)}+{est_tokens}/{max_tokens}")
    if max_cost_micro is not None and int(cost_micro) + est_cost_micro > max_cost_micro:
        parts.append(
            f"cost ${int(cost_micro) / 1_000_000:.4f}"
            f"+${est_cost_micro / 1_000_000:.4f}"
            f"/${max_cost_micro / 1_000_000:.4f}"
        )
    detail = "; ".join(parts) if parts else "reservation exceeds configured cap"
    return f"Daily AI cap reached ({detail}); request not dispatched."


async def _reserve_in_db(factory, *, day, est_tokens, est_cost_micro, caps) -> None:
    from app.models.ai_usage import AIUsageDailyCounter as C

    max_calls, max_tokens, max_cost_micro = caps
    last_exc: Optional[BaseException] = None
    deadline = time.monotonic() + _CAP_DB_RETRY_DEADLINE_SECONDS
    attempt = 0
    while True:
        attempt += 1
        try:
            async with factory() as session:
                now = datetime.now(timezone.utc)
                bind = session.get_bind()
                dialect = bind.dialect.name if bind is not None else ""
                values = dict(
                    day=day, calls=0, tokens=0, cost_micro_usd=0,
                    created_at=now, updated_at=now,
                )
                if dialect == "postgresql":
                    from sqlalchemy.dialects.postgresql import insert as _insert
                    stmt = _insert(C).values(**values).on_conflict_do_nothing(
                        index_elements=["day"]
                    )
                elif dialect == "sqlite":
                    from sqlalchemy.dialects.sqlite import insert as _insert
                    stmt = _insert(C).values(**values).on_conflict_do_nothing(
                        index_elements=["day"]
                    )
                else:
                    raise RuntimeError(
                        f"unsupported database dialect {dialect!r} for "
                        "daily AI caps (postgresql/sqlite only)"
                    )
                await session.execute(stmt)
                conditions = [C.day == day]
                if max_calls is not None:
                    conditions.append(C.calls + 1 <= max_calls)
                if max_tokens is not None:
                    conditions.append(C.tokens + est_tokens <= max_tokens)
                if max_cost_micro is not None:
                    conditions.append(
                        C.cost_micro_usd + est_cost_micro <= max_cost_micro
                    )
                result = await session.execute(
                    update(C).where(*conditions).values(
                        calls=C.calls + 1,
                        tokens=C.tokens + est_tokens,
                        cost_micro_usd=C.cost_micro_usd + est_cost_micro,
                        updated_at=now,
                    )
                )
                if result.rowcount == 1:
                    await session.commit()
                    return
                row = (await session.execute(
                    select(C.calls, C.tokens, C.cost_micro_usd)
                    .where(C.day == day)
                )).first()
                await session.rollback()
                raise AIUsageLimitError(
                    _cap_exceeded_message(row, caps, est_tokens, est_cost_micro)
                )
        except AIUsageLimitError:
            raise
        except Exception as exc:  # DB down / locked / missing table
            last_exc = exc
            if _is_transient_cap_db_error(exc) and await _cap_retry_backoff(
                attempt, deadline
            ):
                continue
            break
    raise _cap_unavailable_error(last_exc) from last_exc


async def _settle_in_db(factory, *, day, delta_calls, delta_tokens,
                        delta_cost_micro) -> None:
    if delta_calls == 0 and delta_tokens == 0 and delta_cost_micro == 0:
        return
    from app.models.ai_usage import AIUsageDailyCounter as C

    last_exc: Optional[BaseException] = None
    deadline = time.monotonic() + _CAP_DB_RETRY_DEADLINE_SECONDS
    attempt = 0
    while True:
        attempt += 1
        try:
            async with factory() as session:
                result = await session.execute(
                    update(C).where(C.day == day).values(
                        calls=C.calls + delta_calls,
                        tokens=C.tokens + delta_tokens,
                        cost_micro_usd=C.cost_micro_usd + delta_cost_micro,
                        updated_at=datetime.now(timezone.utc),
                    )
                )
                if result.rowcount == 1:
                    await session.commit()
                    return
                await session.rollback()
                raise LookupError(f"daily AI counter row missing for {day}")
        except Exception as exc:
            last_exc = exc
            if _is_transient_cap_db_error(exc) and await _cap_retry_backoff(
                attempt, deadline
            ):
                continue
            break
    raise last_exc  # type: ignore[misc]


@dataclass
class DailyCapReservation:
    """A charged reservation; settle/release exactly once (idempotent).

    ``_session_factory=None`` means the dedicated sync-bridge factory
    (only produced by ``reserve_daily_cap_sync`` without injection).
    Settle failures are logged, never raised into dispatched work:
    the estimate simply remains charged for the day.
    """

    day: str
    est_tokens: int
    est_cost_micro_usd: int
    _session_factory: Any = None
    _settled: bool = field(default=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def settled(self) -> bool:
        with self._lock:
            return self._settled

    def _claim_settle(self) -> bool:
        with self._lock:
            if self._settled:
                return False
            self._settled = True
            return True

    def abandon(self) -> None:
        """Mark settled without reconciling (cancellation: the
        estimate remains charged, fail-closed)."""
        self._claim_settle()

    async def _settle(self, actual_tokens: int, actual_cost_micro: int,
                      release_call: bool) -> None:
        if not self._claim_settle():
            return
        try:
            factory = self._session_factory
            if factory is None:
                factory = await _dedicated_sync_session_factory()
            await _settle_in_db(
                factory,
                day=self.day,
                delta_calls=-1 if release_call else 0,
                delta_tokens=int(actual_tokens) - self.est_tokens,
                delta_cost_micro=int(actual_cost_micro) - self.est_cost_micro_usd,
            )
        except Exception:
            logger.warning(
                "AI daily cap reconcile failed for %s; reservation "
                "estimate remains charged", self.day,
            )

    async def settle_async(self, *, actual_tokens: int = 0,
                           actual_cost_usd: float = 0.0,
                           release_call: bool = False) -> None:
        await self._settle(
            max(0, int(actual_tokens or 0)),
            _micro_round(actual_cost_usd),
            release_call,
        )

    async def release_async(self) -> None:
        """Undo the whole reservation (blocked before dispatch)."""
        await self.settle_async(release_call=True)

    def settle_sync(self, *, actual_tokens: int = 0,
                    actual_cost_usd: float = 0.0,
                    release_call: bool = False) -> None:
        if self.settled:
            return
        try:
            _sync_bridge().run(
                lambda: self.settle_async(
                    actual_tokens=actual_tokens,
                    actual_cost_usd=actual_cost_usd,
                    release_call=release_call,
                )
            )
        except Exception:
            logger.warning(
                "AI daily cap reconcile failed for %s; reservation "
                "estimate remains charged", self.day,
            )

    def release_sync(self) -> None:
        self.settle_sync(release_call=True)


async def reserve_daily_cap(
    *,
    est_tokens: int,
    est_cost_usd: Optional[float] = None,
    est_cost_micro_usd: Optional[int] = None,
    session_factory: Any = None,
) -> Optional[DailyCapReservation]:
    """Atomically reserve 1 call + estimate against today's caps.

    Returns None (no DB access) when no cap is configured. Raises
    AIUsageLimitError when a cap would be exceeded, or with
    ``cap_unavailable=True`` when the cap DB cannot be reached.
    """
    caps = _daily_caps()
    if all(cap is None for cap in caps):
        return None
    est_tokens = max(0, int(est_tokens or 0))
    est_micro = (
        max(0, int(est_cost_micro_usd))
        if est_cost_micro_usd is not None
        else _micro_ceil(est_cost_usd or 0.0)
    )
    try:
        factory = _explicit_cap_session_factory(session_factory) \
            or _default_cap_session_factory()
    except Exception as exc:
        raise _cap_unavailable_error(exc) from exc
    day = _utc_day()
    await _reserve_in_db(
        factory, day=day, est_tokens=est_tokens,
        est_cost_micro=est_micro, caps=caps,
    )
    return DailyCapReservation(day, est_tokens, est_micro, _session_factory=factory)


def reserve_daily_cap_sync(
    *,
    est_tokens: int,
    est_cost_usd: Optional[float] = None,
    est_cost_micro_usd: Optional[int] = None,
    session_factory: Any = None,
) -> Optional[DailyCapReservation]:
    """Synchronous reserve_daily_cap for the embedding path.

    Runs the same atomic reservation on the bridge loop; an injected
    factory is used as-is there, otherwise a bridge-owned engine on
    DATABASE_URL. Same None / fail-closed semantics.
    """
    caps = _daily_caps()
    if all(cap is None for cap in caps):
        return None
    est_tokens = max(0, int(est_tokens or 0))
    est_micro = (
        max(0, int(est_cost_micro_usd))
        if est_cost_micro_usd is not None
        else _micro_ceil(est_cost_usd or 0.0)
    )
    explicit = _explicit_cap_session_factory(session_factory)
    day = _utc_day()

    async def _do_reserve() -> DailyCapReservation:
        factory = explicit or await _dedicated_sync_session_factory()
        await _reserve_in_db(
            factory, day=day, est_tokens=est_tokens,
            est_cost_micro=est_micro, caps=caps,
        )
        return DailyCapReservation(
            day, est_tokens, est_micro, _session_factory=explicit
        )

    try:
        return _sync_bridge().run(_do_reserve)
    except AIUsageLimitError:
        raise
    except Exception as exc:
        raise _cap_unavailable_error(exc) from exc


def _generate_reservation_estimate(args, kwargs, model):
    """(est_tokens, est_cost_micro) for a generate call.

    Prompt/system bounded by UTF-8 bytes + template overhead, plus
    the full max_tokens completion allowance, priced via the gateway
    table (unknown models at fallback pricing, mock/local at 0).
    Only the lengths are read; prompt text is never stored/logged.
    """
    prompt = kwargs.get("prompt", args[0] if len(args) > 0 else "")
    system = kwargs.get("system_prompt", args[4] if len(args) > 4 else None)
    raw_max = kwargs.get("max_tokens", args[3] if len(args) > 3 else 512)
    try:
        max_tokens = int(raw_max)
    except (TypeError, ValueError):
        max_tokens = 512
    if max_tokens < 1:
        max_tokens = 512
    max_tokens = min(max_tokens, 100_000_000)
    est_prompt = (
        _utf8_len(prompt) + _utf8_len(system) + _RESERVATION_OVERHEAD_TOKENS
    )
    from app.services.llm_gateway import calculate_token_cost

    est_cost = calculate_token_cost(str(model or ""), est_prompt, max_tokens)
    return est_prompt + max_tokens, _micro_ceil(est_cost)


class UsageRecorder:
    """Buffer of usage events for one experiment/request; flush to DB.

    Event ids are generated at record time and inserts use
    ON CONFLICT DO NOTHING, so a retried flush never double-counts.
    """

    def __init__(self, experiment_id: Optional[str] = None):
        self.experiment_id = experiment_id
        self._events: List[Dict[str, Any]] = []
        self._lock = threading.Lock()
        self._flush_lock = asyncio.Lock()

    def add(self, event: Dict[str, Any]) -> None:
        with self._lock:
            self._events.append(event)

    @property
    def pending_count(self) -> int:
        with self._lock:
            return len(self._events)

    def pending_events(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._events)

    async def _insert(self, session: Any, events: List[Dict[str, Any]]) -> None:
        from app.models.ai_usage import AIUsageEvent

        bind = session.get_bind()
        dialect = bind.dialect.name if bind is not None else ""
        if dialect == "postgresql":
            from sqlalchemy.dialects.postgresql import insert as pg_insert
            stmt = pg_insert(AIUsageEvent).values(events)
            stmt = stmt.on_conflict_do_nothing(index_elements=["id"])
        elif dialect == "sqlite":
            from sqlalchemy.dialects.sqlite import insert as sqlite_insert
            stmt = sqlite_insert(AIUsageEvent).values(events)
            stmt = stmt.on_conflict_do_nothing(index_elements=["id"])
        else:
            from sqlalchemy import insert as sa_insert
            stmt = sa_insert(AIUsageEvent).values(events)
        await session.execute(stmt)

    async def flush(self, session_factory: Any = None, session: Any = None) -> int:
        """Persist buffered events; returns rows handed to the DB.

        Failures keep the buffer for a later retry and are counted in
        the registry; monitoring must not fail the AI work itself.
        """
        async with self._flush_lock:
            with self._lock:
                events = list(self._events)
            if not events:
                return 0
            try:
                if session is not None:
                    await self._insert(session, events)
                    await session.commit()
                    flushed_ids = {e["id"] for e in events}
                    with self._lock:
                        self._events = [e for e in self._events if e["id"] not in flushed_ids]
                    return len(events)
                async with session_factory() as session:
                    await self._insert(session, events)
                    await session.commit()
            except Exception:
                registry.note_flush_failure()
                logger.warning(
                    "AI usage event flush failed (%d buffered); will retry",
                    len(events),
                )
                return 0
            flushed_ids = {e["id"] for e in events}
            with self._lock:
                self._events = [e for e in self._events if e["id"] not in flushed_ids]
            return len(events)


def _record_event(
    *,
    role: str,
    operation: str,
    provider: str,
    model: str,
    status: str,
    attempts: int,
    input_count: int = 1,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    cost_usd: float = 0.0,
    latency_ms: int = 0,
    usage_estimated: bool = False,
    cost_estimated: bool = False,
    error_type: Optional[str] = None,
) -> Dict[str, Any]:
    ctx = current_context()
    prompt_tokens = max(0, int(prompt_tokens or 0))
    completion_tokens = max(0, int(completion_tokens or 0))
    event = {
        "id": str(uuid.uuid4()),
        "experiment_id": ctx.experiment_id if ctx else None,
        "role": _clean_label(role, "unknown", 50),
        "operation": operation,
        "provider": _clean_label(provider, "unknown", 50).lower(),
        "model": _clean_label(model, "", 200),
        "status": status,
        "attempts": max(0, int(attempts or 0)),
        "input_count": max(0, int(input_count or 0)),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
        "cost_usd": round(float(cost_usd or 0.0), 6),
        "latency_ms": max(0, int(latency_ms or 0)),
        "usage_estimated": bool(usage_estimated),
        "cost_estimated": bool(cost_estimated),
        "error_type": _clean_label(error_type, "", 100) or None,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    }
    registry.record(event)
    if ctx is not None and ctx.recorder is not None:
        ctx.recorder.add(event)
    return event


def _status_for_error(exc: BaseException) -> str:
    name = type(exc).__name__
    if name == "ProviderQuotaError" \
            or getattr(exc, "provider_status_code", None) == 429 \
            or getattr(exc, "status_code", None) == 429:
        # Daily-cap blocks are not provider quota.
        return "limit_blocked" if isinstance(exc, AIUsageLimitError) else "quota"
    if name == "AIBudgetExceededError" \
            or getattr(exc, "budget_blocked", False):
        return "budget_blocked"
    if name == "ProviderBlockedError":
        return "blocked"
    if name == "EmptyProviderResponseError":
        return "empty"
    return "error"


class MonitoredProvider:
    """Generate wrapper recording each logical call exactly once.

    ``cap_session_factory`` injects the daily-cap DB session factory
    (tests / non-default DB); None uses the process override or the
    app session maker. Ignored entirely when no cap is configured.
    """

    _is_monitored = True

    def __init__(self, provider: Any, role: Optional[str] = None,
                 cap_session_factory: Any = None):
        # Never double-wrap: an already-monitored provider records itself.
        self._provider = getattr(provider, "_provider", provider) \
            if getattr(provider, "_is_monitored", False) else provider
        self._role = role
        self._cap_session_factory = cap_session_factory

    def __getattr__(self, name: str) -> Any:
        return getattr(self._provider, name)

    async def generate(self, *args: Any, **kwargs: Any):
        role = kwargs.pop("usage_role", None) or self._role \
            or (current_context().role if current_context() else None) or "unknown"
        model = kwargs.get("model") or (args[1] if len(args) > 1 else None) or ""
        start = time.perf_counter()
        reservation: Optional[DailyCapReservation] = None
        try:
            registry.check_daily_caps()
            if daily_caps_configured():
                est_tokens, est_cost_micro = _generate_reservation_estimate(
                    args, kwargs, model
                )
                reservation = await reserve_daily_cap(
                    est_tokens=est_tokens,
                    est_cost_micro_usd=est_cost_micro,
                    session_factory=self._cap_session_factory,
                )
        except AIUsageLimitError as exc:
            _record_event(
                role=role, operation="generate",
                provider=infer_provider(str(model)), model=str(model),
                status="limit_blocked", attempts=0,
                error_type=type(exc).__name__,
            )
            raise
        except Exception as exc:
            # Cap estimation/reservation infrastructure failure:
            # fail closed before dispatch, explicitly.
            _record_event(
                role=role, operation="generate",
                provider=infer_provider(str(model)), model=str(model),
                status="limit_blocked", attempts=0,
                error_type=type(exc).__name__,
            )
            raise _cap_unavailable_error(exc) from exc
        try:
            resp = await self._provider.generate(*args, **kwargs)
        except BaseException as exc:
            if isinstance(exc, Exception):
                status = _status_for_error(exc)
                prompt_tokens = int(getattr(exc, "prompt_tokens", 0) or 0)
                completion_tokens = int(
                    getattr(exc, "completion_tokens", 0) or 0
                )
                cost_usd = float(getattr(exc, "cost_usd", 0.0) or 0.0)
                _record_event(
                    role=role, operation="generate",
                    provider=infer_provider(
                        str(getattr(exc, "model", "") or model),
                        getattr(exc, "provider", None),
                    ),
                    model=str(getattr(exc, "model", "") or model),
                    status=status,
                    attempts=int(getattr(exc, "attempts", 1) or 1)
                    if status not in _BLOCKED_STATUSES else 0,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    cost_usd=cost_usd,
                    latency_ms=int((time.perf_counter() - start) * 1000),
                    error_type=type(exc).__name__,
                )
                if reservation is not None:
                    if status in _BLOCKED_STATUSES:
                        # Inner budget/limit stopped it pre-dispatch.
                        await reservation.release_async()
                    else:
                        await reservation.settle_async(
                            actual_tokens=prompt_tokens + completion_tokens,
                            actual_cost_usd=cost_usd,
                        )
            elif reservation is not None:
                # Cancellation: dispatch/billing unknown, keep the
                # reservation charged (fail-closed), as before no
                # ledger event is recorded for a cancelled call.
                reservation.abandon()
            raise
        prompt_tokens = int(getattr(resp, "prompt_tokens", 0) or 0)
        completion_tokens = int(getattr(resp, "completion_tokens", 0) or 0)
        cost_usd = float(getattr(resp, "cost_usd", 0.0) or 0.0)
        if reservation is not None:
            await reservation.settle_async(
                actual_tokens=prompt_tokens + completion_tokens,
                actual_cost_usd=cost_usd,
            )
        _record_event(
            role=role, operation="generate",
            provider=infer_provider(
                str(getattr(resp, "model", "") or model),
                getattr(resp, "provider", None),
            ),
            model=str(getattr(resp, "model", "") or model),
            status="success",
            attempts=int(getattr(resp, "attempts", 1) or 1),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost_usd,
            latency_ms=int(getattr(resp, "latency_ms", 0) or 0)
            or int((time.perf_counter() - start) * 1000),
            usage_estimated=bool(getattr(resp, "usage_estimated", False)),
            cost_estimated=bool(getattr(resp, "cost_estimated", False)),
        )
        return resp


def monitored(provider: Any, role: Optional[str] = None,
              cap_session_factory: Any = None) -> MonitoredProvider:
    if getattr(provider, "_is_monitored", False):
        return provider  # type: ignore[return-value]
    return MonitoredProvider(
        provider, role=role, cap_session_factory=cap_session_factory
    )


class MonitoredEmbeddingProvider:
    """Embedding wrapper: one event per request, input_count = texts.

    Cost comes from EMBEDDING_PRICE_PER_1K_TOKENS_USD (see
    calculate_embedding_cost); tokens are provider-reported when
    available, else a flagged chars/4 estimate. Daily caps reserve
    via the sync bridge before dispatch and reconcile afterwards.
    """

    _is_monitored = True

    def __init__(self, provider: Any, role: Optional[str] = None,
                 cap_session_factory: Any = None):
        self._provider = getattr(provider, "_provider", provider) \
            if getattr(provider, "_is_monitored", False) else provider
        self._role = role
        self._cap_session_factory = cap_session_factory

    def __getattr__(self, name: str) -> Any:
        return getattr(self._provider, name)

    @property
    def model(self) -> str:
        return str(getattr(self._provider, "model", "") or "")

    def embed(self, texts: Sequence[str]) -> List[List[float]]:
        inputs = list(texts or [])
        if not inputs:
            return []
        ctx = current_context()
        role = self._role or (ctx.role if ctx else None) or "embedding"
        model = self.model
        start = time.perf_counter()
        reservation: Optional[DailyCapReservation] = None
        try:
            registry.check_daily_caps()
            if daily_caps_configured():
                est_tokens = (
                    sum(_utf8_len(text) for text in inputs)
                    + _RESERVATION_OVERHEAD_TOKENS
                )
                reservation = reserve_daily_cap_sync(
                    est_tokens=est_tokens,
                    est_cost_micro_usd=_embedding_reservation_cost_micro(
                        est_tokens
                    ),
                    session_factory=self._cap_session_factory,
                )
            # Inside an experiment, embeddings count against max_ai_calls.
            if ctx is not None and ctx.budget_tracker is not None:
                ctx.budget_tracker.acquire_sync()
        except Exception as exc:
            if reservation is not None:
                # Budget blocked after reserving: not dispatched.
                reservation.release_sync()
            _record_event(
                role=role, operation="embedding", provider="embedding",
                model=model, status=_status_for_error(exc), attempts=0,
                input_count=len(inputs), error_type=type(exc).__name__,
            )
            raise
        usage: Dict[str, Any] = {}
        try:
            embed_with_usage = getattr(self._provider, "embed_with_usage", None)
            if callable(embed_with_usage):
                vectors, usage = embed_with_usage(inputs)
            else:
                vectors = self._provider.embed(inputs)
        except Exception as exc:
            status = _status_for_error(exc)
            prompt_tokens = int(getattr(exc, "prompt_tokens", 0) or 0)
            cost_usd = float(getattr(exc, "cost_usd", 0.0) or 0.0)
            _record_event(
                role=role, operation="embedding", provider="embedding",
                model=model, status=status, attempts=1,
                input_count=len(inputs), prompt_tokens=prompt_tokens,
                cost_usd=cost_usd,
                latency_ms=int((time.perf_counter() - start) * 1000),
                error_type=type(exc).__name__,
            )
            if reservation is not None:
                if status in _BLOCKED_STATUSES:
                    reservation.release_sync()
                else:
                    reservation.settle_sync(
                        actual_tokens=prompt_tokens,
                        actual_cost_usd=cost_usd,
                    )
            # Embedding quota inside an experiment stops remaining work
            # like generate quota instead of silently degrading.
            if status == "quota" and ctx is not None and ctx.budget_tracker is not None:
                raise ctx.budget_tracker.note_quota_error(exc) from exc
            raise
        raw_tokens = None
        if isinstance(usage, dict):
            raw_tokens = usage.get("prompt_tokens", usage.get("total_tokens"))
        if isinstance(raw_tokens, int) and not isinstance(raw_tokens, bool) \
                and raw_tokens >= 0:
            prompt_tokens = raw_tokens
            usage_estimated = False
        else:
            prompt_tokens = _estimated_text_tokens(inputs)
            usage_estimated = True
        cost_usd, cost_estimated = calculate_embedding_cost(prompt_tokens)
        if reservation is not None:
            reservation.settle_sync(
                actual_tokens=prompt_tokens, actual_cost_usd=cost_usd
            )
        _record_event(
            role=role, operation="embedding", provider="embedding",
            model=model, status="success", attempts=1,
            input_count=len(inputs), prompt_tokens=prompt_tokens,
            cost_usd=cost_usd,
            latency_ms=int((time.perf_counter() - start) * 1000),
            usage_estimated=usage_estimated,
            cost_estimated=cost_estimated,
        )
        return vectors


def monitored_embedding(provider: Any, role: Optional[str] = None,
                        cap_session_factory: Any = None) -> Any:
    if provider is None or getattr(provider, "_is_monitored", False):
        return provider
    return MonitoredEmbeddingProvider(
        provider, role=role, cap_session_factory=cap_session_factory
    )

# --- Aggregation helpers (persisted ledger) ------------------------------

def _empty_summary() -> Dict[str, Any]:
    return {
        "calls": 0, "attempts": 0, "retries": 0, "errors": 0,
        "quota_errors": 0, "blocked_calls": 0, "input_count": 0,
        "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
        "cost_usd": 0.0, "avg_latency_ms": 0.0,
        "by_role": {}, "by_provider_model": {}, "by_status": {},
    }


def summarize_rows(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate grouped ledger rows (see usage_summary_query)."""
    summary = _empty_summary()
    latency_total = 0
    for row in rows:
        calls = int(row.get("calls") or 0)
        status = str(row.get("status") or "")
        dispatched = status not in _BLOCKED_STATUSES
        if dispatched:
            summary["calls"] += calls
            latency_total += int(row.get("latency_ms_total") or 0)
        else:
            summary["blocked_calls"] += calls
        summary["attempts"] += int(row.get("attempts") or 0)
        if dispatched:
            summary["retries"] += max(0, int(row.get("attempts") or 0) - calls)
        if status not in ("success",) and dispatched:
            summary["errors"] += calls
        if status == "quota":
            summary["quota_errors"] += calls
        summary["input_count"] += int(row.get("input_count") or 0)
        for f in ("prompt_tokens", "completion_tokens", "total_tokens"):
            summary[f] += int(row.get(f) or 0)
        summary["cost_usd"] = round(summary["cost_usd"] + float(row.get("cost_usd") or 0.0), 6)
        for bucket_name, key in (
            ("by_role", str(row.get("role") or "unknown")),
            ("by_provider_model", f"{row.get('provider') or 'unknown'}/{row.get('model') or ''}"),
            ("by_status", status),
        ):
            bucket = summary[bucket_name].setdefault(
                key, {"calls": 0, "total_tokens": 0, "cost_usd": 0.0, "errors": 0}
            )
            if dispatched:
                bucket["calls"] += calls
            bucket["total_tokens"] += int(row.get("total_tokens") or 0)
            bucket["cost_usd"] = round(bucket["cost_usd"] + float(row.get("cost_usd") or 0.0), 6)
            if status not in ("success",) and dispatched:
                bucket["errors"] += calls
    if summary["calls"]:
        summary["avg_latency_ms"] = round(latency_total / summary["calls"], 2)
    return summary


async def fetch_usage_summary(
    session: Any,
    *,
    experiment_id: Optional[str] = None,
    since: Optional[datetime] = None,
) -> Dict[str, Any]:
    from app.models.ai_usage import AIUsageEvent as E

    stmt = select(
        E.role, E.provider, E.model, E.status,
        func.count(E.id).label("calls"),
        func.coalesce(func.sum(E.attempts), 0).label("attempts"),
        func.coalesce(func.sum(E.input_count), 0).label("input_count"),
        func.coalesce(func.sum(E.prompt_tokens), 0).label("prompt_tokens"),
        func.coalesce(func.sum(E.completion_tokens), 0).label("completion_tokens"),
        func.coalesce(func.sum(E.total_tokens), 0).label("total_tokens"),
        func.coalesce(func.sum(E.cost_usd), 0.0).label("cost_usd"),
        func.coalesce(func.sum(E.latency_ms), 0).label("latency_ms_total"),
    ).group_by(E.role, E.provider, E.model, E.status)
    if experiment_id is not None:
        stmt = stmt.where(E.experiment_id == experiment_id)
    if since is not None:
        stmt = stmt.where(E.created_at >= since)
    result = await session.execute(stmt)
    rows = [dict(r._mapping) for r in result.all()]
    return summarize_rows(rows)


def evaluate_alerts(last_24h: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Threshold alerts over the persisted last-24h aggregate."""
    alerts: List[Dict[str, Any]] = []

    def _check(name: str, value: float, threshold: Any) -> None:
        if threshold is None:
            return
        firing = value >= float(threshold)
        alerts.append({
            "name": name, "value": value, "threshold": float(threshold),
            "firing": bool(firing), "window": "24h",
        })

    _check("ai_calls_24h", last_24h.get("calls", 0),
           getattr(settings, "AI_USAGE_ALERT_CALLS_24H", None))
    _check("ai_tokens_24h", last_24h.get("total_tokens", 0),
           getattr(settings, "AI_USAGE_ALERT_TOKENS_24H", None))
    _check("ai_cost_usd_24h", last_24h.get("cost_usd", 0.0),
           getattr(settings, "AI_USAGE_ALERT_COST_USD_24H", None))
    _check("ai_quota_errors_24h", last_24h.get("quota_errors", 0),
           getattr(settings, "AI_USAGE_ALERT_QUOTA_ERRORS_24H", 1))
    calls = int(last_24h.get("calls") or 0)
    error_rate = (int(last_24h.get("errors") or 0) / calls) if calls else 0.0
    _check("ai_error_rate_24h", round(error_rate, 4),
           getattr(settings, "AI_USAGE_ALERT_ERROR_RATE_24H", None))
    return alerts


async def fetch_alerts(session: Any) -> List[Dict[str, Any]]:
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    summary = await fetch_usage_summary(session, since=since)
    return evaluate_alerts(summary)


def summarize_events(events: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Summary for one request's buffered events (standalone responses)."""
    rows = []
    for e in events:
        rows.append({
            "role": e.get("role"), "provider": e.get("provider"),
            "model": e.get("model"), "status": e.get("status"),
            "calls": 1, "attempts": e.get("attempts"),
            "input_count": e.get("input_count"),
            "prompt_tokens": e.get("prompt_tokens"),
            "completion_tokens": e.get("completion_tokens"),
            "total_tokens": e.get("total_tokens"),
            "cost_usd": e.get("cost_usd"),
            "latency_ms_total": e.get("latency_ms"),
        })
    return summarize_rows(rows)


async def fetch_usage_summaries_by_experiment(session: Any, experiment_ids: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    from app.models.ai_usage import AIUsageEvent as E

    if not experiment_ids:
        return {}
    stmt = select(
        E.experiment_id, E.role, E.provider, E.model, E.status,
        func.count(E.id).label("calls"),
        func.coalesce(func.sum(E.attempts), 0).label("attempts"),
        func.coalesce(func.sum(E.input_count), 0).label("input_count"),
        func.coalesce(func.sum(E.prompt_tokens), 0).label("prompt_tokens"),
        func.coalesce(func.sum(E.completion_tokens), 0).label("completion_tokens"),
        func.coalesce(func.sum(E.total_tokens), 0).label("total_tokens"),
        func.coalesce(func.sum(E.cost_usd), 0.0).label("cost_usd"),
        func.coalesce(func.sum(E.latency_ms), 0).label("latency_ms_total"),
    ).where(E.experiment_id.in_(list(experiment_ids))).group_by(
        E.experiment_id, E.role, E.provider, E.model, E.status
    )
    result = await session.execute(stmt)
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for r in result.all():
        row = dict(r._mapping)
        grouped.setdefault(str(row.pop("experiment_id")), []).append(row)
    return {eid: summarize_rows(rows) for eid, rows in grouped.items()}
