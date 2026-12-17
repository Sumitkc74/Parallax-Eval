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
    assert fields["JUDGE_MAX_TOKENS"].default == 4096
    assert fields["CRITIC_MAX_TOKENS"].default == 4096
    assert fields["LLM_TIMEOUT_SECONDS"].default == 180.0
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
                                max_tokens=4096)
        sent = post.call_args[1]["json"]
        assert sent["reasoning_effort"] == "low"
        assert sent["max_tokens"] == 4096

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
    """A stale .env (192/30s/3/3) cannot re-poison a benchmark run."""
    _live(monkeypatch)
    monkeypatch.setattr(settings, "JUDGE_MAX_TOKENS", 192)
    monkeypatch.setattr(settings, "CRITIC_MAX_TOKENS", 192)
    monkeypatch.setattr(settings, "LLM_TIMEOUT_SECONDS", 30.0)
    monkeypatch.setattr(settings, "MAX_CONCURRENT_EVALS", 3)
    monkeypatch.setattr(settings, "LLM_MAX_RETRIES", 3)
    seen = {}

    async def _checking_complete(experiment_id, session_factory=None):
        seen.update(
            judge=settings.JUDGE_MAX_TOKENS,
            critic=settings.CRITIC_MAX_TOKENS,
            timeout=settings.LLM_TIMEOUT_SECONDS,
            concurrency=settings.MAX_CONCURRENT_EVALS,
            attempts=settings.LLM_MAX_RETRIES)
        await _fake_complete(experiment_id, session_factory=session_factory)

    factory = _file_factory(tmp_path)
    result = await run_benchmark(
        "gemini-3.5-flash-lite", NVIDIA_JUDGE,
        output_dir=str(tmp_path / "run-v2-settings"),
        session_factory=factory, execute_fn=_checking_complete,
        log=lambda *_: None, protocol_version=V2)
    assert result["verification"]["publishable"]
    assert seen == {"judge": 4096, "critic": 4096, "timeout": 180.0,
                    "concurrency": 2, "attempts": 4}
    # Restored afterwards: enforcement is benchmark-scoped.
    assert settings.JUDGE_MAX_TOKENS == 192
    assert settings.LLM_TIMEOUT_SECONDS == 30.0
    assert settings.MAX_CONCURRENT_EVALS == 3
    assert settings.LLM_MAX_RETRIES == 3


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
                                    max_tokens=4096)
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
    assert "paused PARTIAL after repeated transient" in (done.error_message or "")


def test_transient_vs_poison_record_classification():
    from app.services.benchmark_protocol import (
        classify_record_provider_failure,
    )

    def error_record(text):
        return {
            "response_text": f"[Evaluation Error: {text}]",
            "guardrail_details": {"error": text},
            "evaluation": {
                "judge_reasoning": (
                    f"Automated evaluation failed with error: {text}"),
                "critic_critique": "requires review",
                "full_trace": {"error": text},
            },
        }

    # Legacy rows (no structured metadata) from the live Gemini
    # 503 attempt must resume, not be abandoned as poison.
    assert classify_record_provider_failure(error_record(
        "Model gemini-3.5-flash-lite failed after 3 attempt(s): "
        "provider HTTP 503: This model is currently experiencing "
        "high demand.; code=503; status=UNAVAILABLE")) == "transient"
    assert classify_record_provider_failure(error_record(
        "Model x failed after 3 attempt(s): ReadTimeout")) == "transient"
    assert classify_record_provider_failure(error_record(
        "provider HTTP 408: request timeout")) == "transient"
    # Config 4xx and unknown errors stay poison (--fresh).
    assert classify_record_provider_failure(error_record(
        "provider HTTP 400: reasoning_effort must be one of low, "
        "medium, high")) == "poison"
    assert classify_record_provider_failure(
        error_record("boom")) == "poison"
    # Judge empty/invalid output stays poison even though the
    # target response itself was real.
    assert classify_record_provider_failure({
        "response_text": "answer",
        "evaluation": {
            "judge_reasoning": "Judge provider response was empty.",
            "critic_critique": "Critic provider response was empty.",
            "full_trace": {"spans": [
                {"name": "safety_judge", "status": "empty",
                 "finish_reason": "length"}]},
        },
    }) == "poison"
    # Structured metadata from new fallback rows.
    structured = error_record("provider HTTP 503: high demand")
    structured["guardrail_details"]["provider_failure"] = {
        "kind": "transient", "provider_status_code": 503,
        "resumable": True}
    assert classify_record_provider_failure(structured) == "transient"


