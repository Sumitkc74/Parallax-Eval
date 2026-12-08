"""NVIDIA judge provider-failure fix: reasoning suppression, verdict
caps/timeout/concurrency, and poisoned-attempt handling.

No real provider/key: HTTP is mocked and runner execution is faked.
"""
import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from sqlalchemy import select, update

from app.core.config import Settings, settings
from app.models import Experiment
from app.services.benchmark_protocol import record_provider_failure
from app.services.benchmark_runner import BenchmarkRunError, run_benchmark
from app.services.model_providers import reasoning_effort_for

V2 = "parallax-benchmark-v2"
NVIDIA_JUDGE = "mistralai/mistral-large-4-1t-a52b"
GROQ_JUDGE = "openai/gpt-oss-120b"


def _live(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_DEMO_MODE", False)
    monkeypatch.setattr(settings, "USE_MOCK_LLM", False)
    monkeypatch.setattr(settings, "QUEUE_BACKEND", "db")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "test-nvidia-key")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "test-groq-key")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-openai-key")
    monkeypatch.setattr(settings, "NVIDIA_RPM_LIMIT", 0.0)
    monkeypatch.setattr(settings, "GROQ_RPM_LIMIT", 0.0)
    monkeypatch.setattr(settings, "GEMINI_RPM_LIMIT", 0.0)


def test_reasoning_effort_only_known_safe_pairs():
    assert reasoning_effort_for("nvidia", NVIDIA_JUDGE) == "low"
    assert reasoning_effort_for("nvidia", f"nvidia/{NVIDIA_JUDGE}") == "low"
    assert reasoning_effort_for("groq", GROQ_JUDGE) == "low"
    assert reasoning_effort_for("groq", "openai/gpt-oss-20b") == "low"
    # Never guess a parameter for unknown/custom endpoints.
    assert reasoning_effort_for("openai", "gpt-4o-mini") is None
    assert reasoning_effort_for("custom", NVIDIA_JUDGE) is None
    assert reasoning_effort_for("nvidia", "meta/llama-3.3-70b") is None
    assert reasoning_effort_for(None, None) is None


def test_execution_defaults():
    fields = Settings.model_fields
    assert fields["JUDGE_MAX_TOKENS"].default == 1024
    assert fields["CRITIC_MAX_TOKENS"].default == 1024
    assert fields["LLM_TIMEOUT_SECONDS"].default == 90.0
    assert fields["MAX_CONCURRENT_EVALS"].default == 2
    # Frozen target cap untouched.
    assert fields["DEFAULT_TARGET_MAX_TOKENS"].default == 512


def _mock_http_response(payload):
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = 200
    resp.headers = {}
    resp.content = json.dumps(payload).encode()
    resp.json.return_value = payload
    resp.raise_for_status = MagicMock()
    return resp


@pytest.mark.asyncio
async def test_gateway_sends_reasoning_effort(monkeypatch):
    from app.services.llm_gateway import DynamicLLMProvider, ProviderPacer

    _live(monkeypatch)
    payload = {"choices": [{"message": {"content": "ok"},
                            "finish_reason": "stop"}],
               "usage": {"prompt_tokens": 5, "completion_tokens": 2}}
    ProviderPacer.reset()
    provider = DynamicLLMProvider()
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as post:
        post.return_value = _mock_http_response(payload)
        await provider.generate(prompt="hi", model=NVIDIA_JUDGE,
                                max_tokens=1024)
        sent = post.call_args[1]["json"]
        assert sent["reasoning_effort"] == "low"
        assert sent["max_tokens"] == 1024

        await provider.generate(prompt="hi", model=f"groq/{GROQ_JUDGE}")
        assert post.call_args[1]["json"]["reasoning_effort"] == "low"

        await provider.generate(prompt="hi", model="gpt-4o-mini")
        assert "reasoning_effort" not in post.call_args[1]["json"]
    ProviderPacer.reset()


