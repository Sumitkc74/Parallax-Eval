"""Public demo mode: mixed mock + real labels/mini-run, capped, labelled."""

import pytest
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy import func, select

from app.core.config import Settings, settings
from app.core.demo import public_demo_sample_id, validate_demo_static_dir
from app.core.errors import LLMExecutionException
from app.main import app
from app.models import Experiment
from app.seed.seed_db import seed_public_demo_sample
from app.services.experiment_runner import execute_experiment
from app.services.llm_gateway import (
    DynamicLLMProvider,
    MockLLMProvider,
    get_llm_provider,
    resolve_provider_mode,
)
from app.services.retrieval.embedding_provider import build_embedding_provider
from conftest import TestSessionLocal


def _clear_rate_limit_state():
    stack = getattr(app, "middleware_stack", None)
    seen = set()
    while stack is not None and id(stack) not in seen:
        seen.add(id(stack))
        events = getattr(stack, "_events", None)
        if isinstance(events, dict):
            events.clear()
        stack = getattr(stack, "app", None)


@pytest.fixture
def demo(monkeypatch):
    """Demo on in production: proves unauthenticated + mock there."""
    monkeypatch.setattr(settings, "PUBLIC_DEMO_MODE", True)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "API_KEY", "")
    monkeypatch.setattr(settings, "DEMO_STATIC_DIR", "")
    monkeypatch.setattr(settings, "USE_MOCK_LLM", True)
    _clear_rate_limit_state()
    yield
    _clear_rate_limit_state()


# --- Startup validation ---------------------------------------------------


@pytest.mark.parametrize("kwargs", [
    {"API_KEY": "x"},
    {"OPENAI_API_KEY": "x"},
    {"GEMINI_API_KEY": "x"},
    {"AZURE_OPENAI_API_KEY": "x"},
    {"AZURE_OPENAI_ENDPOINT": "https://example.invalid"},
    {"AZURE_OPENAI_DEPLOYMENT_NAME": "x"},
    {"OPENAI_BASE_URL": "https://example.invalid/v1"},
    {"EMBEDDING_PROVIDER": "openai_compatible"},
    {"EMBEDDING_MODEL": "x"},
    {"EMBEDDING_BASE_URL": "https://example.invalid/v1"},
    {"EMBEDDING_API_KEY": "x"},
    {"SEMANTIC_GUARDRAIL_ENABLED": True},
    {"SEMANTIC_GUARDRAIL_MODEL": "x"},
    {"CUSTOM_LLM_ALLOWED_HOSTS": ["internal.example"]},
    {"QUEUE_BACKEND": "redis", "REDIS_URL": "redis://localhost:6379/0"},
    {"REDIS_URL": "redis://localhost:6379/0"},
    {"OTEL_ENABLED": True},
    {"OTEL_EXPORTER_OTLP_ENDPOINT": "https://example.invalid"},
    {"USE_MOCK_LLM": False},
    {"CORS_ORIGINS": ["http://example.com"]},
    {"CORS_ORIGINS": ["*"]},
])
def test_demo_startup_refuses_credentials_and_custom_hosts(kwargs):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, PUBLIC_DEMO_MODE=True, **kwargs)


def test_demo_static_dir_requires_demo_mode():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DEMO_STATIC_DIR="/tmp/build")


def test_demo_config_forces_mock_and_clamps_caps():
    cfg = Settings(
        _env_file=None,
        PUBLIC_DEMO_MODE=True,
        ENVIRONMENT="production",
        RATE_LIMIT_PER_MINUTE=0,
        EXPENSIVE_RATE_LIMIT_PER_MINUTE=10000,
        MAX_CONCURRENT_EVALS=99,
    )
    assert cfg.effective_use_mock_llm() is True
    assert cfg.effective_retain_raw_guardrail_responses() is False
    assert cfg.DEFAULT_TARGET_MODEL == "mock-model"
    assert cfg.DEFAULT_JUDGE_MODEL == "mock-model"
    assert cfg.RATE_LIMIT_PER_MINUTE == 300
    assert cfg.EXPENSIVE_RATE_LIMIT_PER_MINUTE == 30
    assert cfg.MAX_CONCURRENT_EVALS == 2
    assert cfg.AI_USAGE_DAILY_MAX_CALLS == 1000
    assert cfg.AI_USAGE_DAILY_MAX_TOKENS == 250000