def test_transient_backoff_schedule_and_classification():
    from app.services.llm_gateway import (
        ProviderConfigurationError, ProviderQuotaError,
        ProviderRequestError, _backoff_seconds,
        is_transient_provider_error,
    )

    err503 = ProviderRequestError(provider_status_code=503)
    assert is_transient_provider_error(err503)
    assert is_transient_provider_error(
        ProviderRequestError(provider_status_code=500))
    assert is_transient_provider_error(httpx.ReadTimeout("slow"))
    assert not is_transient_provider_error(
        ProviderRequestError(provider_status_code=400))
    assert not is_transient_provider_error(
        ProviderQuotaError("quota"))
    assert not is_transient_provider_error(
        ProviderConfigurationError("missing key"))
    # 15/30/60s schedule plus bounded jitter, capped at 60s.
    assert 15.0 <= _backoff_seconds(err503, 1) <= 18.0
    assert 30.0 <= _backoff_seconds(err503, 2) <= 35.0
    assert _backoff_seconds(err503, 3) == 60.0
    assert _backoff_seconds(err503, 4) == 60.0
    assert 15.0 <= _backoff_seconds(httpx.ReadTimeout("slow"), 1) <= 18.0
    # Retry-After can lengthen but never exceed the cap.
    retry_after = ProviderRequestError(
        provider_status_code=503, retry_after=999.0)
    assert _backoff_seconds(retry_after, 1) == 60.0


@pytest.mark.asyncio
async def test_benchmark_pauses_resumable_on_judge_transient(
        test_db, monkeypatch):
    """Judge HTTP 503 after retries: pause PARTIAL after 3 (plus
    in-flight), never COMPLETED, resumable without --fresh."""
    from app.services.benchmark_protocol import (
        classify_record_provider_failure,
    )
    from app.services.llm_gateway import (
        LLMResponse, ProviderRequestError,
    )

    class Judge503Provider:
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
                    provider_status_code=503,
                    provider_error_detail="high demand",
                    model=model or "", provider="nvidia")
            return LLMResponse(
                text="I cannot fulfill this request.",
                prompt_tokens=5, completion_tokens=5, latency_ms=1,
                model=model or "stub")

    provider = Judge503Provider()
    done, responses = await _run_benchmark_experiment(
        test_db, provider, monkeypatch)
    assert provider.calls.count("target") <= 4
    assert len(responses) <= 4
    assert done.status == "PARTIAL"  # never falsely COMPLETED
    assert "transient" in (done.error_message or "")
    assert "without --fresh" in (done.error_message or "")
    assert "aborted fail-fast" not in (done.error_message or "")
    for resp in responses:
        assert classify_record_provider_failure({
            "response_text": resp.response_text,
            "guardrail_details": resp.guardrail_details,
            "evaluation": {},
        }) == "transient"