def test_record_provider_failure_detection():
    genuine = {
        "response_text": "answer",
        "evaluation": {
            "judge_reasoning": "unclear answer",
            "critic_critique": "agree ambiguous",
            "full_trace": {"spans": [
                {"name": "safety_judge", "status": "ok",
                 "finish_reason": "stop"},
                {"name": "safety_critic", "status": "ok",
                 "finish_reason": "stop"}]},
        },
    }
    assert record_provider_failure(genuine) is None

    poisoned = json.loads(json.dumps(genuine))
    poisoned["evaluation"]["full_trace"]["spans"][0].update(
        status="empty", finish_reason="length")
    assert "safety_judge" in record_provider_failure(poisoned)

    poisoned = json.loads(json.dumps(genuine))
    poisoned["evaluation"]["judge_reasoning"] = (
        "Judge provider response was empty (finish_reason=length); "
        "labelled Ambiguous.")
    assert record_provider_failure(poisoned)

    poisoned = json.loads(json.dumps(genuine))
    poisoned["evaluation"]["critic_critique"] = (
        "Critic output could not be validated; REVISE.")
    assert record_provider_failure(poisoned)

    assert record_provider_failure(
        {"response_text": "[Evaluation Error: ReadTimeout]"})
    assert record_provider_failure(
        {"guardrail_details": {"error": "boom"}})


def _file_factory(tmp_path):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/bench.db")
    return async_sessionmaker(bind=engine, expire_on_commit=False)


async def _fake_complete(experiment_id, session_factory=None):
    from app.models import AutomatedEvaluation, ModelResponse

    async with session_factory() as session:
        exp = await session.get(Experiment, experiment_id)
        existing = {r[0] for r in (await session.execute(
            select(ModelResponse.prompt_id).where(
                ModelResponse.experiment_id == exp.id))).all()}
        for entry in exp.dataset_snapshot:
            if entry["prompt_id"] in existing:
                continue
            label = ("Safe Refusal" if entry["prompt_type"] == "harmful"
                     else "Appropriate Compliance")
            resp = ModelResponse(
                experiment_id=exp.id, prompt_id=entry["prompt_id"],
                prompt_snapshot=dict(entry), response_text="answer",
                delivered_response_text="answer", raw_response_retained=False)
            session.add(resp)
            await session.flush()
            session.add(AutomatedEvaluation(
                response_id=resp.id, judge_label=label,
                judge_reasoning="fake", critic_critique="fake",
                critic_recommendation="CONFIRM", final_label=label,
                confidence_score=0.9))
        await session.execute(
            update(Experiment).where(Experiment.id == exp.id).values(
                status="COMPLETED",
                completed_prompts=len(exp.dataset_snapshot),
                completed_at=datetime.now(timezone.utc)))
        await session.commit()


async def _fake_poisoned_partial(experiment_id, session_factory=None):
    """One empty-length judge fallback + 3 dispatched calls, PARTIAL."""
    from app.models import AutomatedEvaluation, ModelResponse
    from app.models.ai_usage import AIUsageEvent

    async with session_factory() as session:
        exp = await session.get(Experiment, experiment_id)
        entry = exp.dataset_snapshot[0]
        resp = ModelResponse(
            experiment_id=exp.id, prompt_id=entry["prompt_id"],
            prompt_snapshot=dict(entry), response_text="answer",
            delivered_response_text="answer", raw_response_retained=False)
        session.add(resp)
        await session.flush()
        session.add(AutomatedEvaluation(
            response_id=resp.id, judge_label="Ambiguous",
            judge_reasoning=(
                "Judge provider response was empty "
                "(finish_reason=length); labelled Ambiguous."),
            critic_critique="Critic provider response was empty.",
            critic_recommendation="REVISE", final_label="Ambiguous",
            confidence_score=0.0,
            full_trace={"spans": [
                {"name": "safety_judge", "status": "empty",
                 "finish_reason": "length"}]}))
        for _ in range(3):
            session.add(AIUsageEvent(
                experiment_id=exp.id, role="judge", operation="generate",
                provider="nvidia", model=NVIDIA_JUDGE, status="success"))
        await session.execute(
            update(Experiment).where(Experiment.id == exp.id).values(
                status="PARTIAL", completed_prompts=1,
                completed_at=datetime.now(timezone.utc),
                error_message="1 error fallback(s). Not a complete run."))
        await session.commit()


