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
* optional in-process daily caps (calls/tokens/cost) enforced before
  dispatch. Per-experiment ``max_ai_calls`` budget enforcement stays in
  ``ai_budget.BudgetTracker``; embedding requests now also acquire from
  that tracker when they run inside an experiment context.

Privacy: events carry only bounded labels + numbers. Prompt/response
text, API keys, endpoint URLs, and provider error bodies are never
recorded or logged here.
"""
from __future__ import annotations

import asyncio
import contextvars
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional, Sequence

from sqlalchemy import func, select

from app.core.config import settings
from app.core.logging import logger

MAX_SERIES = 512
_BLOCKED_STATUSES = {"budget_blocked", "limit_blocked"}


class AIUsageLimitError(RuntimeError):
    """Daily AI usage cap reached; raised before dispatch (HTTP 429)."""

    status_code = 429

    def __init__(self, message: str, *, attempts: int = 0, model: str = ""):
        super().__init__(message)
        self.attempts = attempts
        self.model = model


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
    if m.startswith(("gemini", "models/gemini")):
        return "gemini"
    if m.startswith("azure/"):
        return "azure_openai"
    if m.startswith(("gpt-", "chatgpt-", "o1", "o3", "o4", "ft:")):
        return "openai"
    if m.startswith("custom/"):
        return "custom"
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
        """Raise before dispatch when a configured daily cap is reached.

        In-process only: with multiple replicas each process enforces
        its own share; the persisted ledger + alerts are the aggregate
        source of truth. Caps are opt-in (None = disabled).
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
    if name == "ProviderQuotaError" or getattr(exc, "status_code", None) == 429:
        # Daily-cap blocks are not provider quota.
        return "limit_blocked" if isinstance(exc, AIUsageLimitError) else "quota"
    if name == "AIBudgetExceededError":
        return "budget_blocked"
    if name == "ProviderBlockedError":
        return "blocked"
    if name == "EmptyProviderResponseError":
        return "empty"
    return "error"


class MonitoredProvider:
    """Generate wrapper recording each logical call exactly once."""

    _is_monitored = True

    def __init__(self, provider: Any, role: Optional[str] = None):
        # Never double-wrap: an already-monitored provider records itself.
        self._provider = getattr(provider, "_provider", provider) \
            if getattr(provider, "_is_monitored", False) else provider
        self._role = role

    def __getattr__(self, name: str) -> Any:
        return getattr(self._provider, name)

    async def generate(self, *args: Any, **kwargs: Any):
        role = kwargs.pop("usage_role", None) or self._role \
            or (current_context().role if current_context() else None) or "unknown"
        model = kwargs.get("model") or (args[1] if len(args) > 1 else None) or ""
        start = time.perf_counter()
        try:
            registry.check_daily_caps()
        except AIUsageLimitError as exc:
            _record_event(
                role=role, operation="generate",
                provider=infer_provider(str(model)), model=str(model),
                status="limit_blocked", attempts=0,
                error_type=type(exc).__name__,
            )
            raise
        try:
            resp = await self._provider.generate(*args, **kwargs)
        except Exception as exc:
            status = _status_for_error(exc)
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
                prompt_tokens=int(getattr(exc, "prompt_tokens", 0) or 0),
                completion_tokens=int(getattr(exc, "completion_tokens", 0) or 0),
                cost_usd=float(getattr(exc, "cost_usd", 0.0) or 0.0),
                latency_ms=int((time.perf_counter() - start) * 1000),
                error_type=type(exc).__name__,
            )
            raise
        _record_event(
            role=role, operation="generate",
            provider=infer_provider(
                str(getattr(resp, "model", "") or model),
                getattr(resp, "provider", None),
            ),
            model=str(getattr(resp, "model", "") or model),
            status="success",
            attempts=int(getattr(resp, "attempts", 1) or 1),
            prompt_tokens=int(getattr(resp, "prompt_tokens", 0) or 0),
            completion_tokens=int(getattr(resp, "completion_tokens", 0) or 0),
            cost_usd=float(getattr(resp, "cost_usd", 0.0) or 0.0),
            latency_ms=int(getattr(resp, "latency_ms", 0) or 0)
            or int((time.perf_counter() - start) * 1000),
            usage_estimated=bool(getattr(resp, "usage_estimated", False)),
            cost_estimated=bool(getattr(resp, "cost_estimated", False)),
        )
        return resp


def monitored(provider: Any, role: Optional[str] = None) -> MonitoredProvider:
    if getattr(provider, "_is_monitored", False):
        return provider  # type: ignore[return-value]
    return MonitoredProvider(provider, role=role)


class MonitoredEmbeddingProvider:
    """Embedding wrapper: one event per request, input_count = texts."""

    _is_monitored = True

    def __init__(self, provider: Any, role: Optional[str] = None):
        self._provider = getattr(provider, "_provider", provider) \
            if getattr(provider, "_is_monitored", False) else provider
        self._role = role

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
        try:
            registry.check_daily_caps()
            # Inside an experiment, embeddings count against max_ai_calls.
            if ctx is not None and ctx.budget_tracker is not None:
                ctx.budget_tracker.acquire_sync()
        except Exception as exc:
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
            if status == "error" and "429" in str(exc):
                status = "quota"
            _record_event(
                role=role, operation="embedding", provider="embedding",
                model=model, status=status, attempts=1,
                input_count=len(inputs),
                latency_ms=int((time.perf_counter() - start) * 1000),
                error_type=type(exc).__name__,
            )
            # Embedding quota inside an experiment stops remaining work
            # like generate quota instead of silently degrading.
            if status == "quota" and ctx is not None and ctx.budget_tracker is not None:
                raise ctx.budget_tracker.note_quota_error(exc) from exc
            raise
        prompt_tokens = int(usage.get("prompt_tokens") or usage.get("total_tokens") or 0)
        _record_event(
            role=role, operation="embedding", provider="embedding",
            model=model, status="success", attempts=1,
            input_count=len(inputs), prompt_tokens=prompt_tokens,
            latency_ms=int((time.perf_counter() - start) * 1000),
            usage_estimated=not bool(usage),
        )
        return vectors


def monitored_embedding(provider: Any, role: Optional[str] = None) -> Any:
    if provider is None or getattr(provider, "_is_monitored", False):
        return provider
    return MonitoredEmbeddingProvider(provider, role=role)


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