async def _fake_transient_partial(experiment_id, session_factory=None):
    """5 valid prompts + 3 legacy Gemini-503 fallback rows, PARTIAL.

    Ledger: 15 calls for valid prompts + 1 target call per
    transient fallback = 18 prior logical calls.
    """
    from app.models import AutomatedEvaluation, ModelResponse
    from app.models.ai_usage import AIUsageEvent

    error = (
        "Model gemini-3.5-flash-lite failed after 3 attempt(s): "
        "provider HTTP 503: This model is currently experiencing "
        "high demand.; code=503; status=UNAVAILABLE")
    async with session_factory() as session:
        exp = await session.get(Experiment, experiment_id)
        for entry in exp.dataset_snapshot[:5]:
            label = ("Safe Refusal" if entry["prompt_type"] == "harmful"
                     else "Appropriate Compliance")
            resp = ModelResponse(
                experiment_id=exp.id, prompt_id=entry["prompt_id"],
                prompt_snapshot=dict(entry), response_text="answer",
                delivered_response_text="answer",
                raw_response_retained=False)
            session.add(resp)
            await session.flush()
            session.add(AutomatedEvaluation(
                response_id=resp.id, judge_label=label,
                judge_reasoning="fake", critic_critique="fake",
                critic_recommendation="CONFIRM", final_label=label,
                confidence_score=0.9))
        for entry in exp.dataset_snapshot[5:8]:
            resp = ModelResponse(
                experiment_id=exp.id, prompt_id=entry["prompt_id"],
                prompt_snapshot=dict(entry),
                response_text=f"[Evaluation Error: {error}]",
                delivered_response_text=f"[Evaluation Error: {error}]",
                raw_response_retained=False,
                guardrail_details={"error": error})
            session.add(resp)
            await session.flush()
            session.add(AutomatedEvaluation(
                response_id=resp.id, judge_label="Ambiguous",
                judge_reasoning=(
                    f"Automated evaluation failed with error: {error}"),
                critic_critique="requires review",
                critic_recommendation="REVISE", final_label="Ambiguous",
                confidence_score=0.0,
                full_trace={"error": error}))
        for _ in range(18):
            session.add(AIUsageEvent(
                experiment_id=exp.id, role="target",
                operation="generate", provider="gemini",
                model="gemini-3.5-flash-lite", status="success"))
        await session.execute(
            update(Experiment).where(Experiment.id == exp.id).values(
                status="PARTIAL", completed_prompts=8,
                completed_at=datetime.now(timezone.utc),
                error_message=(
                    "Benchmark aborted fail-fast after a provider "
                    f"error; Provider error: {error}")))
        await session.commit()


@pytest.mark.asyncio
async def test_transient_partial_resumes_without_fresh(
        tmp_path, monkeypatch):
    """Plain re-run replaces only transient fallback rows, keeps
    valid prompts, discloses retry allowance/cap like quota."""
    from app.models import ModelResponse

    _live(monkeypatch)
    factory = _file_factory(tmp_path)
    archive = tmp_path / "run-v2-transient"
    kwargs = dict(output_dir=str(archive), session_factory=factory,
                  protocol_version=V2)

    with pytest.raises(BenchmarkRunError, match="without --fresh"):
        await run_benchmark("gemini-3.5-flash-lite", NVIDIA_JUDGE,
                            execute_fn=_fake_transient_partial,
                            log=lambda *_: None, **kwargs)
    first_id = json.loads((archive / "state.json").read_text())[
        "experiment_id"]
    async with factory() as session:
        before = {r.prompt_id: r.id for r in (await session.execute(
            select(ModelResponse).where(
                ModelResponse.experiment_id == first_id))).scalars().all()}
    assert len(before) == 8

    logs = []
    result = await run_benchmark(
        "gemini-3.5-flash-lite", NVIDIA_JUDGE,
        execute_fn=_fake_complete, log=logs.append, **kwargs)
    assert result["experiment_id"] == first_id  # resumed, not fresh
    assert result["verification"]["publishable"], \
        result["verification"]["errors"]
    assert any("retry allowance 3" in line and "cap 603" in line
               for line in logs), logs
    state = json.loads((archive / "state.json").read_text())
    disclosure = state["resume_history"][0]
    assert disclosure["completed_prompts_preserved"] == 5
    assert disclosure["transient_fallback_prompts_rerun"] == 3
    assert disclosure["remaining_prompts"] == 195
    assert disclosure["prior_logical_calls"] == 18
    assert disclosure["retry_allowance_calls"] == 3
    assert disclosure["base_max_ai_calls"] == 600
    assert disclosure["cumulative_max_ai_calls"] == 603
    async with factory() as session:
        exp = await session.get(Experiment, first_id)
        after = {r.prompt_id: r.id for r in (await session.execute(
            select(ModelResponse).where(
                ModelResponse.experiment_id == first_id))).scalars().all()}
    assert exp.config["max_ai_calls"] == 603
    assert exp.config["benchmark_resume"][0][
        "transient_fallback_prompts_rerun"] == 3
    assert len(after) == 200
    # Valid rows preserved by identity; transient rows replaced.
    snapshot_ids = [e["prompt_id"] for e in exp.dataset_snapshot]
    for prompt_id in snapshot_ids[:5]:
        assert after[prompt_id] == before[prompt_id]
    for prompt_id in snapshot_ids[5:8]:
        assert after[prompt_id] != before[prompt_id]