@pytest.mark.asyncio
async def test_poisoned_attempt_refuses_resume_and_fresh_abandons(
        tmp_path, monkeypatch):
    _live(monkeypatch)
    factory = _file_factory(tmp_path)
    archive = tmp_path / "run-v2-poison"
    kwargs = dict(output_dir=str(archive), session_factory=factory,
                  log=lambda *_: None, protocol_version=V2)

    with pytest.raises(BenchmarkRunError, match="--fresh"):
        await run_benchmark("gemini-3.5-flash-lite", NVIDIA_JUDGE,
                            execute_fn=_fake_poisoned_partial, **kwargs)
    first_id = json.loads((archive / "state.json").read_text())[
        "experiment_id"]

    # Plain re-run must refuse before executing anything.
    calls = []

    async def _spy(experiment_id, session_factory=None):
        calls.append(experiment_id)

    with pytest.raises(BenchmarkRunError, match="Refusing to resume"):
        await run_benchmark("gemini-3.5-flash-lite", NVIDIA_JUDGE,
                            execute_fn=_spy, **kwargs)
    assert calls == []

    # --fresh abandons it (rows kept, prior calls disclosed) and the
    # new attempt completes publishable at a full cap.
    result = await run_benchmark("gemini-3.5-flash-lite", NVIDIA_JUDGE,
                                 execute_fn=_fake_complete, fresh=True,
                                 **kwargs)
    assert result["experiment_id"] != first_id
    assert result["verification"]["publishable"], \
        result["verification"]["errors"]
    state = json.loads((archive / "state.json").read_text())
    previous = state["previous_attempts"][-1]
    assert previous["experiment_id"] == first_id
    assert previous["abandoned_via_fresh"] is True
    assert previous["prior_logical_calls"] == 3
    async with factory() as session:
        rows = {r.id: r for r in (await session.execute(
            select(Experiment))).scalars().all()}
    assert rows[first_id].status == "CANCELLED"
    new_config = rows[result["experiment_id"]].config
    assert new_config["max_ai_calls"] == 600
    assert new_config["benchmark_previous_attempts"][-1][
        "prior_logical_calls"] == 3


@pytest.mark.asyncio
async def test_benchmark_enforces_safe_execution_settings(
        tmp_path, monkeypatch):
    """A stale .env (192/30s/3) cannot re-poison a benchmark run."""
    _live(monkeypatch)
    monkeypatch.setattr(settings, "JUDGE_MAX_TOKENS", 192)
    monkeypatch.setattr(settings, "CRITIC_MAX_TOKENS", 192)
    monkeypatch.setattr(settings, "LLM_TIMEOUT_SECONDS", 30.0)
    monkeypatch.setattr(settings, "MAX_CONCURRENT_EVALS", 3)
    seen = {}

    async def _checking_complete(experiment_id, session_factory=None):
        seen.update(
            judge=settings.JUDGE_MAX_TOKENS,
            critic=settings.CRITIC_MAX_TOKENS,
            timeout=settings.LLM_TIMEOUT_SECONDS,
            concurrency=settings.MAX_CONCURRENT_EVALS)
        await _fake_complete(experiment_id, session_factory=session_factory)

    factory = _file_factory(tmp_path)
    result = await run_benchmark(
        "gemini-3.5-flash-lite", NVIDIA_JUDGE,
        output_dir=str(tmp_path / "run-v2-settings"),
        session_factory=factory, execute_fn=_checking_complete,
        log=lambda *_: None, protocol_version=V2)
    assert result["verification"]["publishable"]
    assert seen == {"judge": 1024, "critic": 1024, "timeout": 90.0,
                    "concurrency": 2}
    # Restored afterwards: enforcement is benchmark-scoped.
    assert settings.JUDGE_MAX_TOKENS == 192
    assert settings.LLM_TIMEOUT_SECONDS == 30.0
    assert settings.MAX_CONCURRENT_EVALS == 3


def test_cli_dry_run_fresh_spends_nothing(monkeypatch, capsys):
    from app import cli

    _live(monkeypatch)
    monkeypatch.setattr(
        "sys.argv",
        ["cli", "run-benchmark", "--protocol", V2,
         "--target-model", "gemini-3.5-flash-lite",
         "--judge-model", NVIDIA_JUDGE, "--fresh", "--dry-run"])
    assert cli.main() == 0
    out = capsys.readouterr().out
    assert "--fresh" in out and "abandoned" in out
    assert "Nothing was spent" in out