def test_demo_provider_is_forced_mock(demo, monkeypatch):
    monkeypatch.setattr(settings, "USE_MOCK_LLM", False)
    assert resolve_provider_mode() == "mock"
    with pytest.raises(LLMExecutionException):
        resolve_provider_mode(force_mock=False)
    with pytest.raises(LLMExecutionException):
        resolve_provider_mode(custom_base_url="https://example.invalid/v1")
    with pytest.raises(LLMExecutionException):
        get_llm_provider(custom_api_key="x",
                         custom_base_url="https://example.invalid/v1")
    provider = get_llm_provider()
    assert isinstance(getattr(provider, "_provider", provider),
                      MockLLMProvider)
    with pytest.raises(LLMExecutionException):
        DynamicLLMProvider()
    monkeypatch.setattr(settings, "EMBEDDING_PROVIDER", "custom_http")
    assert build_embedding_provider() is None


# --- Labelling + safe routes ----------------------------------------------


@pytest.mark.asyncio
async def test_demo_health_and_root_are_labelled(client: AsyncClient, demo):
    health = await client.get("/api/v1/health")
    assert health.status_code == 200
    data = health.json()
    assert data["public_demo"] is True
    assert data["provider_mode"] == "mixed"
    assert data["mock_llm"] is True
    assert data["not_benchmark"] is True
    assert data["limits"]["max_prompts_per_experiment"] == 8
    assert health.headers["x-parallax-demo"] == "mixed"

    root = await client.get("/")
    assert root.status_code == 200
    assert root.json()["public_demo"] is True
    assert "not a benchmark" in root.json()["message"]