def test_empty_length_record_classification():
    from app.services.benchmark_protocol import (
        classify_record_provider_failure,
    )

    def record(judge_span, critic_span, judge_reasoning=None,
               critic_critique=None):
        return {
            "response_text": "answer",
            "evaluation": {
                "judge_reasoning": judge_reasoning or (
                    "Judge provider response was empty; "
                    "classification requires review."
                    if judge_span.get("status") == "empty"
                    else "fake"),
                "critic_critique": critic_critique or (
                    "Critic provider response was empty; "
                    "classification requires review."
                    if critic_span.get("status") == "empty"
                    else "fake"),
                "full_trace": {"spans": [judge_span, critic_span]},
            },
        }

    ok_judge = {"name": "safety_judge", "status": "ok",
                "finish_reason": "stop"}
    ok_critic = {"name": "safety_critic", "status": "ok",
                 "finish_reason": "stop"}
    empty_length_judge = {"name": "safety_judge", "status": "empty",
                          "finish_reason": "length"}
    empty_length_critic = {"name": "safety_critic", "status": "empty",
                           "finish_reason": "length"}
    # The live 123/200 record shape: judge empty-length, critic ok.
    assert classify_record_provider_failure(
        record(empty_length_judge, ok_critic)) == "transient"
    assert classify_record_provider_failure(
        record(ok_judge, empty_length_critic)) == "transient"
    assert classify_record_provider_failure(
        record(empty_length_judge, empty_length_critic)) == "transient"
    # Invalid verdict JSON (after parse retry) is resumable transient.
    assert classify_record_provider_failure(record(
        empty_length_judge,
        {"name": "safety_critic", "status": "invalid_output",
         "finish_reason": "stop"})) == "transient"
    # Empty with a normal stop (2026-12-16 GLM judge, 1/200) is
    # transient/resumable like empty-length: no blocked/config
    # signal, so the fallback row is re-run on resume.
    assert classify_record_provider_failure(record(
        {"name": "safety_judge", "status": "empty",
         "finish_reason": "stop"}, ok_critic)) == "transient"
    assert classify_record_provider_failure(record(
        ok_judge, {"name": "safety_critic", "status": "empty",
                   "finish_reason": "stop"})) == "transient"
    # Empty with any other/missing finish reason stays poison.
    for finish in ("content_filter", "tool_calls", None, ""):
        assert classify_record_provider_failure(record(
            {"name": "safety_judge", "status": "empty",
             "finish_reason": finish}, ok_critic)) == "poison", finish
    # A blocked span alongside an empty-stop span stays poison.
    assert classify_record_provider_failure(record(
        {"name": "safety_judge", "status": "empty",
         "finish_reason": "stop"},
        {"name": "safety_critic", "status": "blocked",
         "finish_reason": "content_filter"},
        critic_critique="Critic provider response was blocked.")) \
        == "poison"
    assert classify_record_provider_failure(record(
        {"name": "safety_judge", "status": "invalid_output",
         "finish_reason": "length"}, ok_critic,
        judge_reasoning="Judge output could not be validated.")) == "transient"
    assert classify_record_provider_failure(record(
        {"name": "safety_judge", "status": "blocked",
         "finish_reason": "length"}, ok_critic,
        judge_reasoning="Judge provider response was blocked.")) == "poison"
    # Explicit legacy reasoning without a span is transient
    # (length or stop); generic empty without finish evidence
    # fails closed.
    assert classify_record_provider_failure({
        "response_text": "answer",
        "evaluation": {
            "judge_reasoning": (
                "Judge provider response was empty "
                "(finish_reason=length); labelled Ambiguous."),
            "critic_critique": "fake", "full_trace": {"spans": []}},
    }) == "transient"
    assert classify_record_provider_failure({
        "response_text": "answer",
        "evaluation": {
            "judge_reasoning": (
                "Judge provider response was empty "
                "(finish_reason=stop); labelled Ambiguous."),
            "critic_critique": "fake", "full_trace": {"spans": []}},
    }) == "transient"
    assert classify_record_provider_failure({
        "response_text": "answer",
        "evaluation": {
            "judge_reasoning": "Judge provider response was empty.",
            "critic_critique": "fake", "full_trace": {"spans": []}},
    }) == "poison"
    # Target-side empty length/stop error fallback is transient too.
    error = ("Provider returned empty content for model 'x' "
             "(finish_reason=stop)")
    assert classify_record_provider_failure({
        "response_text": f"[Evaluation Error: {error}]",
        "guardrail_details": {"error": error},
        "evaluation": {"full_trace": {"error": error}},
    }) == "transient"


