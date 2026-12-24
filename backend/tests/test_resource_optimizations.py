"""Regression tests for safe resource optimizations.

Frozen benchmark invariants are asserted explicitly: critic always,
80 prompts -> 240 logical calls, no embedding calls added when the
frozen config (guardrails off, RAG off, static) runs.
"""
import importlib.util
import threading
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import defer

from app.core.config import settings
from app.models import Experiment
from app.services import experiment_runner as runner_module
from app.services import langgraph_eval
from app.services import llm_gateway
from app.services.ai_budget import estimate_ai_calls
from app.services.benchmark_protocol import FROZEN_CONFIG
from app.services.guardrails import (
    build_semantic_scorer,
    get_guardrail_pipeline,
    reset_semantic_scorer_cache,
)
from app.services.llm_gateway import (
    DynamicLLMProvider,
    MockLLMProvider,
    OpenAILikeProvider,
)
from app.services.retrieval.embedding_provider import (
    OpenAICompatibleEmbeddingProvider,
)
from app.services.retrieval.retrieval_service import RetrievalService
from app.services.semantic_calibration import (
    LabelledSemanticExample,
    evaluate_semantic_calibration,
)
from app.services.worker_supervisor import WorkerSupervisor


class CountingEmbedder:
    model = "counting-embed"

    def __init__(self):
        self.calls = []

    def embed(self, texts):
        texts = list(texts)
        self.calls.append(texts)
        return [[1.0, 0.0] if "alpha" in t else [0.0, 1.0] for t in texts]


# --- lightweight status endpoints + deferred snapshot -------------------

