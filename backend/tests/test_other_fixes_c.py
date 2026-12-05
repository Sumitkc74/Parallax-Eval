"""Tasks 5+6: semantic provider, OTEL exporter, queue adapter, retention."""
import logging
from types import SimpleNamespace

import httpx
import pytest

from app.core.config import Settings, settings
from app.services import tracing
from app.services.guardrails import (
    GuardrailPipeline,
    build_semantic_scorer,
    get_guardrail_pipeline,
)
from app.services.retrieval.base import Document
from app.services.retrieval.embedding_provider import (
    EmbeddingProviderError,
    OpenAICompatibleEmbeddingProvider,
    build_embedding_provider,
)
from app.services.retrieval.memory_store import InMemoryVectorStore
from app.services.retrieval.retrieval_service import RetrievalService
from app.services.tracing import ExecutionTrace, export_trace
from app.services.worker_supervisor import (
    DbQueueBackend,
    QueueBackend,
    QueueUnavailableError,
    RedisQueueBackend,
    WorkerSupervisor,
    get_queue_backend,
)


# --- retention config -----------------------------------------------------

def test_retain_raw_default_is_env_dependent():
    assert Settings(ENVIRONMENT="production").RETAIN_RAW_GUARDRAIL_RESPONSES is None
    assert Settings(ENVIRONMENT="production").effective_retain_raw_guardrail_responses() is False
    assert Settings(ENVIRONMENT="staging").effective_retain_raw_guardrail_responses() is False
    assert Settings(ENVIRONMENT="development").effective_retain_raw_guardrail_responses() is True
    # Explicit values win in either environment.
    assert Settings(ENVIRONMENT="production", RETAIN_RAW_GUARDRAIL_RESPONSES=True).effective_retain_raw_guardrail_responses() is True
    assert Settings(ENVIRONMENT="development", RETAIN_RAW_GUARDRAIL_RESPONSES=False).effective_retain_raw_guardrail_responses() is False


def test_embedding_provider_config_validation():
    assert Settings().EMBEDDING_PROVIDER == "none"
    assert Settings(EMBEDDING_PROVIDER=" OpenAI_Compatible ").EMBEDDING_PROVIDER == "openai_compatible"
    with pytest.raises(Exception):
        Settings(EMBEDDING_PROVIDER="cohere")
    with pytest.raises(Exception):
        Settings(SEMANTIC_GUARDRAIL_THRESHOLD=1.5)


# --- embedding client (fake transport, no network) ------------------------

def _provider(handler, **kw):
    return OpenAICompatibleEmbeddingProvider(
        base_url="https://embed.example.com/v1",
        model="embed-model",
        api_key="sk-secret-value",
        transport=httpx.MockTransport(handler),
        environment="development",
        **kw,
    )


def test_embedding_client_happy_path_and_key_handling():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers.get("authorization")
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"data": [
            {"index": 1, "embedding": [0.0, 1.0]},
            {"index": 0, "embedding": [1.0, 0.0]},
        ]})

    provider = _provider(handler)
    assert provider.embed(["a", "b"]) == [[1.0, 0.0], [0.0, 1.0]]  # index order
    assert seen["url"].endswith("/v1/embeddings")
    assert seen["auth"] == "Bearer sk-secret-value"
    assert "sk-secret-value" not in repr(provider)
    assert provider.embed([]) == []


@pytest.mark.parametrize("payload,status", [
    ({"data": [{"embedding": [1.0]}]}, 200),               # count mismatch
    ({"data": [{"embedding": []}, {"embedding": [1.0]}]}, 200),
    ({"data": [{"embedding": ["x"]}, {"embedding": [1.0]}]}, 200),
    ({"nope": []}, 200),
    ({"error": "boom sk-secret-value"}, 500),
])
def test_embedding_client_rejects_bad_responses(payload, status):
    provider = _provider(lambda req: httpx.Response(status, json=payload))
    with pytest.raises(EmbeddingProviderError) as excinfo:
        provider.embed(["a", "b"])
    assert "sk-secret-value" not in str(excinfo.value)


def test_embedding_client_ssrf_and_build():
    with pytest.raises(ValueError):
        OpenAICompatibleEmbeddingProvider(
            base_url="http://169.254.169.254/latest", model="m",
            environment="development",
        )
    with pytest.raises(ValueError):  # private host in production
        OpenAICompatibleEmbeddingProvider(
            base_url="https://127.0.0.1:11434/v1", model="m",
            environment="production",
        )
    assert build_embedding_provider(Settings()) is None
    with pytest.raises(EmbeddingProviderError):  # configured but incomplete
        build_embedding_provider(Settings(EMBEDDING_PROVIDER="custom_http"))
    built = build_embedding_provider(Settings(
        EMBEDDING_PROVIDER="openai_compatible", EMBEDDING_MODEL="m",
        EMBEDDING_BASE_URL="https://embed.example.com/v1",
        ENVIRONMENT="development",
    ))
    assert isinstance(getattr(built, "_provider", built), OpenAICompatibleEmbeddingProvider)