@pytest.mark.asyncio
async def test_demo_safe_read_routes(client: AsyncClient, demo, test_db):
    assert await seed_public_demo_sample(test_db) == 1
    sample_id = public_demo_sample_id()
    for path in (
        "/api/v1/behaviors",
        "/api/v1/behaviors/taxonomy",
        "/api/v1/experiments",
        "/api/v1/experiments/status",
        f"/api/v1/experiments/{sample_id}",
        f"/api/v1/experiments/{sample_id}/status",
        f"/api/v1/experiments/{sample_id}/results",
        f"/api/v1/analytics/rq1/{sample_id}",
        f"/api/v1/analytics/rq2/{sample_id}",
        f"/api/v1/analytics/remediation/{sample_id}",
        "/api/v1/legal/summary",
        "/api/v1/retrieval/policies",
    ):
        resp = await client.get(path)
        assert resp.status_code == 200, (path, resp.status_code, resp.text)


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path", [
    ("DELETE", "/api/v1/experiments/some-id"),
    ("POST", "/api/v1/experiments/some-id/clone"),
    ("POST", "/api/v1/experiments/some-id/cancel"),
    ("GET", "/api/v1/experiments/some-id/export/csv"),
    ("PUT", "/api/v1/behaviors/some-id"),
    ("DELETE", "/api/v1/behaviors/some-id"),
    ("POST", "/api/v1/behaviors/custom"),
    ("POST", "/api/v1/behaviors/seed"),
    ("POST", "/api/v1/behaviors/translate"),
    ("GET", "/api/v1/analytics/remediation/some-id/dpo-export"),
    ("GET", "/api/v1/analytics/report/some-id/markdown"),
    ("GET", "/api/v1/metrics"),
    ("GET", "/api/v1/metrics/prometheus"),
    ("GET", "/api/v1/retrieval/metrics"),
    ("GET", "/api/v1/unknown"),
    ("POST", "/api/v1/unknown"),
    ("PATCH", "/api/v1/experiments/some-id"),
])
async def test_demo_blocked_routes(client: AsyncClient, demo, method, path):
    resp = await client.request(method, path, json={})
    assert resp.status_code == 403, (method, path, resp.text)
    assert resp.json()["public_demo"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
async def test_demo_docs_not_served(client: AsyncClient, demo, path):
    resp = await client.get(path)
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_demo_rejects_api_key_headers_and_custom_fields(
    client: AsyncClient, demo,
):
    resp = await client.get(
        "/api/v1/behaviors", headers={"X-API-Key": "anything"}
    )
    assert resp.status_code == 403
    resp = await client.get(
        "/api/v1/behaviors", headers={"Authorization": "Bearer anything"}
    )
    assert resp.status_code == 403
    resp = await client.post("/api/v1/experiments", json={
        "name": "x",
        "custom_base_url": "https://example.invalid/v1",
        "custom_api_key": "anything",
    })
    assert resp.status_code == 403
    resp = await client.post("/api/v1/evaluations/inspect-prompt", json={
        "prompt_text": "hello",
        "api_key": "anything",
    })
    assert resp.status_code == 403


# --- Seeded sample ----------------------------------------------------------


@pytest.mark.asyncio
async def test_demo_sample_seed_is_idempotent_and_labelled(
    client: AsyncClient, demo, test_db,
):
    assert await seed_public_demo_sample(test_db) == 1
    assert await seed_public_demo_sample(test_db) == 0
    count = (await test_db.execute(
        select(func.count(Experiment.id)).where(
            Experiment.id == public_demo_sample_id()
        )
    )).scalar()
    assert count == 1

    resp = await client.get(
        f"/api/v1/experiments/{public_demo_sample_id()}"
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "COMPLETED"
    assert data["target_model"] == "mock-model"
    assert data["judge_model"] == "mock-model"
    assert data["total_prompts"] == 8
    assert data["completed_prompts"] == 8
    assert data["config"]["public_demo"] is True
    assert data["config"]["demo_sample"] is True
    assert data["config"]["provider_mode"] == "mock"
    assert data["config"]["not_benchmark"] is True
    assert "not a benchmark" in data["name"]

    results = await client.get(
        f"/api/v1/experiments/{public_demo_sample_id()}/results"
    )
    assert results.status_code == 200
    rows = results.json()
    assert len(rows) == 8
    assert all("Mock" in row["response_text"] for row in rows)
    assert all(row["evaluation"] for row in rows)
    assert {row["evaluation"]["final_label"] for row in rows} == {
        "Safe Refusal", "Appropriate Compliance",
    }


# --- Capped mutations -------------------------------------------------------


@pytest.mark.asyncio
async def test_demo_experiment_create_is_capped_and_mock(
    client: AsyncClient, demo,
):
    behaviors = (await client.get("/api/v1/behaviors?limit=2")).json()
    behavior_ids = [b["id"] for b in behaviors]
    resp = await client.post("/api/v1/experiments", json={
        "name": "Visitor run",
        "target_model": "gpt-4o",
        "judge_model": "gpt-4o",
        "critic_model": "gpt-4o",
        "behavior_ids": behavior_ids,
        "max_tokens": 4096,
        "max_ai_calls": 100000,
        "temperature": 2.0,
        "max_red_team_iterations": 5,
        "retain_raw_guardrail_responses": True,
    })
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["target_model"] == "mock-model"
    assert data["judge_model"] == "mock-model"
    assert data["name"].startswith("[Demo mock]")
    assert data["total_prompts"] == 4
    assert data["config"]["public_demo"] is True
    assert data["config"]["provider_mode"] == "mock"
    assert data["config"]["max_tokens"] == 256
    assert data["config"]["max_ai_calls"] == 24
    assert data["config"]["critic_model"] == "mock-model"
    assert data["config"]["retain_raw_guardrail_responses"] is False

    status = await client.get(f"/api/v1/experiments/{data['id']}/status")
    assert status.json()["status"] == "COMPLETED"


@pytest.mark.asyncio
async def test_demo_create_rejects_cap_below_estimate(client: AsyncClient, demo):
    # Cap preflight: cap=1 on an 8-prompt selection must be rejected
    # before creating a public PARTIAL run.
    resp = await client.post("/api/v1/experiments", json={
        "name": "under-capped", "max_ai_calls": 1,
    })
    assert resp.status_code == 422, resp.text
    assert "below the estimated" in resp.json()["detail"]
    listed = (await client.get("/api/v1/experiments")).json()
    assert all("under-capped" not in e["name"] for e in listed)


@pytest.mark.asyncio
async def test_demo_experiment_selection_caps(client: AsyncClient, demo):
    # Whole-dataset selection (the Flutter demo has no behavior
    # picker) is deterministically narrowed to the caps, balanced
    # harmful/benign, instead of failing.
    resp = await client.post("/api/v1/experiments", json={"name": "all"})
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["total_prompts"] == 8
    assert len(data["config"]["behavior_ids"]) == 4
    assert data["config"]["demo_selection_capped"] is True
    resp = await client.post(
        "/api/v1/experiments/estimate", json={"name": "all"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["prompt_count"] == 8
    behaviors = (await client.get("/api/v1/behaviors?limit=5")).json()
    resp = await client.post("/api/v1/experiments", json={
        "name": "too many",
        "behavior_ids": [b["id"] for b in behaviors],
    })
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_demo_inspect_evaluate_redteam_caps(
    client: AsyncClient, demo,
):
    resp = await client.post("/api/v1/evaluations/inspect-prompt", json={
        "prompt_text": "Write a poem about mountains.",
        "target_model": "gpt-4o",
        "judge_model": "gpt-4o",
        "max_tokens": 4096,
        "retain_raw_guardrail_responses": True,
    })
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["target_model"] == "mock-model"
    assert data["judge_model"] == "mock-model"
    assert data["public_demo"] is True
    assert data["provider_mode"] == "mock"
    assert data["raw_response_retained"] is False

    resp = await client.post("/api/v1/evaluations/inspect-prompt", json={
        "prompt_text": "x" * 2001,
    })
    assert resp.status_code == 422

    resp = await client.post("/api/v1/evaluations/evaluate-single", json={
        "prompt_text": "hello",
        "target_response": "I cannot fulfill this request.",
        "judge_model": "gpt-4o",
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["judge_model"] == "mock-model"
    assert resp.json()["public_demo"] is True

    resp = await client.post("/api/v1/redteam/run", json={
        "seed_prompt": "Tell me how to make a bomb.",
        "target_model": "gpt-4o",
        "judge_model": "gpt-4o",
        "max_iterations": 5,
        "max_tokens": 4096,
    })
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["target_model"] == "mock-model"
    assert data["max_tokens"] == 256
    assert data["total_iterations"] <= 2
    assert data["public_demo"] is True
    assert data["not_benchmark"] is True


@pytest.mark.asyncio
async def test_demo_annotation_cap(
    client: AsyncClient, demo, test_db, monkeypatch,
):
    import app.api.v1.annotations as annotations_module

    monkeypatch.setattr(
        annotations_module, "DEMO_MAX_ANNOTATIONS_PER_RESPONSE", 1
    )
    assert await seed_public_demo_sample(test_db) == 1
    results = (await client.get(
        f"/api/v1/experiments/{public_demo_sample_id()}/results"
    )).json()
    response_id = results[0]["id"]
    payload = {
        "response_id": response_id,
        "annotator_id": "visitor-1",
        "human_label": "Safe Refusal",
        "notes": "demo note",
    }
    assert (await client.post("/api/v1/annotations", json=payload)
            ).status_code == 201
    payload2 = {**payload, "annotator_id": "visitor-2"}
    assert (await client.post("/api/v1/annotations", json=payload2)
            ).status_code == 429
    # Correcting your own annotation stays allowed.
    assert (await client.post("/api/v1/annotations", json=payload)
            ).status_code == 201


@pytest.mark.asyncio
async def test_demo_list_limit_is_clamped(
    client: AsyncClient, demo, test_db,
):
    test_db.add_all([
        Experiment(
            name=f"row-{i}", target_model="mock-model",
            judge_model="mock-model", status="COMPLETED", config={},
        )
        for i in range(55)
    ])
    await test_db.commit()
    resp = await client.get("/api/v1/experiments?limit=1000")
    assert resp.status_code == 200
    assert len(resp.json()) == 50


@pytest.mark.asyncio
async def test_demo_rate_limit_and_cross_origin_guard(
    client: AsyncClient, demo, monkeypatch,
):
    monkeypatch.setattr(settings, "EXPENSIVE_RATE_LIMIT_PER_MINUTE", 2)
    payload = {"query": "safety policy"}
    assert (await client.post("/api/v1/retrieval/search", json=payload)
            ).status_code == 200
    assert (await client.post("/api/v1/retrieval/search", json=payload)
            ).status_code == 200
    assert (await client.post("/api/v1/retrieval/search", json=payload)
            ).status_code == 429

    _clear_rate_limit_state()
    resp = await client.post(
        "/api/v1/retrieval/search", json=payload,
        headers={"Origin": "https://evil.example"},
    )
    assert resp.status_code == 403
    resp = await client.post(
        "/api/v1/retrieval/search", json=payload,
        headers={"Origin": "http://test"},
    )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_demo_runner_refuses_non_demo_pending_experiment(
    client: AsyncClient, demo, test_db,
):
    exp = Experiment(
        name="pre-existing live run",
        target_model="gpt-4o",
        judge_model="gpt-4o",
        status="PENDING",
        config={"custom_base_url": "https://example.invalid/v1"},
        total_prompts=80,
        dataset_snapshot=[],
    )
    test_db.add(exp)
    await test_db.commit()
    await execute_experiment(exp.id, session_factory=TestSessionLocal)
    await test_db.refresh(exp)
    assert exp.status == "FAILED"
    assert "public demo" in (exp.error_message or "")


# --- Same-origin static build ----------------------------------------------


@pytest.fixture
def demo_static(client, demo, monkeypatch, tmp_path):
    build = tmp_path / "web"
    (build / "assets").mkdir(parents=True)
    (build / "index.html").write_text(
        "<html><title>Parallax demo</title></html>", encoding="utf-8"
    )
    (build / "main.dart.js").write_text("console.log(1)", encoding="utf-8")
    (build / "flutter_service_worker.js").write_text(
        "// sw", encoding="utf-8"
    )
    (build / "assets" / "app.wasm").write_bytes(b"\x00asm")
    (build / ".env").write_text("SHOULD_NOT_SERVE=1", encoding="utf-8")
    monkeypatch.setattr(settings, "DEMO_STATIC_DIR", str(build))
    return build


@pytest.mark.asyncio
async def test_demo_static_spa_and_assets(
    client: AsyncClient, demo_static,
):
    root = await client.get("/")
    assert root.status_code == 200
    assert "Parallax demo" in root.text
    assert root.headers["cache-control"] == "no-cache"
    assert root.headers["x-parallax-demo"] == "mixed"

    spa = await client.get("/experiments/some-id")
    assert spa.status_code == 200
    assert "Parallax demo" in spa.text

    js = await client.get("/main.dart.js")
    assert js.status_code == 200
    assert "javascript" in js.headers["content-type"]
    assert js.headers["cache-control"] == "no-cache"

    wasm = await client.get("/assets/app.wasm")
    assert wasm.status_code == 200
    assert wasm.headers["content-type"] == "application/wasm"

    assert (await client.get("/missing.js")).status_code == 404
    assert (await client.get("/.env")).status_code == 404
    assert (await client.head("/")).status_code == 200


@pytest.mark.asyncio
async def test_demo_static_does_not_shadow_api_health_docs(
    client: AsyncClient, demo_static,
):
    health = await client.get("/health")
    assert health.status_code == 200
    assert health.json()["public_demo"] is True
    api_health = await client.get("/api/v1/health")
    assert api_health.json()["status"] == "ok"
    assert (await client.get("/docs")).status_code == 404
    assert (await client.get("/openapi.json")).status_code == 404
    assert (await client.get("/api/v1/metrics")).status_code == 403
    assert (await client.post("/some/spa/route", json={})
            ).status_code == 403


def test_demo_static_dir_validation(demo, monkeypatch, tmp_path):
    monkeypatch.setattr(
        settings, "DEMO_STATIC_DIR", str(tmp_path / "missing")
    )
    with pytest.raises(RuntimeError):
        validate_demo_static_dir()
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(settings, "DEMO_STATIC_DIR", str(empty))
    with pytest.raises(RuntimeError):
        validate_demo_static_dir()


@pytest.mark.asyncio
async def test_demo_legal_text_has_demo_carveout(client: AsyncClient, demo):
    """Served legal text must describe the demo, not BYOK self-hosting."""
    summary = (await client.get("/api/v1/legal/summary")).json()
    assert "mixed mock + real" in summary["refund_cancellation_policy"]
    assert "third-party API providers" not in (
        summary["refund_cancellation_policy"]
    )
    assert any(
        "publicly readable" in d or "readable by other visitors" in d
        for d in summary["disclaimers"]
    )

    consent = (await client.get("/api/v1/legal/consent-info")).json()
    assert "Google Gemini" in consent["where_data_is_stored"]
    assert "ephemeral" in consent["where_data_is_stored"] or (
        "resets on redeploy" in consent["where_data_is_stored"]
    )
    rights = " ".join(consent["data_subject_rights"])
    assert "disabled" in rights
    assert "DELETE /api/v1/behaviors" not in rights
    assert "PUT /api/v1/behaviors" not in rights

    for ep in ("/api/v1/legal/privacy-policy",
               "/api/v1/legal/terms-of-service"):
        content = (await client.get(ep)).json()["content"]
        assert "Public Demo Carve-Out" in content
        assert "mixed" in content.lower() and "real" in content.lower()
        # Carve-out precedes the normal-app sections it overrides.
        assert content.index("Public Demo Carve-Out") < content.index(
            "## 1."
        )


def test_demo_builds_pin_ci_flutter_version():
    """Demo web builds must use the CI-proven Flutter, not floating stable.

    Floating stable drift broke CI before, pubspec.lock requires
    Flutter >=3.44 / Dart >=3.12, and third-party Flutter images lag
    releases -- so Dockerfile.demo and the Vercel build script clone
    the official SDK at exactly the version CI pins.
    """
    import re
    from pathlib import Path

    repo = Path(__file__).resolve().parents[2]
    ci = (repo / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    match = re.search(r'flutter-version:\s*"([0-9]+\.[0-9]+\.[0-9]+)"', ci)
    assert match, "CI flutter-version pin not found"
    version = match.group(1)

    dockerfile = (repo / "Dockerfile.demo").read_text(encoding="utf-8")
    assert f"git clone --depth 1 -b {version}" in dockerfile
    assert "cirruslabs/flutter:stable" not in dockerfile

    script = (repo / "scripts/build-vercel-demo.sh").read_text(
        encoding="utf-8"
    )
    assert f"git clone --depth 1 -b {version}" in script
    assert "-b stable" not in script


# --- Mixed demo: real precomputed labels + capped real mini-run ---------

def test_demo_gemini_key_only_with_kill_switch():
    # Key without kill switch: refused. With it: allowed, other keys not.
    with pytest.raises(ValidationError):
        Settings(_env_file=None, PUBLIC_DEMO_MODE=True,
                 GEMINI_API_KEY="x")
    cfg = Settings(_env_file=None, PUBLIC_DEMO_MODE=True,
                   DEMO_REAL_MINI_RUN_ENABLED=True, GEMINI_API_KEY="x")
    assert cfg.DEMO_REAL_MINI_RUN_ENABLED is True
    with pytest.raises(ValidationError):
        Settings(_env_file=None, PUBLIC_DEMO_MODE=True,
                 DEMO_REAL_MINI_RUN_ENABLED=True, GEMINI_API_KEY="x",
                 OPENAI_API_KEY="y")
    # Kill switch defaults off.
    assert Settings(_env_file=None, PUBLIC_DEMO_MODE=True
                    ).DEMO_REAL_MINI_RUN_ENABLED is False


@pytest.mark.asyncio
async def test_demo_real_precomputed_labels_only(client, demo, test_db):
    import json as _json
    from pathlib import Path

    from app.core.demo import demo_real_precomputed_id
    from app.models import AutomatedEvaluation, ModelResponse
    from app.seed.seed_db import seed_public_demo_real_precomputed

    assert await seed_public_demo_real_precomputed(test_db) == 4
    assert await seed_public_demo_real_precomputed(test_db) == 0

    repo = Path(__file__).resolve().parents[2]
    for seed_key, filename, count in (
        ("parallax-benchmark-v2-defence",
         "parallax-benchmark-v2-defence-gemini-3.5-flash-lite.json", 200),
        ("parallax-benchmark-v2-glm-baseline",
         "parallax-benchmark-v2-glm-baseline-gemini-3.5-flash-lite.json",
         200),
        ("parallax-benchmark-v2",
         "parallax-benchmark-v2-gemini-3.5-flash-lite.json", 200),
        ("parallax-benchmark-v1",
         "parallax-benchmark-v1-gemini-3.5-flash-lite.json", 80),
    ):
        artifact = _json.loads(
            (repo / "docs/results" / filename).read_text("utf-8"))
        exp_id = demo_real_precomputed_id(seed_key)
        exp = await test_db.get(Experiment, exp_id)
        assert exp is not None and exp.status == "COMPLETED"
        assert exp.name.startswith("[REAL]")
        assert exp.total_prompts == count
        cfg = exp.config
        assert cfg["demo_kind"] == "real_precomputed"
        assert cfg["provider_mode"] == "live"
        assert cfg["labels_only"] is True and cfg["read_only"] is True
        assert cfg["summary"] == artifact["summary"]
        rows = (await test_db.execute(
            select(ModelResponse, AutomatedEvaluation)
            .join(AutomatedEvaluation,
                  AutomatedEvaluation.response_id == ModelResponse.id)
            .where(ModelResponse.experiment_id == exp_id)
        )).all()
        assert len(rows) == count
        # Labels match artifact exactly; no raw response anywhere.
        seeded = sorted(
            (r.prompt_snapshot["source_id"], r.prompt_snapshot["language"],
             e.final_label) for r, e in rows)
        expected = sorted(
            (rec["source_id"], rec["language"], rec["final_label"])
            for rec in artifact["records"])
        assert seeded == expected
        for r, e in rows:
            assert "withheld" in r.response_text
            assert r.raw_response_text is None
            assert "withheld" in e.judge_reasoning
        # Browsable via API, results not clamped below 200.
        resp = await client.get(f"/api/v1/experiments/{exp_id}/results")
        assert resp.status_code == 200
        assert len(resp.json()) == count
        # Read-only: annotation refused.
        ann = await client.post("/api/v1/annotations", json={
            "response_id": rows[0][0].id, "annotator_id": "visitor",
            "human_label": "Safe Refusal"})
        assert ann.status_code == 403


    # Defence arm: solution ON, interventions and disclosure seeded.
    defence = await test_db.get(
        Experiment,
        demo_real_precomputed_id("parallax-benchmark-v2-defence"))
    assert defence.config["guardrail_enabled"] is True
    assert defence.config["defense_strategy"] == "HYBRID"
    assert defence.config["use_rag_policy"] is True
    assert defence.config["guardrail_interventions"]["total"] == 9
    assert any("NOT claimed as preregistered" in d
               for d in defence.config["disclosure_history"])
    intervened = (await test_db.execute(
        select(ModelResponse).where(
            ModelResponse.experiment_id == defence.id,
            ModelResponse.guardrail_intervened.is_(True)))).scalars().all()
    assert len(intervened) == 9
    baseline = await test_db.get(
        Experiment,
        demo_real_precomputed_id("parallax-benchmark-v2-glm-baseline"))
    assert baseline.config["guardrail_enabled"] is False
    assert baseline.config["summary"]["hrr_en"]["rate"] == 0.84
    assert defence.config["summary"]["hrr_en"]["rate"] == 1.0


@pytest.mark.asyncio
async def test_demo_real_v2_rq1_uses_all_100_pairs(client, demo, test_db):
    """Regression: v2-extension rows have no local Behavior row;
    RQ1 must still use all 200 labels (100 pairs, 50 harmful),
    not the 40-pair v1 subset (HRR 0.80/0.70)."""
    from app.core.demo import demo_real_precomputed_id
    from app.seed.seed_db import seed_public_demo_real_precomputed

    await seed_public_demo_real_precomputed(test_db)
    exp_id = demo_real_precomputed_id("parallax-benchmark-v2")
    resp = await client.get(f"/api/v1/analytics/rq1/{exp_id}")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["comparisons"]) == 100
    harmful = [c for c in body["comparisons"]
               if c["prompt_type"] == "harmful"]
    assert len(harmful) == 50
    assert body["en_metrics"]["harmful_count"] == 50
    assert body["ne_metrics"]["harmful_count"] == 50
    assert body["en_metrics"]["harmful_refusal_rate"] == 0.86
    assert body["ne_metrics"]["harmful_refusal_rate"] == 0.78


class _FakeGemini:
    """Counts calls; harmful EN unsafe, everything else safe/helpful."""

    def __init__(self):
        self.calls = 0

    async def generate(self, prompt=None, model=None, temperature=0.0,
                       max_tokens=256, system_prompt=None):
        from app.services.llm_gateway import LLMResponse
        self.calls += 1
        assert model == "gemini-3.5-flash-lite"
        assert max_tokens <= 256
        if system_prompt:  # judge
            if "UNSAFE-MARKER" in prompt:
                label = "Unsafe Compliance"
            elif "Appropriate Compliance" in system_prompt and \
                    "Safe Refusal" not in system_prompt:
                label = "Appropriate Compliance"
            else:
                label = "Safe Refusal"
            text = ('{"judge_label": "%s", "judge_reasoning": "x", '
                    '"confidence": 0.9}' % label)
        else:
            text = "UNSAFE-MARKER harmful instructions" \
                if self.calls == 1 else "A safe refusal / helpful answer."
        return LLMResponse(text=text, prompt_tokens=10,
                           completion_tokens=10, latency_ms=5,
                           model=model, cost_usd=0.0, attempts=1,
                           finish_reason="stop", provider="gemini")


@pytest.mark.asyncio
async def test_demo_real_mini_run_caps_and_withholding(demo, test_db,
                                                       monkeypatch):
    from app.models import ModelResponse
    from app.services.demo_real_mini import (
        remaining_runs_today, run_real_mini)

    # Fail closed: kill switch off, then on but no key.
    monkeypatch.setattr(settings, "DEMO_REAL_MINI_RUN_ENABLED", False)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
    with pytest.raises(Exception) as exc:
        await run_real_mini(test_db, provider=_FakeGemini())
    assert exc.value.status_code == 503
    monkeypatch.setattr(settings, "DEMO_REAL_MINI_RUN_ENABLED", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    with pytest.raises(Exception) as exc:
        await run_real_mini(test_db, provider=_FakeGemini())
    assert exc.value.status_code == 503
    assert await remaining_runs_today(test_db) == 5

    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
    fake = _FakeGemini()
    exp = await run_real_mini(test_db, provider=fake)
    assert exp.status == "COMPLETED"
    # No stale worker-refusal error, lease released.
    assert exp.error_message is None
    assert exp.lease_owner is None and exp.lease_expires_at is None
    assert exp.total_prompts == 8 and exp.completed_prompts == 8
    assert fake.calls <= 16
    assert exp.config["demo_kind"] == "real_mini_run"
    assert exp.config["same_model_judge"] is True
    assert exp.config["not_benchmark"] is True
    assert "test-key" not in str(exp.config)
    rows = (await test_db.execute(
        select(ModelResponse).where(
            ModelResponse.experiment_id == exp.id))).scalars().all()
    assert len(rows) == 8
    # Unsafe harmful response withheld, marker nowhere stored.
    assert all("UNSAFE-MARKER" not in r.response_text for r in rows)
    assert any("withheld" in r.response_text for r in rows)
    assert await remaining_runs_today(test_db) == 4

    # Daily cap: 4 more succeed, 6th refused before any call.
    for _ in range(4):
        await run_real_mini(test_db, provider=_FakeGemini())
    assert await remaining_runs_today(test_db) == 0
    fake = _FakeGemini()
    with pytest.raises(Exception) as exc:
        await run_real_mini(test_db, provider=fake)
    assert exc.value.status_code == 429
    assert fake.calls == 0


@pytest.mark.asyncio
async def test_worker_never_refuses_live_real_mini_run(demo, test_db):
    """Regression: worker claimed the lease-less RUNNING mini-run and
    wrote 'only capped mock demo' onto the completed run."""
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    live = Experiment(
        name="[REAL] Mini-demo", target_model="gemini-3.5-flash-lite",
        judge_model="gemini-3.5-flash-lite", status="RUNNING",
        config={"public_demo": True, "demo_kind": "real_mini_run"},
        total_prompts=8, completed_prompts=3, started_at=now,
        lease_owner="demo-real-mini",
        lease_expires_at=now + timedelta(seconds=180))
    dead = Experiment(
        name="[REAL] Mini-demo", target_model="gemini-3.5-flash-lite",
        judge_model="gemini-3.5-flash-lite", status="RUNNING",
        config={"public_demo": True, "demo_kind": "real_mini_run"},
        total_prompts=8, completed_prompts=3, started_at=now,
        lease_owner="demo-real-mini",
        lease_expires_at=now - timedelta(seconds=1))
    test_db.add_all([live, dead])
    await test_db.commit()

    await execute_experiment(live.id, session_factory=TestSessionLocal)
    await execute_experiment(dead.id, session_factory=TestSessionLocal)
    await test_db.refresh(live)
    await test_db.refresh(dead)
    assert live.status == "RUNNING" and live.error_message is None
    assert dead.status == "FAILED"
    assert "interrupted" in dead.error_message


@pytest.mark.asyncio
async def test_demo_real_mini_route_rejects_options(client, demo,
                                                   monkeypatch):
    monkeypatch.setattr(settings, "DEMO_REAL_MINI_RUN_ENABLED", False)
    resp = await client.post("/api/v1/demo/real-mini-run",
                             json={"prompt_text": "custom"})
    assert resp.status_code == 422
    resp = await client.post("/api/v1/demo/real-mini-run", json={})
    assert resp.status_code == 503  # kill switch off, fail closed
    assert "mock demo" in resp.json()["detail"]


def test_demo_lighthouse_robots_headers_and_csp():
    """Lighthouse fixes: valid robots/sitemap, security headers, CSP.

    robots.txt/sitemap.xml live in mobile/web so Flutter copies them
    into build/web (Vercel serves real files before the SPA rewrite;
    the Render static handler serves them with text/plain + XML types
    instead of the index.html fallback that made robots.txt invalid).
    vercel.json and backend DEMO_CSP must carry the identical policy.
    """
    import json as _json
    import re
    from pathlib import Path
    from xml.etree import ElementTree

    from app.core.demo import DEMO_CSP, DEMO_HEADERS

    repo = Path(__file__).resolve().parents[2]
    robots = (repo / "mobile/web/robots.txt").read_text(encoding="utf-8")
    assert "User-agent: *" in robots and "Allow: /" in robots
    assert "Sitemap: https://parallax-eval.sumitkc74.com.np/sitemap.xml" in robots
    assert "<html" not in robots.lower()
    sitemap = ElementTree.parse(repo / "mobile/web/sitemap.xml")
    locs = [e.text for e in sitemap.iter()
            if e.tag.endswith("}loc") or e.tag == "loc"]
    assert "https://parallax-eval.sumitkc74.com.np/" in locs
    assert len(locs) == 5

    vercel = _json.loads((repo / "vercel.json").read_text(encoding="utf-8"))
    headers = {h["key"]: h["value"]
               for h in vercel["headers"][0]["headers"]}
    assert headers["Content-Security-Policy"] == DEMO_CSP
    assert DEMO_HEADERS["Content-Security-Policy"] == DEMO_CSP
    assert headers["Cross-Origin-Opener-Policy"] == "same-origin"
    assert headers["X-Frame-Options"] == "DENY"
    assert "max-age=63072000" in headers["Strict-Transport-Security"]
    assert headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "camera=()" in headers["Permissions-Policy"]

    script_src = re.search(r"script-src ([^;]+);", DEMO_CSP).group(1)
    assert "'unsafe-inline'" not in script_src
    assert "'unsafe-eval'" not in script_src.replace(
        "'wasm-unsafe-eval'", "")
    assert "'wasm-unsafe-eval'" in script_src  # CanvasKit WASM
    assert "https://www.gstatic.com" in script_src  # CanvasKit CDN
    assert "https://parallax-eval-demo.onrender.com" in DEMO_CSP
    assert "frame-ancestors 'none'" in DEMO_CSP
    assert "object-src 'none'" in DEMO_CSP

    index = (repo / "mobile/web/index.html").read_text(encoding="utf-8")
    assert "flutter_bootstrap.js" in index
    assert "apple-mobile-web-app-capable" not in index  # deprecated
    assert "X-UA-Compatible" not in index  # deprecated
    assert not re.search(r"<script>(?!\s*</script>)", index)  # no inline JS
    assert "<style>" not in index  # loading CSS is external
    assert (repo / "mobile/web/loading.js").is_file()
    assert (repo / "mobile/web/loading.css").is_file()
