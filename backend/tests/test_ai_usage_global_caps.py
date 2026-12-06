"""DB-backed global daily AI caps + configurable embedding pricing.

Replicas are simulated with separate engines/session factories on one
shared in-memory SQLite database; the conditional-UPDATE reservation
is the same code path PostgreSQL uses.
"""
import asyncio
import importlib.util
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, event, inspect, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings, settings
from app.models.ai_usage import AIUsageDailyCounter
from app.services.ai_budget import BudgetTracker, BudgetedProvider
from app.services.ai_usage import (
    AIUsageLimitError,
    UsageRecorder,
    calculate_embedding_cost,
    monitored,
    monitored_embedding,
    registry,
    reserve_daily_cap,
    usage_context,
)
from app.services.llm_gateway import LLMResponse


@pytest.fixture(autouse=True)
def _reset_usage_state(monkeypatch):
    registry.reset()
    for name in (
        "AI_USAGE_DAILY_MAX_CALLS",
        "AI_USAGE_DAILY_MAX_TOKENS",
        "AI_USAGE_DAILY_MAX_COST_USD",
        "EMBEDDING_PRICE_PER_1K_TOKENS_USD",
    ):
        monkeypatch.setattr(settings, name, None)
    yield
    registry.reset()


class FakeProvider:
    def __init__(self, *, delay=0.0, prompt_tokens=10, completion_tokens=5,
                 cost_usd=0.001, fail=None):
        self.calls = 0
        self.delay = delay
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.cost_usd = cost_usd
        self.fail = fail
        self.started = asyncio.Event()

    async def generate(self, prompt, model=None, temperature=0.0,
                       max_tokens=512, system_prompt=None):
        self.calls += 1
        self.started.set()
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise self.fail
        return LLMResponse(
            text="ok", prompt_tokens=self.prompt_tokens,
            completion_tokens=self.completion_tokens, latency_ms=1,
            model=model or "fake-1", cost_usd=self.cost_usd, attempts=1,
            provider="custom",
        )


class FakeEmbed:
    model = "embed-1"

    def __init__(self, usage=None):
        self.calls = 0
        self.usage = usage

    def embed_with_usage(self, texts):
        self.calls += 1
        return [[0.1, 0.2]] * len(texts), dict(self.usage or {})


@asynccontextmanager
async def shared_cap_factories(count=2):
    """Separate engines (replicas) on one shared in-memory SQLite DB."""
    url = (
        f"sqlite+aiosqlite:///file:parallax_caps_{uuid.uuid4().hex}"
        "?mode=memory&cache=shared&uri=true"
    )
    engines = []
    for _ in range(count):
        engine = create_async_engine(
            url, connect_args={"check_same_thread": False, "timeout": 30.0}
        )

        @event.listens_for(engine.sync_engine, "connect")
        def _busy_timeout(dbapi_connection, _record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA busy_timeout=30000;")
            cursor.close()

        engines.append(engine)
    anchor = await engines[0].connect()
    await anchor.run_sync(
        lambda conn: AIUsageDailyCounter.__table__.create(conn)
    )
    await anchor.commit()
    factories = [
        async_sessionmaker(bind=e, expire_on_commit=False, autoflush=False)
        for e in engines
    ]
    try:
        yield factories
    finally:
        await anchor.close()
        for engine in engines:
            await engine.dispose()


async def counter_row(factory):
    async with factory() as session:
        row = (await session.execute(
            select(AIUsageDailyCounter)
        )).scalar_one_or_none()
        if row is None:
            return None
        return {
            "day": row.day, "calls": row.calls, "tokens": row.tokens,
            "cost_micro_usd": row.cost_micro_usd,
        }


def test_embedding_price_config_validation():
    assert Settings(
        _env_file=None, EMBEDDING_PRICE_PER_1K_TOKENS_USD=""
    ).EMBEDDING_PRICE_PER_1K_TOKENS_USD is None
    assert Settings(
        _env_file=None, EMBEDDING_PRICE_PER_1K_TOKENS_USD=0
    ).EMBEDDING_PRICE_PER_1K_TOKENS_USD == 0
    assert Settings(
        _env_file=None, EMBEDDING_PRICE_PER_1K_TOKENS_USD=0.00002
    ).EMBEDDING_PRICE_PER_1K_TOKENS_USD == 0.00002
    with pytest.raises(ValidationError):
        Settings(_env_file=None, EMBEDDING_PRICE_PER_1K_TOKENS_USD=-0.1)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, EMBEDDING_PRICE_PER_1K_TOKENS_USD=float("inf"))


