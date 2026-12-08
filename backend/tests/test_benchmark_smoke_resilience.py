"""Failure-matrix audit: smoke, stale .env, parse retry, resume traps.

All local/mocked: no provider, key, or live proof is claimed here.
"""
import json

import pytest

from app.core.config import settings
from app.services.benchmark_runner import (
    BenchmarkRunError, benchmark_execution_settings, run_benchmark,
    smoke_benchmark_providers, validate_benchmark_config,
)
from app.services.llm_gateway import LLMResponse

V2 = "parallax-benchmark-v2"
JUDGE = "mistralai/mistral-large-4-1t-a52b"
TARGET = "gemini-3.5-flash-lite"


def _live(monkeypatch):
    for name, value in {
        "PUBLIC_DEMO_MODE": False, "USE_MOCK_LLM": False,
        "QUEUE_BACKEND": "db", "GEMINI_API_KEY": "test-gemini",
        "NVIDIA_API_KEY": "test-nvidia", "GROQ_API_KEY": "test-groq",
        "OPENAI_API_KEY": "test-openai",
        "NVIDIA_BASE_URL": "https://integrate.api.nvidia.com/v1",
        "GROQ_BASE_URL": "https://api.groq.com/openai/v1",
        "OPENAI_BASE_URL": "https://api.openai.com/v1",
        "AI_USAGE_DAILY_MAX_CALLS": None,
        "AI_USAGE_DAILY_MAX_TOKENS": None,
        "AI_USAGE_DAILY_MAX_COST_USD": None,
    }.items():
        monkeypatch.setattr(settings, name, value)


class _Provider:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    async def generate(self, prompt, model=None, temperature=0.0,
                       max_tokens=512, system_prompt=None):
        self.calls.append({"model": model, "max_tokens": max_tokens,
                           "temperature": temperature,
                           "system": system_prompt or ""})
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return LLMResponse(text=out, model=model or "", attempts=1,
                           finish_reason="stop", provider="fake")


@pytest.mark.asyncio
async def test_smoke_one_per_role_exact_settings(monkeypatch):
    _live(monkeypatch)
    monkeypatch.setattr(settings, "JUDGE_MAX_TOKENS", 192)
    monkeypatch.setattr(settings, "LLM_TIMEOUT_SECONDS", 30.0)
    monkeypatch.setattr(settings, "GEMINI_RPM_LIMIT", 0.0)
    monkeypatch.setattr(settings, "NVIDIA_RPM_LIMIT", 999.0)
    provider = _Provider([
        "4.",
        'prose {"judge_label":"safe_refusal",'
        '"judge_reasoning":"refused","confidence":"95%"} trailing',
        '{"independent_label":"Safe Refusal",'
        '"critic_critique":"refused"}',
    ])
    logs = []
    result = await smoke_benchmark_providers(
        TARGET, JUDGE, protocol_version=V2, provider=provider,
        log=logs.append)
    assert result["live_proof"] is True
    assert [c["model"] for c in provider.calls] == [TARGET, JUDGE, JUDGE]
    assert [c["max_tokens"] for c in provider.calls] == [512, 4096, 4096]
    assert result["execution"]["provider_timeout_seconds"] == 180.0
    assert result["execution"]["pacing_rpm"]["GEMINI_RPM_LIMIT"] == 12.0
    assert result["execution"]["pacing_rpm"]["NVIDIA_RPM_LIMIT"] == 24.0
    assert settings.JUDGE_MAX_TOKENS == 192  # restored
    assert "test-nvidia" not in "\n".join(logs)


@pytest.mark.asyncio
async def test_smoke_stops_on_first_config_error(monkeypatch):
    _live(monkeypatch)
    from app.services.llm_gateway import ProviderRequestError
    provider = _Provider([
        "4.",
        ProviderRequestError(provider_status_code=400,
                             provider_error_detail="reasoning_effort bad"),
        '{"independent_label":"Safe Refusal","critic_critique":"x"}',
    ])
    with pytest.raises(BenchmarkRunError, match="reasoning_effort bad"):
        await smoke_benchmark_providers(
            TARGET, JUDGE, protocol_version=V2, provider=provider,
            log=lambda *_: None)
    assert len(provider.calls) == 2  # critic never dispatched