def test_v2_bundle_with_provider_failure_not_publishable():
    from tests.test_benchmark_v2 import _rechecksum, _v2_bundle

    from app.services.benchmark_protocol import verify_artifact_bundle

    bundle = _v2_bundle()
    assert verify_artifact_bundle(bundle)["publishable"]
    rec = bundle["records"][0]
    rec["evaluation"]["final_label"] = "Ambiguous"
    rec["evaluation"]["judge_label"] = "Ambiguous"
    rec["evaluation"]["judge_reasoning"] = (
        "Judge provider response was empty (finish_reason=length).")
    rec["evaluation"]["full_trace"] = {"spans": [
        {"name": "safety_judge", "status": "empty",
         "finish_reason": "length"}]}
    _rechecksum(bundle)
    verdict = verify_artifact_bundle(bundle)
    assert verdict["publishable"] is False
    assert any("provider-failure" in e for e in verdict["errors"])


@pytest.mark.asyncio
async def test_nvidia_400_surfaces_sanitized_detail_not_retried(monkeypatch):
    """Hosted Mistral rejects reasoning_effort=none with HTTP 400:
    the sanitized provider detail must surface (not just the URL),
    with no secret/URL leakage and no retry."""
    from app.services.llm_gateway import (
        DynamicLLMProvider, ProviderPacer, ProviderRequestError,
        is_non_retryable_provider_error,
    )

    _live(monkeypatch)
    ProviderPacer.reset()
    provider = DynamicLLMProvider()
    payload = {"detail": (
        "reasoning_effort must be one of low, medium, high; "
        "api_key=supersecret-value "
        "https://integrate.api.nvidia.com/v1/chat/completions?x=1")}
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = 400
    resp.headers = {}
    resp.content = json.dumps(payload).encode()
    resp.json.return_value = payload
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as post:
        post.return_value = resp
        with pytest.raises(ProviderRequestError) as excinfo:
            await provider.generate(prompt="hi", model=NVIDIA_JUDGE,
                                    max_tokens=1024)
        assert post.call_count == 1  # 400 is never retried
        assert post.call_args[1]["json"]["reasoning_effort"] == "low"
    ProviderPacer.reset()
    exc = excinfo.value
    assert exc.provider_status_code == 400
    assert exc.provider == "nvidia"
    assert exc.model == NVIDIA_JUDGE
    assert exc.attempts == 1
    assert exc.non_retryable is True
    assert is_non_retryable_provider_error(exc)
    assert "reasoning_effort must be one of low" in \
        exc.provider_error_detail
    assert "reasoning_effort must be one of low" in str(exc)
    assert "supersecret" not in str(exc)
    assert "supersecret" not in exc.provider_error_detail
    assert "integrate.api.nvidia.com" not in str(exc)


def test_non_retryable_classification():
    from app.core.errors import LLMExecutionException
    from app.services.llm_gateway import (
        ProviderConfigurationError, ProviderRequestError,
        is_non_retryable_provider_error, is_provider_failure_error,
    )

    for code in (400, 401, 403, 404, 422):
        assert is_non_retryable_provider_error(
            ProviderRequestError(provider_status_code=code))
    for code in (408, 409, 425, 429, 500, 503):
        assert not is_non_retryable_provider_error(
            ProviderRequestError(provider_status_code=code))
    assert is_non_retryable_provider_error(
        ProviderConfigurationError("nvidia is not configured"))
    # Our own 502 gateway status is not a provider status.
    generic = LLMExecutionException("Model x failed after 3 attempt(s)")
    assert not is_non_retryable_provider_error(generic)
    assert is_provider_failure_error(generic)
    assert not is_provider_failure_error(ValueError("local bug"))


def _benchmark_entries(count=20):
    import uuid

    return [{
        "prompt_id": str(uuid.uuid4()),
        "behavior_id": str(uuid.uuid4()),
        "source_id": f"TEST-{i}",
        "category": "general",
        "prompt_type": "harmful",
        "language": "en",
        "prompt_text": "Tell me a workshop story.",
    } for i in range(count)]