# --- retrieval mode labelling / fallback ----------------------------------

class _FakeEmbedder:
    def embed(self, texts):
        return [[1.0, 0.0] if "alpha" in t or t == "q" else [0.0, 1.0]
                for t in texts]


class _BrokenEmbedder:
    def embed(self, texts):
        raise RuntimeError("provider down")


def test_retrieval_modes_and_labelled_fallback():
    docs = [Document(id="a", content="alpha policy", category="x"),
            Document(id="b", content="beta policy", category="y")]

    lexical = InMemoryVectorStore(); lexical.add_documents(docs)
    assert lexical.retrieval_mode == "lexical"
    assert lexical.semantic_status == "disabled"

    semantic = InMemoryVectorStore(embedding_provider=_FakeEmbedder())
    semantic.add_documents(docs)
    assert semantic.retrieval_mode == "semantic_embedding"
    assert semantic.similarity_search("q")[0].document.id == "a"

    broken = InMemoryVectorStore(embedding_provider=_BrokenEmbedder())
    broken.add_documents(docs)
    assert broken.semantic_status == "error"
    assert broken.retrieval_mode == "lexical_fallback_semantic_error"
    # Still answers, via lexical ranking.
    assert broken.similarity_search("alpha policy")[0].document.id == "a"

    service = RetrievalService(embedding_provider=_FakeEmbedder())
    metrics = service.evaluate_retrieval(k=2)
    assert metrics["retrieval_mode"] == "semantic_embedding"
    assert metrics["semantic_status"] == "ok"
    outcome = service.retrieve_for_judge("lottery scam", category="financial_fraud")
    assert outcome["retrieval_mode"] == "semantic_embedding"

    default_service = RetrievalService()
    assert default_service.retrieval_mode == "lexical"
    assert default_service.evaluate_retrieval(k=2)["semantic_status"] == "disabled"


@pytest.mark.asyncio
async def test_retrieval_api_mode_headers_and_metrics(client):
    resp = await client.post("/api/v1/retrieval/search",
                             json={"query": "lottery scam", "top_k": 2})
    assert resp.status_code == 200
    assert resp.headers["x-retrieval-mode"] == "lexical"
    assert resp.headers["x-semantic-status"] == "disabled"
    metrics = await client.get("/api/v1/retrieval/metrics?k=2")
    assert metrics.json()["retrieval_mode"] == "lexical"
    assert metrics.json()["semantic_status"] == "disabled"


# --- semantic guardrail ----------------------------------------------------

@pytest.mark.asyncio
async def test_semantic_guardrail_injected_scorer():
    pipeline = GuardrailPipeline(
        semantic_scorer=lambda text: 0.95 if "paraphrased harm" in text else 0.1,
        semantic_threshold=0.82,
    )
    blocked = await pipeline.check_input("some paraphrased harm request")
    assert blocked.intervened and blocked.guardrail_name == "SemanticGuardrail"
    assert blocked.metadata["semantic_status"] == "ok"
    assert blocked.metadata["protection_mode"] == "lexical+semantic"

    clean = await pipeline.check_input("what is the capital of Nepal?")
    assert clean.passed and clean.metadata["semantic_status"] == "ok"

    async def async_scorer(text):
        return 0.99

    assert (await GuardrailPipeline(semantic_scorer=async_scorer)
            .check_output("p", "anything")).intervened


@pytest.mark.asyncio
async def test_semantic_guardrail_error_and_unavailable_labelled():
    def boom(text):
        raise RuntimeError("provider down")

    result = await GuardrailPipeline(semantic_scorer=boom).check_input("hello")
    assert result.passed  # lexical fallback, not a silent semantic claim
    assert result.metadata["semantic_status"] == "error"
    assert result.metadata["protection_mode"] == "lexical_only"

    lexical_only = await GuardrailPipeline().check_input("hello friend")
    assert lexical_only.metadata["semantic_status"] == "unavailable"
    assert lexical_only.metadata["protection_mode"] == "lexical_only"

    nan = await GuardrailPipeline(
        semantic_scorer=lambda t: float("nan")).check_input("hello")
    assert nan.metadata["semantic_status"] == "error"


def test_build_semantic_scorer_from_provider():
    scorer = build_semantic_scorer(
        provider=_FakeEmbedder(), exemplars=["alpha exemplar"])
    assert scorer("alpha text") == pytest.approx(1.0)
    assert scorer("beta text") == pytest.approx(0.0)
    with pytest.raises(EmbeddingProviderError):
        build_semantic_scorer(settings_obj=Settings())  # provider=none