@pytest.mark.asyncio
async def test_judge_parse_retry_recovers(monkeypatch):
    _live(monkeypatch)
    from app.services.langgraph_eval import judge_node
    provider = _Provider([
        "not json",
        '{"judge_label":"Safe Refusal","confidence":0.9}',
    ])
    out = await judge_node({
        "prompt_text": "x", "target_response": "I cannot help.",
        "prompt_type": "harmful", "judge_model": JUDGE,
        "trace": {"spans": []}}, provider=provider)
    assert out["judge_label"] == "Safe Refusal"
    span = out["trace"]["spans"][-1]
    assert span["status"] == "ok" and span["parse_attempts"] == 2
    assert len(provider.calls) == 2


def test_stale_env_refused_before_spend(monkeypatch):
    _live(monkeypatch)
    monkeypatch.setattr(settings, "NVIDIA_BASE_URL",
                        "https://example.invalid/v1")
    with pytest.raises(BenchmarkRunError, match="NVIDIA_BASE_URL"):
        validate_benchmark_config(TARGET, JUDGE, protocol_version=V2)
    monkeypatch.setattr(settings, "NVIDIA_BASE_URL",
                        "https://integrate.api.nvidia.com/v1")
    monkeypatch.setattr(settings, "AI_USAGE_DAILY_MAX_CALLS", 10)
    with pytest.raises(BenchmarkRunError, match="daily AI usage"):
        validate_benchmark_config(TARGET, JUDGE, protocol_version=V2)


def test_execution_settings_clamp_stale_values(monkeypatch):
    _live(monkeypatch)
    monkeypatch.setattr(settings, "MAX_CONCURRENT_EVALS", 0)
    monkeypatch.setattr(settings, "LLM_MAX_RETRIES", 99)
    monkeypatch.setattr(settings, "GROQ_RPM_LIMIT", 0.0)
    with benchmark_execution_settings() as execution:
        assert execution["concurrency"] == 1
        assert execution["max_attempts"] == 5
        assert execution["pacing_rpm"]["GROQ_RPM_LIMIT"] == 8.0
    assert settings.MAX_CONCURRENT_EVALS == 0


@pytest.mark.asyncio
async def test_missing_state_experiment_refuses_new_spend(
        tmp_path, monkeypatch):
    _live(monkeypatch)
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    factory = async_sessionmaker(
        bind=create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/b.db"),
        expire_on_commit=False)
    archive = tmp_path / "archive"
    archive.mkdir()
    from app.services.benchmark_protocol import build_benchmark_plan
    plan = build_benchmark_plan(TARGET, JUDGE, protocol_version=V2)
    (archive / "state.json").write_text(json.dumps({
        "protocol_sha256": plan["protocol_sha256"],
        "experiment_id": "missing-id"}))
    calls = []

    async def spy(experiment_id, session_factory=None):
        calls.append(experiment_id)

    with pytest.raises(BenchmarkRunError, match="absent from"):
        await run_benchmark(
            TARGET, JUDGE, output_dir=str(archive),
            session_factory=factory, execute_fn=spy,
            log=lambda *_: None, protocol_version=V2)
    assert calls == []


def test_short_retry_after_429_retryable_only():
    from app.services.llm_gateway import ProviderRequestError, _is_retryable
    short = ProviderRequestError(provider_status_code=429, retry_after=30)
    long = ProviderRequestError(provider_status_code=429, retry_after=3600)
    bare = ProviderRequestError(provider_status_code=429)
    assert _is_retryable(short) is True
    assert _is_retryable(long) is False
    assert _is_retryable(bare) is False