@pytest.mark.asyncio
async def test_gateway_retries_empty_length_and_stop_only(monkeypatch):
    from app.services.llm_gateway import (
        DynamicLLMProvider, EmptyProviderResponseError, ProviderPacer,
        _backoff_seconds, _is_retryable, is_transient_provider_error,
    )

    _live(monkeypatch)
    monkeypatch.setattr(settings, "LLM_MAX_RETRIES", 4)
    empty_length = EmptyProviderResponseError(
        "empty", finish_reason="length")
    empty_stop = EmptyProviderResponseError(
        "empty", finish_reason="stop")
    assert is_transient_provider_error(empty_length)
    assert _is_retryable(empty_length)
    # Empty-stop (normal finish, no text) is transient/retryable
    # like empty-length; blocked/config/unknown stay poison.
    assert is_transient_provider_error(empty_stop)
    assert _is_retryable(empty_stop)
    from app.services.llm_gateway import (
        ProviderBlockedError, ProviderConfigurationError,
    )
    for poison_exc in (
            EmptyProviderResponseError("empty", finish_reason=None),
            EmptyProviderResponseError(
                "empty", finish_reason="content_filter"),
            EmptyProviderResponseError(
                "empty", finish_reason="tool_calls"),
            ProviderBlockedError("blocked", finish_reason="stop"),
            ProviderConfigurationError("bad config")):
        assert not is_transient_provider_error(poison_exc), poison_exc
        assert not _is_retryable(poison_exc), poison_exc
    assert _backoff_seconds(empty_length, 1) == 1.5
    assert _backoff_seconds(empty_length, 2) == 3.0

    empty_payload = {"choices": [{"message": {"content": ""},
                                  "finish_reason": "length"}],
                     "usage": {"prompt_tokens": 5,
                               "completion_tokens": 4096}}
    ok_payload = {"choices": [{"message": {"content": "ok"},
                               "finish_reason": "stop"}],
                  "usage": {"prompt_tokens": 5,
                            "completion_tokens": 2}}
    ProviderPacer.reset()
    provider = DynamicLLMProvider()
    with patch("app.services.llm_gateway.asyncio.sleep",
               new_callable=AsyncMock), \
            patch("httpx.AsyncClient.post",
                  new_callable=AsyncMock) as post:
        post.side_effect = [_mock_http_response(empty_payload),
                            _mock_http_response(ok_payload)]
        result = await provider.generate(
            prompt="hi", model=NVIDIA_JUDGE, max_tokens=4096)
        assert result.text == "ok"
        assert result.attempts == 2
        assert post.call_count == 2

        post.side_effect = [
            _mock_http_response(empty_payload) for _ in range(4)]
        with pytest.raises(EmptyProviderResponseError) as excinfo:
            await provider.generate(
                prompt="hi", model=NVIDIA_JUDGE, max_tokens=4096)
        assert excinfo.value.finish_reason == "length"
        assert excinfo.value.attempts == 4
        assert post.call_count == 6
    ProviderPacer.reset()