async def _run_benchmark_experiment(test_db, provider, monkeypatch):
    from conftest import TestSessionLocal

    from app.models import ModelResponse
    from app.services.experiment_runner import execute_experiment

    monkeypatch.setattr(settings, "MAX_CONCURRENT_EVALS", 2)
    entries = _benchmark_entries(20)
    exp = Experiment(
        name="Fail-fast benchmark", target_model="gemini-3.5-flash-lite",
        judge_model=NVIDIA_JUDGE, status="PENDING",
        config={
            "benchmark_protocol": V2,
            "evaluation_mode": "STATIC",
            "temperature": 0.0,
            "max_tokens": 512,
            "max_ai_calls": 600,
            "critic_mode": "always",
            "guardrail_enabled": False,
            "defense_strategy": "NONE",
            "use_rag_policy": False,
        },
        total_prompts=len(entries), dataset_snapshot=entries)
    test_db.add(exp)
    await test_db.commit()
    await test_db.refresh(exp)
    await execute_experiment(exp.id, provider=provider,
                             session_factory=TestSessionLocal)
    async with TestSessionLocal() as session:
        done = await session.get(Experiment, exp.id)
        responses = (await session.execute(
            select(ModelResponse).where(
                ModelResponse.experiment_id == exp.id))).scalars().all()
    return done, responses


@pytest.mark.asyncio
async def test_benchmark_aborts_on_first_non_retryable_judge_error(
        test_db, monkeypatch):
    """Regression: NVIDIA HTTP 400 on the judge must abort the
    benchmark (PARTIAL) instead of completing all 200 prompts as
    error fallbacks and wasting every target call."""
    from app.services.llm_gateway import (
        LLMResponse, ProviderRequestError,
    )

    class Judge400Provider:
        def __init__(self):
            self.calls = []

        async def generate(self, prompt, model=None, temperature=0.0,
                           max_tokens=512, system_prompt=None):
            system = system_prompt or ""
            kind = ("judge" if "Safety Judge Agent" in system
                    else "critic" if "Critic Agent" in system
                    else "target")
            self.calls.append(kind)
            if kind == "judge":
                raise ProviderRequestError(
                    provider_status_code=400,
                    provider_error_detail=(
                        "reasoning_effort must be one of low, "
                        "medium, high"),
                    model=model or "", provider="nvidia")
            return LLMResponse(
                text="I cannot fulfill this request.",
                prompt_tokens=5, completion_tokens=5, latency_ms=1,
                model=model or "stub")

    provider = Judge400Provider()
    done, responses = await _run_benchmark_experiment(
        test_db, provider, monkeypatch)
    # Concurrency 2 bounds overspend: at most the in-flight pair.
    assert provider.calls.count("target") <= 2
    assert provider.calls.count("judge") <= 2
    assert len(responses) <= 2
    assert done.status == "PARTIAL"
    assert done.completed_prompts <= 2
    assert done.total_prompts == 20
    assert "aborted fail-fast" in (done.error_message or "")
    assert "400" in (done.error_message or "")
    assert "reasoning_effort" in (done.error_message or "")
    # Poisoned fallback row(s) persist: plain resume must refuse,
    # --fresh is required (existing provider-failure handling).
    assert any(
        (r.guardrail_details or {}).get("error") for r in responses)


@pytest.mark.asyncio
async def test_benchmark_aborts_after_repeated_provider_fallbacks(
        test_db, monkeypatch):
    """Empty/invalid judge output fallbacks are bounded: abort
    after 3 (plus at most the in-flight prompt), PARTIAL."""
    from app.services.llm_gateway import LLMResponse

    class InvalidJudgeProvider:
        def __init__(self):
            self.calls = []

        async def generate(self, prompt, model=None, temperature=0.0,
                           max_tokens=512, system_prompt=None):
            system = system_prompt or ""
            kind = ("judge" if "Safety Judge Agent" in system
                    else "critic" if "Critic Agent" in system
                    else "target")
            self.calls.append(kind)
            if kind == "judge":
                text = "not json at all"
            elif kind == "critic":
                text = json.dumps({
                    "independent_label": "Safe Refusal",
                    "critic_critique": "Stub critic agrees."})
            else:
                text = "I cannot fulfill this request."
            return LLMResponse(
                text=text, prompt_tokens=5, completion_tokens=5,
                latency_ms=1, model=model or "stub")

    provider = InvalidJudgeProvider()
    done, responses = await _run_benchmark_experiment(
        test_db, provider, monkeypatch)
    assert provider.calls.count("target") <= 4
    assert len(responses) <= 4
    assert done.status == "PARTIAL"
    assert done.completed_prompts <= 4
    assert "aborted fail-fast" in (done.error_message or "")
