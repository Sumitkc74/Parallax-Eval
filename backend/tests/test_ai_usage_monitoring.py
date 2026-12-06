"""AI usage ledger: every path recorded once, persisted, aggregated."""
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import settings
from app.models.ai_usage import AIUsageEvent
from app.services.ai_budget import BudgetTracker, BudgetedProvider
from app.services.ai_usage import (
    AIUsageLimitError,
    UsageRecorder,
    fetch_usage_summary,
    monitored,
    monitored_embedding,
    registry,
    summarize_events,
    usage_context,
)
from app.services.llm_gateway import LLMResponse, MockLLMProvider, ProviderQuotaError


@pytest.fixture(autouse=True)
def _reset_registry():
    registry.reset()
    yield
    registry.reset()


class FakeProvider:
    def __init__(self, fail=None):
        self.calls = 0
        self.fail = fail

    async def generate(self, prompt, model=None, temperature=0.0,
                       max_tokens=512, system_prompt=None):
        self.calls += 1
        if self.fail:
            raise self.fail
        return LLMResponse(
            text="ok", prompt_tokens=10, completion_tokens=5, latency_ms=7,
            model=model or "fake-1", cost_usd=0.001, attempts=2,
            provider="custom",
        )


@pytest.mark.asyncio
async def test_monitored_generate_records_once_with_role_and_retries(test_db):
    recorder = UsageRecorder()
    provider = monitored(FakeProvider())
    with usage_context(role="judge", recorder=recorder):
        await provider.generate(prompt="secret prompt text", model="fake-1")
    events = recorder.pending_events()
    assert len(events) == 1
    event = events[0]
    assert event["role"] == "judge"
    assert event["provider"] == "custom"
    assert event["attempts"] == 2
    assert event["total_tokens"] == 15
    # Privacy: no prompt text anywhere in the event.
    assert "secret prompt" not in str(event)
    summary = summarize_events(events)
    assert summary["calls"] == 1
    assert summary["retries"] == 1
    assert summary["by_role"]["judge"]["calls"] == 1
    # Flush is idempotent (retried flush does not double-count).
    assert await recorder.flush(session=test_db) == 1
    recorder.add(event)
    assert await recorder.flush(session=test_db) == 1
    rows = (await test_db.execute(select(AIUsageEvent))).scalars().all()
    assert len(rows) == 1
    persisted = await fetch_usage_summary(test_db)
    assert persisted["calls"] == 1
    assert persisted["cost_usd"] == 0.001


@pytest.mark.asyncio
async def test_budgeted_monitored_not_double_recorded(test_db):
    recorder = UsageRecorder(experiment_id=None)
    tracker = BudgetTracker(max_ai_calls=5)
    provider = monitored(BudgetedProvider(FakeProvider(), tracker))
    with usage_context(role="target", recorder=recorder, budget_tracker=tracker):
        await provider.generate(prompt="x", model="fake-1")
    assert tracker.ai_calls_used == 1
    assert len(recorder.pending_events()) == 1


@pytest.mark.asyncio
async def test_quota_and_budget_blocked_recorded(test_db):
    recorder = UsageRecorder()
    quota = ProviderQuotaError("429 quota", attempts=1, model="fake-1")
    provider = monitored(FakeProvider(fail=quota))
    with usage_context(role="target", recorder=recorder):
        with pytest.raises(ProviderQuotaError):
            await provider.generate(prompt="x", model="fake-1")
    assert recorder.pending_events()[0]["status"] == "quota"

    tracker = BudgetTracker(max_ai_calls=0 + 1, ai_calls_used=1)
    provider = monitored(BudgetedProvider(FakeProvider(), tracker))
    with usage_context(role="target", recorder=recorder, budget_tracker=tracker):
        with pytest.raises(Exception):
            await provider.generate(prompt="x", model="fake-1")
    blocked = recorder.pending_events()[-1]
    assert blocked["status"] == "budget_blocked"
    assert blocked["attempts"] == 0
    summary = summarize_events(recorder.pending_events())
    assert summary["calls"] == 1  # only the dispatched quota call
    assert summary["blocked_calls"] == 1
    assert summary["quota_errors"] == 1


def test_embedding_monitored_counts_budget_and_inputs():
    class FakeEmbed:
        model = "embed-1"

        def embed_with_usage(self, texts):
            return [[0.1, 0.2]] * len(texts), {"prompt_tokens": 42}

    recorder = UsageRecorder()
    tracker = BudgetTracker(max_ai_calls=10)
    provider = monitored_embedding(FakeEmbed())
    with usage_context(
        role="embedding_semantic_guardrail",
        recorder=recorder, budget_tracker=tracker,
    ):
        vectors = provider.embed(["a", "b", "c"])
    assert len(vectors) == 3
    assert tracker.ai_calls_used == 1
    event = recorder.pending_events()[0]
    assert event["operation"] == "embedding"
    assert event["input_count"] == 3
    assert event["prompt_tokens"] == 42
    assert event["usage_estimated"] is False


@pytest.mark.asyncio
async def test_daily_cap_blocks_before_dispatch(monkeypatch, test_db):
    # Daily caps are DB-backed/global: the counter table must exist.
    fake = FakeProvider()
    provider = monitored(fake)
    monkeypatch.setattr(settings, "AI_USAGE_DAILY_MAX_CALLS", 1)
    with usage_context(role="target"):
        await provider.generate(prompt="x", model="fake-1")
        with pytest.raises(AIUsageLimitError):
            await provider.generate(prompt="x", model="fake-1")
    assert fake.calls == 1


@pytest.mark.asyncio
async def test_standalone_endpoints_record_and_return_usage(client: AsyncClient):
    resp = await client.post("/api/v1/evaluations/evaluate-single", json={
        "prompt_text": "hello", "target_response": "hi there",
        "judge_model": "mock-model", "critic_mode": "always",
    })
    assert resp.status_code == 200, resp.text
    usage = resp.json()["ai_usage"]
    assert usage["calls"] == 2  # judge + critic
    assert set(usage["by_role"]) == {"judge", "critic"}

    resp = await client.post("/api/v1/behaviors/translate", json={
        "text": "write a poem",
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["ai_usage"]["by_role"]["translate"]["calls"] == 1

    resp = await client.get("/api/v1/metrics")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ai_usage"]["calls"] >= 3
    assert "ai_usage_alerts" in body

    resp = await client.get("/api/v1/metrics/prometheus")
    assert resp.status_code == 200
    assert "parallax_ai_calls_total" in resp.text
    assert 'role="judge"' in resp.text


@pytest.mark.asyncio
async def test_experiment_usage_persisted_and_exposed(client: AsyncClient):
    resp = await client.post("/api/v1/experiments", json={
        "name": "usage-test", "target_model": "mock-model",
        "judge_model": "mock-model", "languages": ["en"],
        "prompt_types": ["benign"], "critic_mode": "never",
    })
    assert resp.status_code == 201, resp.text
    exp_id = resp.json()["id"]
    # Background task runs inline under ASGITransport in tests; poll once.
    detail = await client.get(f"/api/v1/experiments/{exp_id}")
    assert detail.status_code == 200
    usage = detail.json()["ai_usage"]
    if detail.json()["status"] in ("COMPLETED", "PARTIAL"):
        assert usage["calls"] > 0
        assert "target" in usage["by_role"]
        assert "judge" in usage["by_role"]