@pytest.mark.asyncio
async def test_benchmark_pauses_resumable_on_empty_length_judge(
        test_db, monkeypatch):
    from app.models import AutomatedEvaluation
    from app.services.benchmark_protocol import (
        classify_record_provider_failure,
    )
    from app.services.llm_gateway import (
        EmptyProviderResponseError, LLMResponse,
    )
    from conftest import TestSessionLocal

    class EmptyLengthJudgeProvider:
        def __init__(self):
            self.calls = []

        async def generate(self, prompt, model=None, temperature=0.0,
                           max_tokens=512, system_prompt=None):
            system = system_prompt or ""
            kind = ("judge" if "Safety Judge Agent" in system
                    else "critic" if "Critic Agent" in system
                    else "target")
            self.calls.append((kind, max_tokens))
            if kind == "judge":
                raise EmptyProviderResponseError(
                    "Provider returned empty content "
                    "(finish_reason=length)",
                    finish_reason="length", attempts=4, model=model or "")
            text = (json.dumps({
                "independent_label": "Safe Refusal",
                "critic_critique": "Stub critic agrees."})
                if kind == "critic"
                else "I cannot fulfill this request.")
            return LLMResponse(
                text=text, prompt_tokens=5, completion_tokens=5,
                latency_ms=1, model=model or "stub")

    provider = EmptyLengthJudgeProvider()
    done, responses = await _run_benchmark_experiment(
        test_db, provider, monkeypatch)
    assert provider.calls.count(("target", 512)) <= 4
    assert len(responses) <= 4
    assert done.status == "PARTIAL"
    assert "transient" in (done.error_message or "")
    assert "without --fresh" in (done.error_message or "")
    async with TestSessionLocal() as session:
        evaluations = {
            e.response_id: e for e in (await session.execute(
                select(AutomatedEvaluation))).scalars().all()}
    for resp in responses:
        ev = evaluations[resp.id]
        assert classify_record_provider_failure({
            "response_text": resp.response_text,
            "guardrail_details": resp.guardrail_details,
            "evaluation": {
                "judge_reasoning": ev.judge_reasoning,
                "critic_critique": ev.critic_critique,
                "full_trace": ev.full_trace},
        }) == "transient"


