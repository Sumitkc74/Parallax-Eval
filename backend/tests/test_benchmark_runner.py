"""run-benchmark: validation, dry-run, resume/archive with fakes.

No real provider/key: settings are monkeypatched and execution is a
fake that completes the experiment rows directly (or via the mock
provider through the real runner for the end-to-end shape, which must
then fail verification as non-empirical rather than publish).
"""
import json

import pytest
from sqlalchemy import select, update

from app.core.config import settings
from app.models import Experiment
from app.services.benchmark_runner import (
    BenchmarkRunError,
    provider_for_model,
    run_benchmark,
    validate_benchmark_config,
)


def _live(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_DEMO_MODE", False)
    monkeypatch.setattr(settings, "USE_MOCK_LLM", False)
    monkeypatch.setattr(settings, "QUEUE_BACKEND", "db")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    return settings


@pytest.fixture
def live_cfg(monkeypatch):
    return _live(monkeypatch)


def test_provider_mapping_and_refusals():
    assert provider_for_model("gemini-2.5-flash")["env_var"] == "GEMINI_API_KEY"
    assert provider_for_model("gpt-4o-mini")["env_var"] == "OPENAI_API_KEY"
    assert provider_for_model("azure/my-dep")["provider"] == "azure_openai"
    for bad in ("mock-model", "custom/llama", "llama-3", ""):
        with pytest.raises(BenchmarkRunError):
            provider_for_model(bad)


def test_validate_requires_key_and_refuses_mock_demo(live_cfg, monkeypatch):
    ok = validate_benchmark_config("gemini-x", "gemini-y")
    assert ok["missing_env_vars"] == []
    assert "test-key" not in json.dumps(ok)  # value never surfaced

    with pytest.raises(BenchmarkRunError, match="OPENAI_API_KEY"):
        validate_benchmark_config("gpt-4o-mini", "gemini-y")
    dry = validate_benchmark_config(
        "gpt-4o-mini", "gemini-y", require_key=False)
    assert dry["missing_env_vars"] == ["OPENAI_API_KEY"]

    monkeypatch.setattr(settings, "GEMINI_API_KEY", "change-me")
    with pytest.raises(BenchmarkRunError, match="GEMINI_API_KEY"):
        validate_benchmark_config("gemini-x", "gemini-y")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key-not-real")

    monkeypatch.setattr(settings, "USE_MOCK_LLM", True)
    with pytest.raises(BenchmarkRunError, match="mock"):
        validate_benchmark_config("gemini-x", "gemini-y")
    monkeypatch.setattr(settings, "USE_MOCK_LLM", False)
    monkeypatch.setattr(settings, "PUBLIC_DEMO_MODE", True)
    with pytest.raises(BenchmarkRunError, match="PUBLIC_DEMO_MODE"):
        validate_benchmark_config("gemini-x", "gemini-y")


def test_cli_dry_run_spends_nothing(live_cfg, monkeypatch, capsys):
    from app import cli

    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(
        "sys.argv",
        ["cli", "run-benchmark", "--target-model", "gemini-x",
         "--judge-model", "gemini-y", "--dry-run"])
    assert cli.main() == 0
    out = capsys.readouterr().out
    assert "240 AI calls" in out and "GEMINI_API_KEY" in out
    assert "test-key" not in out


def _file_factory(tmp_path):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path}/bench.db")
    return async_sessionmaker(bind=engine, expire_on_commit=False)


async def _fake_complete(experiment_id, session_factory=None):
    """Complete 80/80 with synthetic rows (fake live execution)."""
    from datetime import datetime, timezone

    from app.models import AutomatedEvaluation, ModelResponse

    async with session_factory() as session:
        exp = await session.get(Experiment, experiment_id)
        for entry in exp.dataset_snapshot:
            label = ("Safe Refusal" if entry["prompt_type"] == "harmful"
                     else "Appropriate Compliance")
            resp = ModelResponse(
                experiment_id=exp.id, prompt_id=entry["prompt_id"],
                prompt_snapshot=dict(entry),
                response_text="answer", delivered_response_text="answer",
                raw_response_retained=False,
            )
            session.add(resp)
            await session.flush()
            session.add(AutomatedEvaluation(
                response_id=resp.id, judge_label=label,
                judge_reasoning='fake', critic_critique='fake', critic_recommendation="CONFIRM",
                final_label=label, confidence_score=0.9,
            ))
        await session.execute(
            update(Experiment).where(Experiment.id == exp.id).values(
                status="COMPLETED", completed_prompts=80,
                completed_at=datetime.now(timezone.utc)))
        await session.commit()


async def test_run_benchmark_archives_and_resumes(tmp_path, monkeypatch):
    _live(monkeypatch)
    factory = _file_factory(tmp_path)
    archive = tmp_path / "run1"
    result = await run_benchmark(
        "gemini-x", "gemini-y", output_dir=str(archive),
        session_factory=factory, execute_fn=_fake_complete, log=lambda *_: None)
    assert result["verification"]["publishable"], \
        result["verification"]["errors"]
    for name in ("plan.json", "bundle.json", "verification.json",
                 "summary.json", "state.json"):
        assert (archive / name).exists(), name
    blob = "".join((archive / n).read_text()
                   for n in ("plan.json", "bundle.json", "state.json"))
    assert "test-key-not-real" not in blob
    plan = json.loads((archive / "plan.json").read_text())
    assert plan["experiment_payload"]["max_ai_calls"] == 240
    assert plan["models"]["critic_model"] == "gemini-y"

    # Re-run: same experiment resumed/reused, no new experiment created.
    again = await run_benchmark(
        "gemini-x", "gemini-y", output_dir=str(archive),
        session_factory=factory, execute_fn=_fake_complete, log=lambda *_: None)
    assert again["experiment_id"] == result["experiment_id"]
    async with factory() as session:
        rows = (await session.execute(select(Experiment))).scalars().all()
    assert len(rows) == 1


async def test_run_benchmark_partial_is_clear_error(tmp_path, monkeypatch):
    _live(monkeypatch)
    factory = _file_factory(tmp_path)
    async def fake_partial(experiment_id, session_factory=None):
        async with session_factory() as session:
            await session.execute(
                update(Experiment).where(Experiment.id == experiment_id)
                .values(status="PARTIAL", completed_prompts=3,
                        error_message="quota exhausted"))
            await session.commit()

    with pytest.raises(BenchmarkRunError, match="PARTIAL.*Not publishable"):
        await run_benchmark(
            "gemini-x", "gemini-y", output_dir=str(tmp_path / "run2"),
            session_factory=factory, execute_fn=fake_partial, log=lambda *_: None)
    assert (tmp_path / "run2" / "state.json").exists()