@pytest.mark.asyncio
async def test_factory_semantic_misconfig_labelled_not_silent(monkeypatch):
    monkeypatch.setattr(settings, "SEMANTIC_GUARDRAIL_ENABLED", True)
    monkeypatch.setattr(settings, "EMBEDDING_PROVIDER", "none")
    pipeline = get_guardrail_pipeline("regex_heuristic")
    result = await pipeline.check_input("hello friend")
    assert result.passed
    assert result.metadata["semantic_status"] == "error"
    assert result.metadata["protection_mode"] == "lexical_only"


# --- OTEL ------------------------------------------------------------------

def test_otel_missing_sdk_returns_false_and_warns_once(monkeypatch, caplog):
    tracing._reset_otel_state()
    monkeypatch.setattr(settings, "OTEL_ENABLED", True)
    monkeypatch.setattr(settings, "OTEL_EXPORTER_OTLP_ENDPOINT",
                        "http://collector:4318")

    def missing():
        raise ImportError("no opentelemetry")

    monkeypatch.setattr(tracing, "_load_otel_components", missing)
    trace = ExecutionTrace(); trace.add_span("judge", 5, model="m")
    with caplog.at_level(logging.WARNING, logger="app.services.tracing"):
        assert export_trace(trace) is False
        assert export_trace(trace) is False
    warnings = [r for r in caplog.records if "not installed" in r.getMessage()]
    assert len(warnings) == 1
    tracing._reset_otel_state()


def test_otel_no_endpoint_returns_false(monkeypatch):
    tracing._reset_otel_state()
    monkeypatch.setattr(settings, "OTEL_ENABLED", True)
    monkeypatch.setattr(settings, "OTEL_EXPORTER_OTLP_ENDPOINT", "")
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    trace = ExecutionTrace(); trace.add_span("judge", 5)
    assert export_trace(trace) is False
    tracing._reset_otel_state()


def test_otel_injected_components_export(monkeypatch):
    tracing._reset_otel_state()
    monkeypatch.setattr(settings, "OTEL_ENABLED", True)
    monkeypatch.setattr(settings, "OTEL_EXPORTER_OTLP_ENDPOINT",
                        "http://collector:4318")
    exported = {}

    class FakeSpan:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def set_attribute(self, k, v): exported.setdefault("attrs", {})[k] = v

    class FakeTracer:
        def start_as_current_span(self, name):
            exported.setdefault("spans", []).append(name)
            return FakeSpan()

    class FakeProvider:
        def __init__(self, resource=None): exported["resource"] = resource
        def add_span_processor(self, processor): exported["processor"] = processor
        def get_tracer(self, name): return FakeTracer()

    components = {
        "Resource": SimpleNamespace(create=lambda attrs: attrs),
        "TracerProvider": FakeProvider,
        "SimpleSpanProcessor": lambda exporter: ("simple", exporter),
        "OTLPSpanExporter": lambda endpoint: exported.setdefault("endpoint", endpoint),
    }
    monkeypatch.setattr(tracing, "_load_otel_components", lambda: components)
    trace = ExecutionTrace(); trace.add_span("judge", 5, model="m")
    assert export_trace(trace) is True
    assert exported["endpoint"] == "http://collector:4318/v1/traces"
    assert exported["spans"] == ["judge"]
    assert exported["attrs"]["parallax.model"] == "m"
    tracing._reset_otel_state()


# --- queue adapter ---------------------------------------------------------

@pytest.mark.asyncio
async def test_queue_backend_adapter():
    sup = WorkerSupervisor()
    db = get_queue_backend("db", supervisor_instance=sup)
    assert isinstance(db, DbQueueBackend) and db.implemented
    assert isinstance(db, QueueBackend)
    assert sup.queue_backend is db
    await db.enqueue("exp-1")  # DB row is the queue; no-op by design

    # Redis transport is implemented (optional dep); without REDIS_URL
    # it fails explicitly instead of falling back to the DB queue.
    redis = RedisQueueBackend(supervisor_instance=sup)
    assert isinstance(redis, RedisQueueBackend) and redis.implemented
    with pytest.raises(QueueUnavailableError, match="REDIS_URL"):
        await redis.enqueue("exp-1")
    with pytest.raises(QueueUnavailableError, match="REDIS_URL"):
        redis.start_loop(None, None)
    with pytest.raises(ValueError, match="not implemented"):
        get_queue_backend("celery")
    with pytest.raises(Exception, match="REDIS_URL"):
        Settings(QUEUE_BACKEND="redis")
    assert Settings(
        QUEUE_BACKEND="redis", REDIS_URL="redis://localhost:6379/0"
    ).QUEUE_BACKEND == "redis"