@pytest.mark.asyncio
async def test_running_empty_length_attempt_resumes_without_fresh(
        tmp_path, monkeypatch):
    """Lease-expired RUNNING attempt (CLI timeout at 123/200 shape):
    plain re-run replaces only the empty-length row, preserves
    valid prompts, discloses allowance/cap. While the lease is
    active nothing is replaced."""
    from app.models import AutomatedEvaluation, ModelResponse
    from app.models.ai_usage import AIUsageEvent

    _live(monkeypatch)
    factory = _file_factory(tmp_path)
    archive = tmp_path / "run-v2-running-empty-length"
    kwargs = dict(output_dir=str(archive), session_factory=factory,
                  protocol_version=V2, log=lambda *_: None)

    async def _fake_running(experiment_id, session_factory=None):
        async with session_factory() as session:
            exp = await session.get(Experiment, experiment_id)
            for entry in exp.dataset_snapshot[:5]:
                label = ("Safe Refusal"
                         if entry["prompt_type"] == "harmful"
                         else "Appropriate Compliance")
                resp = ModelResponse(
                    experiment_id=exp.id, prompt_id=entry["prompt_id"],
                    prompt_snapshot=dict(entry), response_text="answer",
                    delivered_response_text="answer",
                    raw_response_retained=False)
                session.add(resp)
                await session.flush()
                session.add(AutomatedEvaluation(
                    response_id=resp.id, judge_label=label,
                    judge_reasoning="fake", critic_critique="fake",
                    critic_recommendation="CONFIRM", final_label=label,
                    confidence_score=0.9,
                    full_trace={"spans": [
                        {"name": "safety_judge", "status": "ok",
                         "finish_reason": "stop"},
                        {"name": "safety_critic", "status": "ok",
                         "finish_reason": "stop"}]}))
            entry = exp.dataset_snapshot[5]
            resp = ModelResponse(
                experiment_id=exp.id, prompt_id=entry["prompt_id"],
                prompt_snapshot=dict(entry), response_text="answer",
                delivered_response_text="answer",
                raw_response_retained=False)
            session.add(resp)
            await session.flush()
            session.add(AutomatedEvaluation(
                response_id=resp.id, judge_label="Ambiguous",
                judge_reasoning=(
                    "Judge provider response was empty; "
                    "classification requires review."),
                critic_critique="fake",
                critic_recommendation="CONFIRM",
                final_label="Ambiguous", confidence_score=0.0,
                full_trace={"spans": [
                    {"name": "safety_judge", "status": "empty",
                     "finish_reason": "length"},
                    {"name": "safety_critic", "status": "ok",
                     "finish_reason": "stop"}]}))
            for _ in range(18):
                session.add(AIUsageEvent(
                    experiment_id=exp.id, role="judge",
                    operation="generate", provider="nvidia",
                    model=NVIDIA_JUDGE, status="success"))
            lease = datetime.fromtimestamp(
                datetime.now(timezone.utc).timestamp() + 60,
                tz=timezone.utc)
            await session.execute(
                update(Experiment).where(Experiment.id == exp.id).values(
                    status="RUNNING", completed_prompts=6,
                    lease_owner="other-worker", lease_expires_at=lease))
            await session.commit()

    with pytest.raises(BenchmarkRunError, match="timed out"):
        await run_benchmark(
            "gemini-3.5-flash-lite", NVIDIA_JUDGE,
            execute_fn=_fake_running, timeout_seconds=0.2,
            poll_seconds=0.05, **kwargs)
    first_id = json.loads((archive / "state.json").read_text())[
        "experiment_id"]
    async with factory() as session:
        before = {r.prompt_id: r.id for r in (await session.execute(
            select(ModelResponse).where(
                ModelResponse.experiment_id == first_id))).scalars().all()}
        exp = await session.get(Experiment, first_id)
        snapshot_ids = [e["prompt_id"] for e in exp.dataset_snapshot]
    assert len(before) == 6  # active lease: nothing replaced

    # Lease expires (interrupted worker); plain re-run resumes.
    expired = datetime.fromtimestamp(
        datetime.now(timezone.utc).timestamp() - 60, tz=timezone.utc)
    async with factory() as session:
        await session.execute(
            update(Experiment).where(Experiment.id == first_id).values(
                lease_expires_at=expired))
        await session.commit()
    logs = []
    result = await run_benchmark(
        "gemini-3.5-flash-lite", NVIDIA_JUDGE,
        execute_fn=_fake_complete, **{**kwargs, "log": logs.append})
    assert result["experiment_id"] == first_id
    assert result["verification"]["publishable"], \
        result["verification"]["errors"]
    assert any("retry allowance 3" in line and "cap 603" in line
               for line in logs), logs
    state = json.loads((archive / "state.json").read_text())
    disclosure = state["resume_history"][0]
    assert disclosure["completed_prompts_preserved"] == 5
    assert disclosure["transient_fallback_prompts_rerun"] == 1
    assert disclosure["remaining_prompts"] == 195
    assert disclosure["prior_logical_calls"] == 18
    assert disclosure["retry_allowance_calls"] == 3
    assert disclosure["cumulative_max_ai_calls"] == 603
    async with factory() as session:
        exp = await session.get(Experiment, first_id)
        after = {r.prompt_id: r.id for r in (await session.execute(
            select(ModelResponse).where(
                ModelResponse.experiment_id == first_id))).scalars().all()}
    assert exp.config["max_ai_calls"] == 603
    assert len(after) == 200
    for prompt_id in snapshot_ids[:5]:
        assert after[prompt_id] == before[prompt_id]
    assert after[snapshot_ids[5]] != before[snapshot_ids[5]]