def test_embedding_cost_recorded_with_pricing(monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_PRICE_PER_1K_TOKENS_USD", 0.5)
    assert calculate_embedding_cost(2000) == (1.0, True)

    recorder = UsageRecorder()
    provider = monitored_embedding(FakeEmbed(usage={"prompt_tokens": 2000}))
    with usage_context(role="embedding_test", recorder=recorder):
        provider.embed(["a", "b"])
    event = recorder.pending_events()[0]
    assert event["prompt_tokens"] == 2000
    assert event["cost_usd"] == 1.0
    assert event["usage_estimated"] is False
    assert event["cost_estimated"] is True
    snapshot = registry.snapshot()
    assert snapshot["today_utc"]["cost_usd"] == 1.0
    assert snapshot["series"][0]["cost_usd"] == 1.0

    # No provider usage: tokens estimated (~4 chars/token), cost from
    # the estimate and still flagged estimated.
    recorder = UsageRecorder()
    provider = monitored_embedding(FakeEmbed(usage={}))
    with usage_context(role="embedding_test", recorder=recorder):
        provider.embed(["x" * 40])
    event = recorder.pending_events()[0]
    assert event["prompt_tokens"] == 10
    assert event["usage_estimated"] is True
    assert event["cost_usd"] == 0.005
    assert event["cost_estimated"] is True


def test_embedding_cost_zero_when_price_unset():
    assert calculate_embedding_cost(2000) == (0.0, False)
    recorder = UsageRecorder()
    provider = monitored_embedding(FakeEmbed(usage={"total_tokens": 42}))
    with usage_context(role="embedding_test", recorder=recorder):
        provider.embed(["a"])
    event = recorder.pending_events()[0]
    assert event["prompt_tokens"] == 42
    assert event["cost_usd"] == 0.0
    assert event["cost_estimated"] is False


@pytest.mark.asyncio
async def test_caps_unset_never_touches_db():
    def exploding_factory():
        raise AssertionError("DB must not be touched when caps are unset")

    provider = monitored(FakeProvider(), cap_session_factory=exploding_factory)
    resp = await provider.generate(prompt="x", model="fake-1")
    assert resp.text == "ok"
    embed = monitored_embedding(
        FakeEmbed(usage={"prompt_tokens": 3}),
        cap_session_factory=exploding_factory,
    )
    assert embed.embed(["a"]) == [[0.1, 0.2]]


@pytest.mark.asyncio
async def test_global_call_cap_across_replicas(monkeypatch):
    monkeypatch.setattr(settings, "AI_USAGE_DAILY_MAX_CALLS", 2)
    async with shared_cap_factories(2) as (factory_a, factory_b):
        provider_a = monitored(FakeProvider(), cap_session_factory=factory_a)
        provider_b = monitored(FakeProvider(), cap_session_factory=factory_b)
        await provider_a.generate(prompt="x", model="fake-1")
        # A different replica process has empty in-process counters;
        # only the DB counter can block the third call.
        registry.reset()
        await provider_b.generate(prompt="x", model="fake-1")
        registry.reset()
        with pytest.raises(AIUsageLimitError):
            await provider_a.generate(prompt="x", model="fake-1")
        row = await counter_row(factory_b)
        assert row["calls"] == 2
        assert row["tokens"] == 30  # reconciled actuals, 15 per call
        assert row["cost_micro_usd"] == 2000


@pytest.mark.asyncio
async def test_concurrent_replicas_cannot_exceed_call_cap(monkeypatch):
    monkeypatch.setattr(settings, "AI_USAGE_DAILY_MAX_CALLS", 3)
    async with shared_cap_factories(3) as factories:
        providers = [
            monitored(FakeProvider(delay=0.05), cap_session_factory=f)
            for f in factories
        ]
        results = await asyncio.gather(
            *[
                providers[i % 3].generate(prompt="x", model="fake-1")
                for i in range(10)
            ],
            return_exceptions=True,
        )
        successes = [r for r in results if not isinstance(r, BaseException)]
        blocked = [r for r in results if isinstance(r, AIUsageLimitError)]
        assert len(successes) == 3, results
        assert len(blocked) == 7
        assert all(not r.cap_unavailable for r in blocked)
        row = await counter_row(factories[0])
        assert row["calls"] == 3


@pytest.mark.asyncio
async def test_reservation_retries_transient_table_locks(monkeypatch):
    # Shared-cache SQLite raises "database table is locked" without
    # honouring busy_timeout; under load that outlasted the old
    # 5-attempt retry window and surfaced as cap_unavailable instead
    # of reserving once contention cleared.
    monkeypatch.setattr(settings, "AI_USAGE_DAILY_MAX_CALLS", 1)
    async with shared_cap_factories(1) as (factory,):
        attempts = {"count": 0}

        def flaky_factory():
            attempts["count"] += 1
            if attempts["count"] <= 8:
                raise RuntimeError("database table is locked")
            return factory()

        reservation = await reserve_daily_cap(
            est_tokens=10, session_factory=flaky_factory
        )
        assert reservation is not None
        assert attempts["count"] == 9
        assert (await counter_row(factory))["calls"] == 1
        await reservation.release_async()
        assert (await counter_row(factory))["calls"] == 0


@pytest.mark.asyncio
async def test_token_reservation_blocks_concurrent_then_reconciles(monkeypatch):
    # Estimate: 100 prompt bytes + 64 overhead + 10 max_tokens = 174.
    # Cap fits one reservation plus the first call's actuals (15).
    monkeypatch.setattr(settings, "AI_USAGE_DAILY_MAX_TOKENS", 189)
    async with shared_cap_factories(2) as (factory_a, factory_b):
        slow_a = monitored(FakeProvider(delay=0.05), cap_session_factory=factory_a)
        slow_b = monitored(FakeProvider(delay=0.05), cap_session_factory=factory_b)
        results = await asyncio.gather(
            slow_a.generate(prompt="x" * 100, model="fake-1", max_tokens=10),
            slow_b.generate(prompt="x" * 100, model="fake-1", max_tokens=10),
            return_exceptions=True,
        )
        assert sum(not isinstance(r, BaseException) for r in results) == 1
        assert sum(isinstance(r, AIUsageLimitError) for r in results) == 1
        row = await counter_row(factory_a)
        assert row["calls"] == 1
        assert row["tokens"] == 15  # estimate refunded to actuals
        # After reconcile the same call fits again sequentially.
        registry.reset()
        await slow_a.generate(prompt="x" * 100, model="fake-1", max_tokens=10)
        row = await counter_row(factory_a)
        assert row["calls"] == 2
        assert row["tokens"] == 30


@pytest.mark.asyncio
async def test_cost_reservation_blocks_concurrent_then_reconciles(monkeypatch):
    # gpt-4o-mini estimate: (1064 prompt tokens * $0.00015/1k)
    # + (1000 completion * $0.00060/1k) = $0.00076 reserved per call.
    monkeypatch.setattr(settings, "AI_USAGE_DAILY_MAX_COST_USD", 0.001)
    async with shared_cap_factories(2) as (factory_a, factory_b):
        fake_a = FakeProvider(delay=0.05, cost_usd=0.0001)
        fake_b = FakeProvider(delay=0.05, cost_usd=0.0001)
        provider_a = monitored(fake_a, cap_session_factory=factory_a)
        provider_b = monitored(fake_b, cap_session_factory=factory_b)
        results = await asyncio.gather(
            provider_a.generate(
                prompt="x" * 1000, model="gpt-4o-mini", max_tokens=1000
            ),
            provider_b.generate(
                prompt="x" * 1000, model="gpt-4o-mini", max_tokens=1000
            ),
            return_exceptions=True,
        )
        assert sum(not isinstance(r, BaseException) for r in results) == 1
        assert sum(isinstance(r, AIUsageLimitError) for r in results) == 1
        row = await counter_row(factory_a)
        assert row["calls"] == 1
        assert row["cost_micro_usd"] == 100  # reconciled to actual $0.0001
        registry.reset()
        await provider_a.generate(
            prompt="x" * 1000, model="gpt-4o-mini", max_tokens=1000
        )
        row = await counter_row(factory_a)
        assert row["cost_micro_usd"] == 200


@pytest.mark.asyncio
async def test_failure_reconciles_and_budget_block_releases(monkeypatch):
    monkeypatch.setattr(settings, "AI_USAGE_DAILY_MAX_CALLS", 10)

    class FakeFailure(Exception):
        prompt_tokens = 7
        completion_tokens = 3
        cost_usd = 0.002
        attempts = 1
        model = "fake-1"

    async with shared_cap_factories(1) as (factory,):
        provider = monitored(
            FakeProvider(fail=FakeFailure()), cap_session_factory=factory
        )
        with pytest.raises(FakeFailure):
            await provider.generate(prompt="x", model="fake-1")
        row = await counter_row(factory)
        # Dispatched failure: call kept, tokens/cost at reported actuals.
        assert row == {
            "day": row["day"], "calls": 1, "tokens": 10,
            "cost_micro_usd": 2000,
        }

    monkeypatch.setattr(settings, "AI_USAGE_DAILY_MAX_CALLS", 1)
    registry.reset()  # fresh replica: DB reservation must be reached
    async with shared_cap_factories(1) as (factory,):
        tracker = BudgetTracker(max_ai_calls=1, ai_calls_used=1)
        provider = monitored(
            BudgetedProvider(FakeProvider(), tracker),
            cap_session_factory=factory,
        )
        with pytest.raises(Exception):
            await provider.generate(prompt="x", model="fake-1")
        row = await counter_row(factory)
        # Blocked before dispatch: reservation fully released.
        assert row["calls"] == 0
        assert row["tokens"] == 0
        assert row["cost_micro_usd"] == 0
        registry.reset()
        provider = monitored(FakeProvider(), cap_session_factory=factory)
        await provider.generate(prompt="x", model="fake-1")
        assert (await counter_row(factory))["calls"] == 1


@pytest.mark.asyncio
async def test_cap_db_unavailable_fails_closed(monkeypatch):
    monkeypatch.setattr(settings, "AI_USAGE_DAILY_MAX_CALLS", 5)

    def exploding_factory():
        raise RuntimeError("db down")

    fake = FakeProvider()
    recorder = UsageRecorder()
    provider = monitored(fake, cap_session_factory=exploding_factory)
    with usage_context(role="target", recorder=recorder):
        with pytest.raises(AIUsageLimitError) as excinfo:
            await provider.generate(prompt="x", model="fake-1")
    assert excinfo.value.cap_unavailable is True
    assert excinfo.value.status_code == 503
    assert fake.calls == 0
    assert recorder.pending_events()[0]["status"] == "limit_blocked"

    embed_fake = FakeEmbed(usage={"prompt_tokens": 1})
    embed = monitored_embedding(
        embed_fake, cap_session_factory=exploding_factory
    )
    with pytest.raises(AIUsageLimitError) as excinfo:
        embed.embed(["a"])
    assert excinfo.value.cap_unavailable is True
    assert embed_fake.calls == 0


@pytest.mark.asyncio
async def test_embedding_global_cap_and_pricing_reconcile(monkeypatch):
    monkeypatch.setattr(settings, "AI_USAGE_DAILY_MAX_CALLS", 1)
    monkeypatch.setattr(settings, "EMBEDDING_PRICE_PER_1K_TOKENS_USD", 0.5)
    async with shared_cap_factories(2) as (factory_a, factory_b):
        fake_a = FakeEmbed(usage={"prompt_tokens": 2000})
        embed_a = monitored_embedding(fake_a, cap_session_factory=factory_a)
        assert embed_a.embed(["hello"]) == [[0.1, 0.2]]
        row = await counter_row(factory_b)
        assert row["calls"] == 1
        assert row["tokens"] == 2000
        assert row["cost_micro_usd"] == 1_000_000  # $1.00 at $0.50/1k

        registry.reset()  # other replica: local counters empty
        fake_b = FakeEmbed(usage={"prompt_tokens": 2000})
        embed_b = monitored_embedding(fake_b, cap_session_factory=factory_b)
        with pytest.raises(AIUsageLimitError):
            embed_b.embed(["hello"])
        assert fake_b.calls == 0


@pytest.mark.asyncio
async def test_embedding_budget_block_releases_reservation(monkeypatch):
    monkeypatch.setattr(settings, "AI_USAGE_DAILY_MAX_CALLS", 1)
    async with shared_cap_factories(1) as (factory,):
        tracker = BudgetTracker(max_ai_calls=1, ai_calls_used=1)
        fake = FakeEmbed(usage={"prompt_tokens": 5})
        embed = monitored_embedding(fake, cap_session_factory=factory)
        with usage_context(role="embedding_test", budget_tracker=tracker):
            with pytest.raises(Exception):
                embed.embed(["a"])
        assert fake.calls == 0
        row = await counter_row(factory)
        assert row["calls"] == 0
        assert row["tokens"] == 0
        registry.reset()
        assert embed.embed(["a"]) == [[0.1, 0.2]]
        assert (await counter_row(factory))["calls"] == 1


@pytest.mark.asyncio
async def test_reservation_settle_is_idempotent(monkeypatch):
    monkeypatch.setattr(settings, "AI_USAGE_DAILY_MAX_CALLS", 5)
    async with shared_cap_factories(1) as (factory,):
        reservation = await reserve_daily_cap(
            est_tokens=100, est_cost_usd=0.01, session_factory=factory
        )
        assert reservation is not None
        await reservation.settle_async(actual_tokens=40, actual_cost_usd=0.004)
        await reservation.settle_async(actual_tokens=40, actual_cost_usd=0.004)
        await reservation.release_async()  # after settle: no-op
        row = await counter_row(factory)
        assert row["calls"] == 1
        assert row["tokens"] == 40
        assert row["cost_micro_usd"] == 4000
        assert row["day"] == reservation.day


@pytest.mark.asyncio
async def test_cancellation_leaves_reservation_charged(monkeypatch):
    monkeypatch.setattr(settings, "AI_USAGE_DAILY_MAX_CALLS", 5)
    async with shared_cap_factories(1) as (factory,):
        fake = FakeProvider(delay=60.0)
        provider = monitored(fake, cap_session_factory=factory)
        task = asyncio.create_task(
            provider.generate(prompt="x" * 10, model="fake-1", max_tokens=10)
        )
        await asyncio.wait_for(fake.started.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        row = await counter_row(factory)
        # Estimate (10 bytes + 64 overhead + 10 max_tokens) stays
        # charged: dispatch/billing outcome is unknown.
        assert row["calls"] == 1
        assert row["tokens"] == 84


def test_daily_counter_migration_upgrade_downgrade():
    path = (
        Path(__file__).parent.parent
        / "alembic" / "versions"
        / "2026_12_05_1900-a7d3e91c4b02_ai_usage_daily_counters.py"
    )
    spec = importlib.util.spec_from_file_location("cap_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "d8e2f4a61b90"

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    engine = create_engine("sqlite:///:memory:")
    with engine.connect() as conn:
        context = MigrationContext.configure(conn)
        with Operations.context(context):
            module.upgrade()
        inspector = inspect(conn)
        columns = {
            c["name"] for c in inspector.get_columns("ai_usage_daily_counters")
        }
        assert columns == {
            "day", "calls", "tokens", "cost_micro_usd",
            "created_at", "updated_at",
        }
        assert columns == set(AIUsageDailyCounter.__table__.columns.keys())
        checks = {
            c["name"]
            for c in inspector.get_check_constraints("ai_usage_daily_counters")
        }
        assert checks == {
            "ck_ai_usage_daily_calls_nonneg",
            "ck_ai_usage_daily_tokens_nonneg",
            "ck_ai_usage_daily_cost_nonneg",
        }
        with Operations.context(context):
            module.downgrade()
        assert "ai_usage_daily_counters" not in inspect(conn).get_table_names()
    engine.dispose()