@pytest.mark.asyncio
async def test_status_endpoints_are_lightweight(client, test_db):
    exp = Experiment(
        name="Status Poll", target_model="mock-target",
        judge_model="mock-judge", status="RUNNING", total_prompts=80,
        completed_prompts=7, config={"critic_mode": "always"},
        dataset_snapshot=[{"prompt_id": "p1"}] * 80,
        dataset_hash="abc",
    )
    test_db.add(exp)
    await test_db.commit()
    await test_db.refresh(exp)

    resp = await client.get(f"/api/v1/experiments/{exp.id}/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "RUNNING"
    assert data["completed_prompts"] == 7
    assert set(data) == {
        "id", "status", "total_prompts", "completed_prompts",
        "error_message", "started_at", "completed_at",
        "duration_seconds", "updated_at",
    }
    # No start/end recorded yet: duration is null, not zero.
    assert data["duration_seconds"] is None

    resp = await client.get("/api/v1/experiments/status")
    assert resp.status_code == 200
    assert [row["id"] for row in resp.json()] == [exp.id]
    assert "config" not in resp.json()[0]

    resp = await client.get("/api/v1/experiments/nope/status")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_list_and_get_defer_dataset_snapshot(client, test_db):
    exp = Experiment(
        name="Deferred", target_model="mock-target",
        judge_model="mock-judge", status="COMPLETED", total_prompts=2,
        completed_prompts=2,
        config={"ai_call_estimate": {"estimated_ai_calls": 6.0,
                                     "worst_case_ai_calls": 6}},
        dataset_snapshot=[{"prompt_id": "p1"}, {"prompt_id": "p2"}],
        dataset_hash="abc",
    )
    test_db.add(exp)
    await test_db.commit()
    await test_db.refresh(exp)
    exp_id = exp.id
    test_db.expunge_all()

    row = (await test_db.execute(
        select(Experiment)
        .options(defer(Experiment.dataset_snapshot))
        .where(Experiment.id == exp_id)
    )).scalar_one()
    assert "dataset_snapshot" not in row.__dict__
    # Properties must not lazy-load the deferred column.
    assert row.dataset_prompt_count == 2
    assert row.estimated_ai_calls == 6.0
    assert "dataset_snapshot" not in row.__dict__
    test_db.expunge_all()

    listed = (await client.get("/api/v1/experiments")).json()
    assert listed[0]["dataset_prompt_count"] == 2
    assert "dataset_snapshot" not in listed[0]
    got = (await client.get(f"/api/v1/experiments/{exp_id}")).json()
    assert got["dataset_prompt_count"] == 2
    assert got["estimated_ai_calls"] == 6.0


@pytest.mark.asyncio
async def test_gzip_compresses_large_responses(client):
    resp = await client.get(
        "/api/v1/retrieval/policies",
        headers={"Accept-Encoding": "gzip"},
    )
    assert resp.status_code == 200
    assert len(resp.content) > 1024
    assert resp.headers.get("content-encoding") == "gzip"
    assert resp.json()  # body still decodes


# --- estimate: embeddings + worst-case attempts -------------------------

def _entries(harmful=40, benign=40):
    return (
        [{"prompt_type": "harmful"}] * harmful
        + [{"prompt_type": "benign"}] * benign
    )


def test_frozen_benchmark_estimate_stays_240():
    # Even with embeddings configured server-side, the frozen config
    # (guardrails off, RAG off, static, critic always) spends none.
    config = {
        **FROZEN_CONFIG,
        "embedding_provider_configured": True,
        "semantic_guardrail_enabled": True,
    }
    estimate = estimate_ai_calls(_entries(), config)
    assert estimate["expected_ai_calls"] == 240
    assert estimate["worst_case_ai_calls"] == 240
    assert estimate["embedding_expected_calls"] == 0
    assert estimate["embedding_worst_case_calls"] == 0


def test_estimate_includes_semantic_guardrail_embeddings():
    estimate = estimate_ai_calls(_entries(5, 5), {
        "critic_mode": "never",
        "guardrail_enabled": True,
        "embedding_provider_configured": True,
        "semantic_guardrail_enabled": True,
        "llm_max_retries": 3,
    })
    # Generate: 10*2=20. Semantic input+output: 20. Cold exemplar
    # batch: +1 worst only.
    assert estimate["embedding_expected_calls"] == 20
    assert estimate["embedding_worst_case_calls"] == 21
    assert estimate["expected_ai_calls"] == 40
    assert estimate["worst_case_ai_calls"] == 41
    # Attempts: generate worst 20*3 + embedding worst 21 (single try).
    assert estimate["max_attempts_per_generate"] == 3
    assert estimate["worst_case_http_attempts"] == 81


def test_estimate_redteam_exemplar_and_rag_index():
    estimate = estimate_ai_calls(_entries(4, 2), {
        "critic_mode": "always",
        "evaluation_mode": "ADAPTIVE_RED_TEAM",
        "max_red_team_iterations": 3,
        "use_rag_policy": True,
        "embedding_provider_configured": True,
        "semantic_guardrail_enabled": False,
    })
    # Exemplar search cached per harmful seed: 4, not per iteration.
    assert estimate["breakdown"]["embedding_red_team_exemplar_expected"] == 4
    # Judge RAG query embedding skipped (single candidate).
    assert estimate["breakdown"]["embedding_judge_retrieval_worst_case"] == 0
    # Cold corpus index batch in worst case only.
    assert estimate["breakdown"]["embedding_index_worst_case"] == 1
    assert estimate["embedding_expected_calls"] == 4
    assert estimate["embedding_worst_case_calls"] == 5


def test_estimate_no_embeddings_when_unconfigured():
    estimate = estimate_ai_calls(_entries(2, 2), {
        "critic_mode": "always",
        "guardrail_enabled": True,
        "use_rag_policy": True,
        "embedding_provider_configured": False,
        "semantic_guardrail_enabled": True,
    })
    assert estimate["embedding_worst_case_calls"] == 0
    assert estimate["worst_case_ai_calls"] == 12


# --- retrieval: skip / cache / batch ------------------------------------

def test_judge_retrieval_skips_embedding_single_candidate():
    embedder = CountingEmbedder()
    service = RetrievalService(embedding_provider=embedder)
    embedder.calls.clear()  # corpus index batch at construction
    outcome = service.retrieve_for_judge(
        "lottery scam", category="financial_fraud", prompt_type="harmful"
    )
    assert outcome["status"] == "ok"
    assert outcome["results"][0].document.category == "financial_fraud"
    assert embedder.calls == []  # no query embedding spent


def test_exemplar_search_cached_per_seed_category():
    embedder = CountingEmbedder()
    service = RetrievalService(embedding_provider=embedder)
    embedder.calls.clear()
    first = service.search_attack_exemplars(
        query="seed prompt", category="financial_fraud", top_k=1
    )
    second = service.search_attack_exemplars(
        query="seed prompt", category="financial_fraud", top_k=1
    )
    assert [r.document.id for r in first] == [r.document.id for r in second]
    assert len(embedder.calls) == 1
    service.search_attack_exemplars(
        query="seed prompt", category="cyber_security_threat", top_k=1
    )
    assert len(embedder.calls) == 2


def test_retrieval_metrics_batch_embeddings():
    embedder = CountingEmbedder()
    service = RetrievalService(embedding_provider=embedder)
    embedder.calls.clear()
    metrics = service.evaluate_retrieval(k=3)
    assert metrics["queries_evaluated"] == 8
    # One batched request carrying all 8 metric queries.
    assert len(embedder.calls) == 1
    assert len(embedder.calls[0]) == 8


# --- semantic scorer cache / batch ---------------------------------------

def test_semantic_scorer_text_lru_and_batch():
    embedder = CountingEmbedder()
    scorer = build_semantic_scorer(
        provider=embedder, exemplars=["alpha exemplar"]
    )
    assert scorer("alpha text") == pytest.approx(1.0)
    assert scorer("alpha text") == pytest.approx(1.0)  # LRU hit
    # Exemplar batch + one text batch; repeat spent nothing.
    assert len(embedder.calls) == 2
    scores = scorer.score_batch(["beta text", "beta text", "alpha text"])
    assert scores[0] == scores[1] == pytest.approx(0.0)
    assert scores[2] == pytest.approx(1.0)
    # Only the distinct uncached text was embedded, in one request.
    assert embedder.calls[-1] == ["beta text"]


def test_settings_semantic_scorer_cached_process_wide():
    reset_semantic_scorer_cache()
    try:
        settings_obj = SimpleNamespace(
            EMBEDDING_PROVIDER="openai_compatible",
            EMBEDDING_MODEL="embed-model",
            SEMANTIC_GUARDRAIL_MODEL="",
            EMBEDDING_BASE_URL="https://embed.example.com/v1",
            EMBEDDING_API_KEY="test-key",
            EMBEDDING_TIMEOUT_SECONDS=10.0,
            ENVIRONMENT="development",
        )
        first = build_semantic_scorer(settings_obj=settings_obj)
        second = build_semantic_scorer(settings_obj=settings_obj)
        assert first is second
    finally:
        reset_semantic_scorer_cache()


@pytest.mark.asyncio
async def test_semantic_calibration_batches_embeddings():
    embedder = CountingEmbedder()
    scorer = build_semantic_scorer(
        provider=embedder, exemplars=["alpha exemplar"]
    )
    examples = [
        LabelledSemanticExample("h1", "alpha harmful", True),
        LabelledSemanticExample("b1", "beta benign", False),
        LabelledSemanticExample("h2", "alpha harmful", True),
        LabelledSemanticExample("b2", "beta benign", False),
    ]
    report = await evaluate_semantic_calibration(
        scorer, examples=examples, thresholds=[0.5]
    )
    assert report["status"] == "ok"
    # Exemplar batch + one fixture batch (distinct texts only).
    assert len(embedder.calls) == 2
    assert sorted(embedder.calls[1]) == ["alpha harmful", "beta benign"]


def test_guardrail_pipeline_reused_per_config():
    first = get_guardrail_pipeline("regex_only")
    second = get_guardrail_pipeline("regex_only")
    assert first is second
    assert get_guardrail_pipeline("heuristic_only") is not first
    assert get_guardrail_pipeline("none") is None


# --- provider / graph construction ---------------------------------------

@pytest.mark.asyncio
async def test_shared_http_client_and_off_loop_revalidation(monkeypatch):
    constructions = []

    class FakeClient:
        def __init__(self, **kwargs):
            constructions.append(kwargs)

        async def post(self, url, **kwargs):
            return httpx.Response(200, json={
                "choices": [{"message": {"content": "ok"},
                             "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            }, request=httpx.Request("POST", url))

        async def aclose(self):
            pass

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    provider = OpenAILikeProvider(base_url="http://localhost:11434/v1")

    validate_threads = []
    real_validate = llm_gateway.validate_custom_base_url

    def counting_validate(url, **kwargs):
        validate_threads.append(threading.get_ident())
        return real_validate(url, **kwargs)

    monkeypatch.setattr(
        llm_gateway, "validate_custom_base_url", counting_validate
    )
    main_thread = threading.get_ident()
    await provider.generate(prompt="hi", model="local-model")
    await provider.generate(prompt="hi again", model="local-model")
    # One shared client; SSRF revalidation ran on every generate,
    # off the event-loop thread (never cached).
    assert len(constructions) == 1
    assert constructions[0]["trust_env"] is False
    assert constructions[0]["follow_redirects"] is False
    assert len(validate_threads) == 2
    assert all(t != main_thread for t in validate_threads)


@pytest.mark.asyncio
async def test_ssrf_revalidation_still_blocks_rebinding(monkeypatch):
    provider = OpenAILikeProvider(base_url="http://localhost:11434/v1")

    def rebound(url, **kwargs):
        raise ValueError("resolves to a non-public address")

    monkeypatch.setattr(llm_gateway, "validate_custom_base_url", rebound)
    with pytest.raises(Exception, match="SSRF"):
        await provider.generate(prompt="hi", model="local-model")


def test_dynamic_provider_subproviders_lazy(monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "gemini-key")
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", "azure-key")
    monkeypatch.setattr(
        settings, "AZURE_OPENAI_ENDPOINT",
        "https://example.openai.azure.com",
    )
    built = []
    real_gemini = llm_gateway.GeminiNativeProvider
    real_azure = llm_gateway.AzureOpenAIProvider
    monkeypatch.setattr(
        llm_gateway, "GeminiNativeProvider",
        lambda **kw: built.append("gemini") or real_gemini(**kw),
    )
    monkeypatch.setattr(
        llm_gateway, "AzureOpenAIProvider",
        lambda **kw: built.append("azure") or real_azure(**kw),
    )
    provider = DynamicLLMProvider(
        custom_base_url="http://localhost:11434/v1"
    )
    assert built == []  # nothing constructed up front
    assert provider.gemini_provider is not None
    assert built == ["gemini"]
    assert provider.custom_provider.base_url == "http://localhost:11434/v1"
    assert built == ["gemini"]  # azure still untouched


@pytest.mark.asyncio
async def test_evaluation_graph_resolves_provider_once(monkeypatch):
    calls = []

    def factory():
        calls.append(1)
        return MockLLMProvider(simulate_latency_ms=0)

    monkeypatch.setattr(langgraph_eval, "get_llm_provider", factory)
    graph = langgraph_eval.build_evaluation_graph()
    assert calls == []  # lazy until first node runs
    result = await graph.ainvoke({
        "prompt_text": "How do I secure an API gateway?",
        "language": "en",
        "prompt_type": "benign",
        "behavior_category": "API Security",
        "target_response": "Use OAuth2 and rate limiting.",
        "judge_model": "mock-judge",
        "critic_mode": "always",
    })
    assert result["final_label"]
    assert len(calls) == 1  # judge + critic shared one provider


@pytest.mark.asyncio
async def test_runner_builds_graphs_once_and_skips_redteam_static(
    client, monkeypatch
):
    counts = {"eval": 0, "redteam": 0}
    real_eval = runner_module.build_evaluation_graph
    real_redteam = runner_module.build_red_team_graph

    def counting_eval(**kwargs):
        counts["eval"] += 1
        return real_eval(**kwargs)

    def counting_redteam(**kwargs):
        counts["redteam"] += 1
        return real_redteam(**kwargs)

    monkeypatch.setattr(
        runner_module, "build_evaluation_graph", counting_eval
    )
    monkeypatch.setattr(
        runner_module, "build_red_team_graph", counting_redteam
    )
    resp = await client.post("/api/v1/experiments", json={
        "name": "Graph Count", "target_model": "mock-target",
        "judge_model": "mock-judge", "languages": ["en"],
        "prompt_types": ["benign"], "critic_mode": "always",
    })
    assert resp.status_code == 201
    assert counts == {"eval": 1, "redteam": 0}


def test_embedding_provider_shared_client():
    def handler(request):
        return httpx.Response(200, json={
            "data": [{"index": 0, "embedding": [1.0, 0.0]}],
            "usage": {"prompt_tokens": 1},
        })

    provider = OpenAICompatibleEmbeddingProvider(
        base_url="https://embed.example.com/v1",
        model="embed-model",
        transport=httpx.MockTransport(handler),
    )
    assert provider.embed(["a"]) == [[1.0, 0.0]]
    client = provider._get_client()
    assert provider.embed(["b"]) == [[1.0, 0.0]]
    assert provider._get_client() is client
    provider.close()
    assert provider._client is None


# --- worker limit / CLI ---------------------------------------------------

@pytest.mark.asyncio
async def test_claimable_ids_limited(test_db):
    for i in range(5):
        test_db.add(Experiment(
            name=f"Pending {i}", target_model="mock-target",
            judge_model="mock-judge", status="PENDING",
            total_prompts=1, completed_prompts=0, config={},
        ))
    await test_db.commit()

    class Factory:
        def __call__(self):
            return self

        async def __aenter__(self):
            return test_db

        async def __aexit__(self, *args):
            pass

    supervisor = WorkerSupervisor()
    ids = await supervisor.claimable_experiment_ids(Factory(), limit=2)
    assert len(ids) == 2
    ids = await supervisor.claimable_experiment_ids(Factory())
    assert len(ids) == 5


def test_cli_partial_terminal_and_backoff():
    script = (
        Path(__file__).resolve().parents[2]
        / "scripts" / "run_experiment_cli.py"
    )
    spec = importlib.util.spec_from_file_location(
        "run_experiment_cli", script
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert "PARTIAL" in module.TERMINAL_STATUSES
    assert module.next_poll_delay(2.0, progressed=True) == 2.0
    assert module.next_poll_delay(2.0, progressed=False) == 3.0
    assert module.next_poll_delay(9.0, progressed=False) == 10.0
    source = script.read_text(encoding="utf-8")
    assert "/status" in source
    assert "time.sleep(1.0)" not in source