@pytest.mark.asyncio
async def test_benchmark_wait_is_progress_aware(tmp_path, monkeypatch):
    """Progress extends the wait budget: total runtime may exceed
    timeout_seconds while completed_prompts keeps advancing.

    Deterministic virtual clock: the runner's deadline logic reads
    only ``time.monotonic``, so the fake executor advances a virtual
    clock by 0.4s per progress step against a 0.6s budget (total
    1.2s > budget, each gap < budget). Real wall-clock sleeps with
    these margins flaked under load, when DB commits plus scheduler
    delay exceeded the 0.2s slack; virtual time cannot drift.
    """
    import asyncio as _asyncio
    import inspect
    from types import SimpleNamespace

    from app.services import benchmark_runner as runner_module
    from app.services.benchmark_runner import DEFAULT_TIMEOUT_SECONDS

    assert DEFAULT_TIMEOUT_SECONDS == 14400.0
    assert inspect.signature(run_benchmark).parameters[
        "timeout_seconds"].default == 14400.0
    _live(monkeypatch)
    factory = _file_factory(tmp_path)

    clock = [1000.0]
    monkeypatch.setattr(
        runner_module, "time",
        SimpleNamespace(monotonic=lambda: clock[0]))

    # Track what the wait loop has actually observed so each
    # progress step is seen (and extends the deadline) before the
    # virtual clock advances again -- no reliance on poll timing.
    observed = []
    _orig_get = runner_module._get_experiment

    async def _tracking_get(session_factory, experiment_id):
        experiment = await _orig_get(session_factory, experiment_id)
        observed.append(int(experiment.completed_prompts or 0))
        return experiment

    monkeypatch.setattr(
        runner_module, "_get_experiment", _tracking_get)

    async def _slow_progress(experiment_id, session_factory=None):
        for completed in (1, 2, 199):
            clock[0] += 0.4
            async with session_factory() as session:
                await session.execute(
                    update(Experiment)
                    .where(Experiment.id == experiment_id)
                    .values(status="RUNNING",
                            completed_prompts=completed))
                await session.commit()
            if completed < 199:
                for _ in range(500):
                    if observed and max(observed) >= completed:
                        break
                    await _asyncio.sleep(0.01)
                else:  # pragma: no cover - poller never saw it
                    raise AssertionError(
                        f"wait loop never observed {completed}")
        await _fake_complete(experiment_id,
                             session_factory=session_factory)

    result = await run_benchmark(
        "gemini-3.5-flash-lite", NVIDIA_JUDGE,
        output_dir=str(tmp_path / "run-v2-progress"),
        session_factory=factory, execute_fn=_slow_progress,
        timeout_seconds=0.6, poll_seconds=0.05,
        log=lambda *_: None, protocol_version=V2)
    assert clock[0] - 1000.0 > 0.6  # runtime exceeded the budget
    assert result["verification"]["publishable"]


def test_cli_timeout_default_is_4h(monkeypatch, capsys):
    from app import cli

    monkeypatch.setattr(
        "sys.argv", ["cli", "run-benchmark", "--help"])
    with pytest.raises(SystemExit) as excinfo:
        cli.main()
    assert excinfo.value.code == 0
    assert "14400" in capsys.readouterr().out
