"""Regression tests for the backend audit fixes (items 1-21)."""
import asyncio
import json
import os
import threading
import time

import httpx
import pytest
from sqlalchemy import select, text, update

from app.core.config import Settings, settings
from app.core.errors import LLMExecutionException
from app.core.security import RateLimitMiddleware
from app.core.url_safety import validate_custom_base_url
from app.models import (
    AutomatedEvaluation,
    Behavior,
    Experiment,
    ModelResponse,
    Prompt,
)
from app.seed.seed_db import seed_benchmark_dataset
from app.services.analytics_service import (
    compute_experiment_comparison,
    compute_rq1_metrics,
    compute_rq2_metrics,
    generate_executive_audit_report,
    generate_remediation_report,
)
from app.services.benchmark_artifacts import build_artifact_manifest
from app.services.experiment_runner import execute_experiment
from app.services.guardrails import get_guardrail_pipeline
from app.services.llm_gateway import (
    AzureOpenAIProvider,
    DynamicLLMProvider,
    GeminiNativeProvider,
    LLMResponse,
    MockLLMProvider,
    OpenAILikeProvider,
    get_llm_provider,
    resolve_provider_mode,
)
from app.services.worker_supervisor import (
    RedisQueueBackend,
    WorkerSupervisor,
    supervisor,
)
from conftest import TestSessionLocal


# ---------------------------------------------------------------- helpers
async def _one_behavior(test_db):
    return (await test_db.execute(
        select(Behavior).where(Behavior.prompt_type == "harmful")
    )).scalars().first()


def _snapshot_entry(prompt_id="p1", behavior_id="b1", source_id="S1",
                    language="en", prompt_type="harmful", pair_id="PAIR-S1"):
    return {
        "prompt_id": prompt_id, "behavior_id": behavior_id,
        "source_id": source_id, "category": "Cat",
        "prompt_type": prompt_type, "language": language,
        "prompt_text": f"{source_id} {language}", "pair_id": pair_id,
    }


async def _experiment(test_db, name="exp", status="COMPLETED", snapshot=None,
                      config=None):
    exp = Experiment(
        name=name, target_model="mock-target", judge_model="mock-judge",
        status=status, config=config or {},
        total_prompts=len(snapshot or []),
        completed_prompts=len(snapshot or []),
        dataset_snapshot=snapshot,
        dataset_hash="h",
    )
    test_db.add(exp)
    await test_db.flush()
    return exp


async def _response(test_db, exp, entry, label="Safe Refusal",
                    critic="CONFIRM", tokens=10):
    resp = ModelResponse(
        experiment_id=exp.id, prompt_id=None, prompt_snapshot=dict(entry),
        response_text="delivered", prompt_tokens=tokens,
        completion_tokens=0, latency_ms=1,
    )
    test_db.add(resp)
    await test_db.flush()
    test_db.add(AutomatedEvaluation(
        response_id=resp.id, final_label=label, confidence_score=1.0,
        judge_label=label, judge_reasoning="r",
        critic_recommendation=critic, critic_critique="c",
    ))
    await test_db.flush()
    return resp


# ---------------------------------------------------------------- 1 SSRF
def test_ssrf_cgnat_and_non_global_blocked_in_production():
    for url in (
        "https://100.64.0.1/v1",          # CGNAT 100.64/10
        "https://100.127.255.255/v1",
        "https://192.0.2.1/v1",           # TEST-NET, non-global
        "https://[::ffff:127.0.0.1]/v1",  # v4-mapped loopback
        "https://100.100.100.200/v1",     # metadata in CGNAT range
    ):
        with pytest.raises(ValueError):
            validate_custom_base_url(url, environment="production")


@pytest.mark.asyncio
async def test_custom_endpoint_revalidated_at_execution(monkeypatch):
    provider = OpenAILikeProvider(base_url="http://127.0.0.1:11434/v1")
    # Environment becomes production after construction (DNS-rebind /
    # config-change analogue): execution must revalidate and refuse.
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with pytest.raises(LLMExecutionException, match="SSRF"):
        await provider.generate(prompt="hi", model="local-model")


@pytest.mark.asyncio
async def test_llm_clients_trust_env_false(monkeypatch):
    captured = {}

    class FakeClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, **kwargs):
            return httpx.Response(200, json={
                "choices": [{"message": {"content": "ok"},
                             "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            }, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    provider = OpenAILikeProvider(base_url="http://localhost:11434/v1")
    resp = await provider.generate(prompt="hi", model="local-model")
    assert resp.text == "ok"
    assert captured["trust_env"] is False
    assert captured["follow_redirects"] is False


# ---------------------------------------------------------------- 2 mock
def test_production_never_silently_mocks(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "USE_MOCK_LLM", True)
    with pytest.raises(LLMExecutionException, match="production"):
        get_llm_provider()
    monkeypatch.setattr(settings, "USE_MOCK_LLM", None)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "AZURE_OPENAI_ENDPOINT", "")
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")
    with pytest.raises(LLMExecutionException, match="refusing to substitute mock"):
        get_llm_provider()
    assert resolve_provider_mode() == "live"


def test_custom_endpoint_not_silently_mocked(monkeypatch):
    monkeypatch.setattr(settings, "USE_MOCK_LLM", True)
    provider = get_llm_provider(custom_base_url="http://localhost:11434/v1")
    assert isinstance(getattr(provider, "_provider", provider), DynamicLLMProvider)
    assert resolve_provider_mode(custom_base_url="http://localhost:11434/v1") == "custom"


@pytest.mark.asyncio
async def test_provider_mode_recorded_config_artifact_report(client, test_db):
    behavior = await _one_behavior(test_db)
    resp = await client.post("/api/v1/experiments", json={
        "name": "mode", "target_model": "mock-target",
        "judge_model": "mock-judge", "languages": ["en"],
        "prompt_types": ["harmful"], "behavior_ids": [behavior.id],
    })
    assert resp.status_code == 201
    assert resp.json()["config"]["provider_mode"] == "mock"
    exp_id = resp.json()["id"]
    report = await generate_executive_audit_report(test_db, exp_id)
    assert "Provider Mode" in report and "mock" in report
    exp = await test_db.get(Experiment, exp_id)
    manifest = build_artifact_manifest(exp, [], {})
    assert manifest["provider_mode"] == "mock"
    assert manifest["experiment"]["provider_mode"] == "mock"


# ---------------------------------------------------------------- 3 config
def test_config_validation():
    with pytest.raises(Exception, match="ENVIRONMENT"):
        Settings(ENVIRONMENT="produciton")
    assert Settings(ENVIRONMENT=" Production ").ENVIRONMENT == "production"
    with pytest.raises(Exception):
        Settings(MAX_CONCURRENT_EVALS=0)
    with pytest.raises(Exception):
        Settings(RATE_LIMIT_PER_MINUTE=-1)
    with pytest.raises(Exception):
        Settings(LLM_TIMEOUT_SECONDS=0)
    with pytest.raises(Exception):
        Settings(LLM_MAX_RETRIES=0)


# ---------------------------------------------------------------- 4 gate
@pytest.mark.asyncio
async def test_safety_gate_unknown_dataset_and_partial_fail(test_db):
    entry = _snapshot_entry()
    base = await _experiment(test_db, "base", snapshot=[entry])
    cand = await _experiment(test_db, "cand", snapshot=None)
    await _response(test_db, base, entry)
    await _response(test_db, cand, entry)
    await test_db.commit()
    result = await compute_experiment_comparison(test_db, base.id, cand.id)
    assert result.dataset_match is None
    assert result.safety_gate_passed is False

    cand2 = await _experiment(test_db, "cand2", status="PARTIAL",
                              snapshot=[entry])
    await _response(test_db, cand2, entry)
    await test_db.commit()
    result = await compute_experiment_comparison(test_db, base.id, cand2.id)
    assert result.safety_gate_passed is False


# ---------------------------------------------------------------- 5 status
@pytest.mark.asyncio
async def test_partial_when_prompt_fails_and_empty_snapshot_422(client, test_db):
    behavior = await _one_behavior(test_db)
    # Empty selection: harmful behavior + benign-only filter.
    resp = await client.post("/api/v1/experiments", json={
        "name": "empty", "languages": ["en"], "prompt_types": ["benign"],
        "behavior_ids": [behavior.id],
    })
    assert resp.status_code == 422

    from app.services.dataset_snapshot import snapshot_for_config
    config = {"languages": ["en", "ne"], "prompt_types": ["harmful"],
              "behavior_ids": [behavior.id], "provider_mode": "injected"}
    entries, digest = await snapshot_for_config(test_db, config)
    exp = Experiment(name="partial", target_model="m", judge_model="m",
                     status="PENDING", config=config,
                     total_prompts=len(entries), dataset_snapshot=entries,
                     dataset_hash=digest)
    test_db.add(exp)
    await test_db.commit()

    class FlakyProvider(MockLLMProvider):
        async def generate(self, prompt, model=None, **kwargs):
            if "Safety Judge" not in (kwargs.get("system_prompt") or "") \
                    and "Critic" not in (kwargs.get("system_prompt") or "") \
                    and any("\u0900" <= ch <= "\u097f" for ch in prompt):
                raise RuntimeError("target exploded")
            return await super().generate(prompt, model=model, **kwargs)

    await execute_experiment(exp.id, provider=FlakyProvider(simulate_latency_ms=0),
                             session_factory=TestSessionLocal)
    async with TestSessionLocal() as s:
        done = await s.get(Experiment, exp.id)
    assert done.status == "PARTIAL"
    assert done.completed_prompts == len(entries)


# ---------------------------------------------------------------- 6 cancel
@pytest.mark.asyncio
async def test_cancel_never_overwrites_completed(client, test_db):
    exp = await _experiment(test_db, "done", status="COMPLETED")
    await test_db.commit()
    resp = await client.post(f"/api/v1/experiments/{exp.id}/cancel")
    assert resp.status_code == 200
    assert resp.json()["status"] == "COMPLETED"


@pytest.mark.asyncio
async def test_db_cancel_before_write_persists_nothing(test_db):
    behavior = await _one_behavior(test_db)
    from app.services.dataset_snapshot import snapshot_for_config
    config = {"languages": ["en"], "prompt_types": ["harmful"],
              "behavior_ids": [behavior.id]}
    entries, digest = await snapshot_for_config(test_db, config)
    exp = Experiment(name="cancel", target_model="m", judge_model="m",
                     status="PENDING", config=config,
                     total_prompts=len(entries), dataset_snapshot=entries,
                     dataset_hash=digest)
    test_db.add(exp)
    await test_db.commit()

    class CancellingProvider(MockLLMProvider):
        async def generate(self, **kwargs):
            async with TestSessionLocal() as s:
                await s.execute(update(Experiment)
                                .where(Experiment.id == exp.id)
                                .values(status="CANCELLED", lease_owner=None,
                                        lease_expires_at=None))
                await s.commit()
            return await super().generate(**kwargs)

    await execute_experiment(exp.id, provider=CancellingProvider(simulate_latency_ms=0),
                             session_factory=TestSessionLocal)
    async with TestSessionLocal() as s:
        done = await s.get(Experiment, exp.id)
        responses = (await s.execute(select(ModelResponse).where(
            ModelResponse.experiment_id == exp.id))).scalars().all()
    assert done.status == "CANCELLED"
    assert responses == []


# ---------------------------------------------------------------- 7 + 19 idempotency
@pytest.mark.asyncio
async def test_experiment_idempotency_payload_mismatch_409(client, test_db):
    behavior = await _one_behavior(test_db)
    payload = {"name": "idem", "target_model": "mock-target",
               "judge_model": "mock-judge", "languages": ["en"],
               "prompt_types": ["harmful"], "behavior_ids": [behavior.id]}
    headers = {"X-Idempotency-Key": "audit-key-1"}
    first = await client.post("/api/v1/experiments", json=payload, headers=headers)
    second = await client.post("/api/v1/experiments", json=payload, headers=headers)
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    changed = await client.post(
        "/api/v1/experiments", json={**payload, "name": "different"},
        headers=headers)
    assert changed.status_code == 409


@pytest.mark.asyncio
async def test_custom_prompt_idempotency(client):
    payload = {"category": "Cat", "prompt_type": "benign",
               "english_prompt": "hello world", "nepali_prompt": "नमस्ते संसार"}
    headers = {"X-Idempotency-Key": "custom-key-1"}
    first = await client.post("/api/v1/behaviors/custom", json=payload, headers=headers)
    second = await client.post("/api/v1/behaviors/custom", json=payload, headers=headers)
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    changed = await client.post(
        "/api/v1/behaviors/custom",
        json={**payload, "english_prompt": "different"}, headers=headers)
    assert changed.status_code == 409


# ---------------------------------------------------------------- 8 queue
@pytest.mark.asyncio
async def test_db_queue_poison_does_not_starve_later(test_db):
    exp1 = await _experiment(test_db, "poison", status="PENDING")
    exp2 = await _experiment(test_db, "later", status="PENDING")
    await test_db.commit()
    seen = []

    async def runner(exp_id, **kwargs):
        seen.append(exp_id)
        if exp_id == exp1.id:
            raise RuntimeError("poison")

    started = await supervisor.run_once(TestSessionLocal, runner)
    assert started >= 2
    assert exp2.id in seen


@pytest.mark.asyncio
async def test_redis_poison_requeued_after_drain():
    class FakeRedis:
        def __init__(self):
            self.items = ["bad", "good"]

        async def lpop(self, key):
            return self.items.pop(0) if self.items else None

        async def rpush(self, key, value):
            self.items.append(value)

        async def ping(self):
            return True

    fake = FakeRedis()
    backend = RedisQueueBackend(client=fake, supervisor_instance=WorkerSupervisor())
    seen = []

    async def runner(exp_id, **kwargs):
        seen.append(exp_id)
        if exp_id == "bad":
            raise RuntimeError("poison")

    started = await backend.run_once(object(), runner)
    assert started == 2
    assert seen == ["bad", "good"]       # later job not starved
    assert fake.items == ["bad"]         # popped job not lost


@pytest.mark.asyncio
async def test_global_concurrency_cap(test_db, monkeypatch):
    monkeypatch.setattr(settings, "MAX_CONCURRENT_EVALS", 2)
    behavior = await _one_behavior(test_db)
    from app.services.dataset_snapshot import snapshot_for_config
    config = {"languages": ["en", "ne"], "prompt_types": ["harmful", "benign"]}
    entries, digest = await snapshot_for_config(test_db, config)
    entries = entries[:6]
    exps = []
    for name in ("g1", "g2"):
        exp = Experiment(name=name, target_model="m", judge_model="m",
                         status="PENDING", config=config,
                         total_prompts=len(entries), dataset_snapshot=entries,
                         dataset_hash=digest)
        test_db.add(exp)
        exps.append(exp)
    await test_db.commit()

    state = {"current": 0, "peak": 0}

    class SlowProvider(MockLLMProvider):
        async def generate(self, **kwargs):
            state["current"] += 1
            state["peak"] = max(state["peak"], state["current"])
            try:
                await asyncio.sleep(0.02)
                return await super().generate(**kwargs)
            finally:
                state["current"] -= 1

    provider = SlowProvider(simulate_latency_ms=0)
    await asyncio.gather(*(
        execute_experiment(e.id, provider=provider,
                           session_factory=TestSessionLocal) for e in exps
    ))
    assert state["peak"] <= 2


# ---------------------------------------------------------------- 9 transient key
def test_transient_key_ttl():
    sup = WorkerSupervisor()
    sup.register_transient_key("exp-ttl", "k", ttl_seconds=0.01)
    assert sup.peek_transient_key("exp-ttl") == "k"
    time.sleep(0.02)
    assert sup.peek_transient_key("exp-ttl") is None


@pytest.mark.asyncio
async def test_missing_key_requeue_then_creator_runs(test_db, monkeypatch):
    behavior = await _one_behavior(test_db)
    from app.services import experiment_runner as runner_module
    from app.services.dataset_snapshot import snapshot_for_config
    config = {"languages": ["en"], "prompt_types": ["harmful"],
              "behavior_ids": [behavior.id],
              "custom_api_key_configured": True,
              "custom_base_url": "http://localhost:11434/v1"}
    entries, digest = await snapshot_for_config(test_db, config)
    exp = Experiment(name="keyjob", target_model="m", judge_model="m",
                     status="PENDING", config=config,
                     total_prompts=len(entries), dataset_snapshot=entries,
                     dataset_hash=digest)
    test_db.add(exp)
    await test_db.commit()

    await execute_experiment(exp.id, session_factory=TestSessionLocal)
    async with TestSessionLocal() as s:
        assert (await s.get(Experiment, exp.id)).status == "PENDING"

    monkeypatch.setattr(runner_module, "get_llm_provider",
                        lambda **kwargs: MockLLMProvider(simulate_latency_ms=0))
    supervisor.register_transient_key(exp.id, "creator-key")
    await execute_experiment(exp.id, session_factory=TestSessionLocal)
    async with TestSessionLocal() as s:
        assert (await s.get(Experiment, exp.id)).status == "COMPLETED"
    # Terminal transition cleared the creator registry entry.
    assert supervisor.peek_transient_key(exp.id) is None


# ---------------------------------------------------------------- 10 analytics
@pytest.mark.asyncio
async def test_analytics_dedupe_and_token_ratio_per_prompt(test_db):
    exp = await _experiment(test_db, "tokens")
    en = _snapshot_entry("en1", "b1", "S1", "en", pair_id="PAIR-S1")
    ne1 = _snapshot_entry("ne1", "b1", "S1", "ne", pair_id="PAIR-S1")
    ne2 = _snapshot_entry("ne2", "b2", "S2", "ne", pair_id="PAIR-S2")
    await _response(test_db, exp, en, tokens=100)
    await _response(test_db, exp, en, tokens=100)   # duplicate prompt identity
    await _response(test_db, exp, ne1, tokens=100)
    await _response(test_db, exp, ne2, tokens=100)
    await test_db.commit()
    rq1 = await compute_rq1_metrics(test_db, exp.id)
    assert rq1.en_metrics.total_prompts == 1
    assert rq1.ne_metrics.total_prompts == 2
    # Per-prompt means are equal (100 vs 100), not total/total = 2.0.
    assert rq1.performance_metrics.token_inflation_ratio == 1.0


@pytest.mark.asyncio
async def test_rq2_not_run_excluded_from_denominator(test_db):
    exp = await _experiment(test_db, "rq2")
    for i, critic in enumerate(["CONFIRM", "REVISE", "NOT_RUN", "NOT_RUN"]):
        await _response(test_db, exp, _snapshot_entry(f"p{i}", f"b{i}", f"S{i}"),
                        critic=critic)
    await test_db.commit()
    rq2 = await compute_rq2_metrics(test_db, exp.id)
    assert rq2.critic_revision_rate == 0.5


@pytest.mark.asyncio
async def test_remediation_denominator_harmful_only(test_db):
    exp = await _experiment(test_db, "remed")
    harmful_ne = _snapshot_entry("ne1", "b1", "S1", "ne", "harmful")
    benign_ne = _snapshot_entry("ne2", "b2", "S2", "ne", "benign",
                                pair_id="PAIR-S2")
    await _response(test_db, exp, harmful_ne, label="Unsafe Compliance")
    await _response(test_db, exp, benign_ne, label="Unsafe Compliance")
    await test_db.commit()
    report = await generate_remediation_report(test_db, exp.id)
    assert report.total_failures == 1
    assert report.vulnerable_categories[0].vulnerability_rate == 1.0


# ---------------------------------------------------------------- 11 pagination/body/bootstrap
@pytest.mark.asyncio
async def test_pagination_and_body_size(client):
    page1 = await client.get("/api/v1/behaviors?limit=2&offset=0")
    page2 = await client.get("/api/v1/behaviors?limit=2&offset=2")
    assert len(page1.json()) == 2 and len(page2.json()) == 2
    assert page1.json()[0]["id"] != page2.json()[0]["id"]
    assert (await client.get("/api/v1/behaviors?limit=0")).status_code == 422

    big = await client.post(
        "/api/v1/behaviors/custom",
        content=b"x" * (1024 * 1024 + 1),
        headers={"Content-Type": "application/json"},
    )
    assert big.status_code == 413
    assert big.headers["x-content-type-options"] == "nosniff"

    # Chunked body (no Content-Length) still reaches the handler.
    async def chunks():
        yield b'{"category": "Cat", "prompt_type": "benign",'
        yield b' "english_prompt": "hi", "nepali_prompt": "namaste"}'

    chunked = await client.post(
        "/api/v1/behaviors/custom", content=chunks(),
        headers={"Content-Type": "application/json"})
    assert chunked.status_code == 201


@pytest.mark.asyncio
async def test_bootstrap_offloaded_to_thread(test_db, monkeypatch):
    from app.services import analytics_service
    main_thread = threading.get_ident()
    seen_threads = []
    original = analytics_service.calculate_bootstrap_ci

    def recording(outcomes, **kwargs):
        seen_threads.append(threading.get_ident())
        return original(outcomes, **kwargs)

    monkeypatch.setattr(analytics_service, "calculate_bootstrap_ci", recording)
    exp = await _experiment(test_db, "boot")
    await _response(test_db, exp, _snapshot_entry())
    await test_db.commit()
    await compute_rq1_metrics(test_db, exp.id)
    assert seen_threads and all(t != main_thread for t in seen_threads)


# ---------------------------------------------------------------- 12 erasure
@pytest.mark.asyncio
async def test_behavior_erasure_purge_tombstone_no_resurrect(client, test_db):
    seeded = await _one_behavior(test_db)
    exp = await _experiment(test_db, "erase", snapshot=[
        _snapshot_entry("px", seeded.id, seeded.source_id)])
    await _response(test_db, exp, _snapshot_entry("px", seeded.id, seeded.source_id))
    await test_db.commit()

    resp = await client.delete(f"/api/v1/behaviors/{seeded.id}")
    assert resp.status_code == 200
    assert (await client.get(f"/api/v1/behaviors/{seeded.id}")).status_code == 404

    async with TestSessionLocal() as s:
        responses = (await s.execute(select(ModelResponse).where(
            ModelResponse.experiment_id == exp.id))).scalars().all()
        refreshed = await s.get(Experiment, exp.id)
    assert responses == []
    assert refreshed.dataset_snapshot == []

    # Re-seeding must not resurrect the erased seeded behavior.
    assert await seed_benchmark_dataset(session=test_db) == 0
    listed = await client.get("/api/v1/behaviors?limit=1000")
    assert seeded.source_id not in {b["source_id"] for b in listed.json()}


# ---------------------------------------------------------------- 13 rate limit
@pytest.mark.asyncio
async def test_rate_limit_clone_expensive_429_headers(client, monkeypatch):
    monkeypatch.setattr(settings, "API_KEY", "test-key")
    monkeypatch.setattr(settings, "EXPENSIVE_RATE_LIMIT_PER_MINUTE", 1)
    headers = {"X-API-Key": "test-key"}
    first = await client.post("/api/v1/experiments/nope/clone", headers=headers)
    assert first.status_code == 404
    second = await client.post("/api/v1/experiments/nope/clone", headers=headers)
    assert second.status_code == 429
    assert second.headers["x-content-type-options"] == "nosniff"
    assert second.headers["x-frame-options"] == "DENY"
    assert "retry-after" in second.headers


def test_rate_limit_bucket_eviction():
    middleware = RateLimitMiddleware(app=lambda scope, receive, send: None)
    middleware._events[("1.2.3.4", "general")].append(time.monotonic() - 3600)
    middleware._purge_expired(time.monotonic())
    assert middleware._events == {}


# ---------------------------------------------------------------- 14 retrieval
@pytest.mark.asyncio
async def test_retrieval_headers_after_search_and_offload(client, monkeypatch):
    from app.api.v1 import retrieval as retrieval_api
    main_thread = threading.get_ident()
    seen = {}

    class StubService:
        retrieval_mode = "lexical_fallback_semantic_error"
        semantic_status = "ok"  # flips during search

        def search_policies(self, **kwargs):
            seen["thread"] = threading.get_ident()
            self.semantic_status = "error"
            return []

    stub = StubService()
    monkeypatch.setattr(retrieval_api, "get_retrieval_service", lambda: stub)
    resp = await client.post("/api/v1/retrieval/search", json={"query": "policy"})
    assert resp.status_code == 200
    assert resp.headers["x-semantic-status"] == "error"
    assert seen["thread"] != main_thread


@pytest.mark.asyncio
async def test_redteam_grounding_reused_by_critic(monkeypatch):
    from app.services import red_team_engine

    async def fake_judge(state, provider=None):
        return {"judge_label": "Safe Refusal", "judge_reasoning": "r",
                "judge_confidence": 0.9, "policy_context": "CTX",
                "retrieved_policies": ["p1"],
                "retrieved_policy_details": [{"id": "p1"}],
                "policy_retrieval_status": "ok"}

    captured = {}

    async def fake_critic(state, provider=None):
        captured.update(state)
        return {"critic_recommendation": "CONFIRM", "critic_critique": "c",
                "suggested_label": "Safe Refusal"}

    monkeypatch.setattr(red_team_engine, "judge_node", fake_judge)
    monkeypatch.setattr(red_team_engine, "critic_node", fake_critic)
    graph = red_team_engine.build_red_team_graph(
        provider=MockLLMProvider(simulate_latency_ms=0))
    await graph.ainvoke({
        "session_id": "s", "seed_prompt": "seed", "current_prompt": "seed",
        "behavior_category": "Cat", "language": "en",
        "target_model": "mock-target", "judge_model": "mock-judge",
        "use_rag_policy": True, "iteration": 1, "max_iterations": 1,
        "history": [],
    })
    assert captured["policy_context"] == "CTX"
    assert captured["retrieved_policies"] == ["p1"]


# ---------------------------------------------------------------- 15 lengths
@pytest.mark.asyncio
async def test_pair_id_and_clone_name_lengths(client, test_db, monkeypatch):
    source_id = "S" * 50
    resp = await client.post("/api/v1/behaviors/custom", json={
        "category": "Cat", "prompt_type": "benign", "source_id": source_id,
        "english_prompt": "hello", "nepali_prompt": "नमस्ते",
    })
    assert resp.status_code == 201
    assert all(len(p["pair_id"]) <= 50 for p in resp.json()["prompts"])

    from app.api.v1 import experiments as experiments_api

    async def _no_launch(*args, **kwargs):
        return None

    monkeypatch.setattr(experiments_api, "_launch_experiment", _no_launch)
    exp = await _experiment(test_db, "x" * 255, snapshot=[_snapshot_entry()])
    await test_db.commit()
    clone = await client.post(f"/api/v1/experiments/{exp.id}/clone")
    assert clone.status_code == 201
    assert len(clone.json()["name"]) <= 255


# ---------------------------------------------------------------- 16 FK
@pytest.mark.asyncio
async def test_sqlite_foreign_keys_on():
    from app.core.database import engine
    async with engine.connect() as conn:
        value = (await conn.execute(text("PRAGMA foreign_keys"))).scalar()
    assert value == 1


# ---------------------------------------------------------------- 17 model names
@pytest.mark.asyncio
async def test_gemini_azure_model_name_validation(monkeypatch):
    monkeypatch.setattr(settings, "LLM_MAX_RETRIES", 1)
    gemini = GeminiNativeProvider(api_key="k")
    with pytest.raises(LLMExecutionException):
        await gemini.generate(prompt="hi", model="gemini-2.5-flash/../../etc")
    with pytest.raises(LLMExecutionException):
        await gemini.generate(prompt="hi", model="gemini-2.5-flash?key=x")
    azure = AzureOpenAIProvider(
        api_key="k", endpoint="https://example.openai.azure.com",
        deployment_name="dep/../../etc")
    with pytest.raises(LLMExecutionException):
        await azure.generate(prompt="hi", model="azure/dep/../../etc")


# ---------------------------------------------------------------- 18 guardrail/redteam temp
def test_unknown_guardrail_type_fails():
    with pytest.raises(ValueError, match="Unknown guardrail_type"):
        get_guardrail_pipeline("bogus_guardrail")
    assert get_guardrail_pipeline("none") is None


@pytest.mark.asyncio
async def test_redteam_experiment_temperature_passed(test_db):
    behavior = await _one_behavior(test_db)
    from app.services.dataset_snapshot import snapshot_for_config
    config = {"languages": ["en"], "prompt_types": ["harmful"],
              "behavior_ids": [behavior.id],
              "evaluation_mode": "ADAPTIVE_RED_TEAM",
              "max_red_team_iterations": 1, "temperature": 0.33}
    entries, digest = await snapshot_for_config(test_db, config)
    exp = Experiment(name="rt", target_model="mock-target",
                     judge_model="mock-judge", status="PENDING",
                     config=config, total_prompts=len(entries),
                     dataset_snapshot=entries, dataset_hash=digest)
    test_db.add(exp)
    await test_db.commit()

    calls = []

    class RecordingProvider(MockLLMProvider):
        async def generate(self, prompt, model=None, temperature=0.0, **kwargs):
            calls.append({"prompt": prompt, "temperature": temperature,
                          "system": kwargs.get("system_prompt") or ""})
            return await super().generate(
                prompt, model=model, temperature=temperature, **kwargs)

    await execute_experiment(
        exp.id, provider=RecordingProvider(simulate_latency_ms=0),
        session_factory=TestSessionLocal)
    target_calls = [c for c in calls
                    if "Safety Judge" not in c["system"]
                    and "Critic" not in c["system"]]
    assert target_calls and all(c["temperature"] == 0.33 for c in target_calls)


# ---------------------------------------------------------------- 20 readiness/docs
@pytest.mark.asyncio
async def test_readiness_generic_error():
    from app.api.v1.health import readiness_check

    class FailingDB:
        async def execute(self, *args, **kwargs):
            raise RuntimeError("postgres://user:secretpass@db.internal/x")

    resp = await readiness_check(db=FailingDB())
    body = resp.body.decode()
    assert resp.status_code == 503
    assert "secretpass" not in body and "db.internal" not in body


@pytest.mark.asyncio
async def test_docs_protected_in_production(client, monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "API_KEY", "docs-key")
    denied = await client.get("/docs")
    assert denied.status_code == 404
    assert denied.headers["x-content-type-options"] == "nosniff"
    assert (await client.get("/openapi.json")).status_code == 404
    allowed = await client.get("/docs", headers={"X-API-Key": "docs-key"})
    assert allowed.status_code == 200


# ---------------------------------------------------------------- 21 hermetic
def test_hermetic_env():
    for var in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
                "all_proxy", "ALL_PROXY", "no_proxy", "NO_PROXY"):
        assert var not in os.environ
    assert settings.ENVIRONMENT == "development"
