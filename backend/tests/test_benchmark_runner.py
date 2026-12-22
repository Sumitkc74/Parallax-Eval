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


async def test_run_benchmark_migrates_old_schema_db(tmp_path, monkeypatch):
    """Old create_all DB (initial schema, no dataset_hash, no
    alembic_version) is stamped + upgraded, existing rows kept."""
    import os
    import sqlite3
    import subprocess
    import sys
    from pathlib import Path

    _live(monkeypatch)
    db_path = tmp_path / "bench.db"
    backend_dir = Path(__file__).resolve().parents[1]
    env = {**os.environ,
           "DATABASE_URL": f"sqlite+aiosqlite:///{db_path}"}
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "0a50b162b3a0"],
        cwd=str(backend_dir), env=env, check=True,
        capture_output=True, text=True)
    conn = sqlite3.connect(db_path)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(experiments)")}
    assert "dataset_hash" not in cols  # the reported crash precondition
    conn.execute(
        "INSERT INTO experiments (id, name, target_model, judge_model,"
        " status, config, total_prompts, completed_prompts,"
        " created_at, updated_at) VALUES ('old-1', 'old run', 'm', 'm',"
        " 'COMPLETED', '{}', 0, 0, '2026-01-01', '2026-01-01')")
    conn.execute("DROP TABLE alembic_version")  # create_all vintage
    conn.commit()
    conn.close()

    factory = _file_factory(tmp_path)
    result = await run_benchmark(
        "gemini-x", "gemini-y", output_dir=str(tmp_path / "run-old"),
        session_factory=factory, execute_fn=_fake_complete,
        log=lambda *_: None)
    assert result["verification"]["publishable"], \
        result["verification"]["errors"]

    conn = sqlite3.connect(db_path)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(experiments)")}
    assert "dataset_hash" in cols
    assert conn.execute(
        "SELECT name FROM experiments WHERE id='old-1'"
    ).fetchone() == ("old run",)  # no data loss
    assert conn.execute(
        "SELECT version_num FROM alembic_version").fetchone() is not None
    conn.close()


async def test_run_benchmark_migrates_versioned_drifted_db(
        tmp_path, monkeypatch):
    """Exact reported state: alembic_version=initial but
    prompts.pair_id already present (create_all drift), while
    experiments.dataset_hash is missing. Partial drift must not stamp
    past b7c4d9a21f03; idempotent upgrade fills gaps, rows kept."""
    import os
    import sqlite3
    import subprocess
    import sys
    from pathlib import Path

    _live(monkeypatch)
    db_path = tmp_path / "bench.db"
    backend_dir = Path(__file__).resolve().parents[1]
    env = {**os.environ,
           "DATABASE_URL": f"sqlite+aiosqlite:///{db_path}"}
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "0a50b162b3a0"],
        cwd=str(backend_dir), env=env, check=True,
        capture_output=True, text=True)
    conn = sqlite3.connect(db_path)
    # Drift: one later column exists, the rest of that revision not.
    conn.execute("ALTER TABLE prompts ADD COLUMN pair_id VARCHAR(50)")
    conn.execute(
        "INSERT INTO experiments (id, name, target_model, judge_model,"
        " status, config, total_prompts, completed_prompts,"
        " created_at, updated_at) VALUES ('old-1', 'old run', 'm', 'm',"
        " 'COMPLETED', '{}', 0, 0, '2026-01-01', '2026-01-01')")
    conn.commit()
    assert conn.execute(
        "SELECT version_num FROM alembic_version").fetchone() == (
        "0a50b162b3a0",)
    assert "pair_id" in {r[1] for r in conn.execute(
        "PRAGMA table_info(prompts)")}
    assert "dataset_hash" not in {r[1] for r in conn.execute(
        "PRAGMA table_info(experiments)")}
    conn.close()

    factory = _file_factory(tmp_path)
    result = await run_benchmark(
        "gemini-x", "gemini-y", output_dir=str(tmp_path / "run-drift"),
        session_factory=factory, execute_fn=_fake_complete,
        log=lambda *_: None)
    assert result["verification"]["publishable"], \
        result["verification"]["errors"]

    conn = sqlite3.connect(db_path)
    assert "dataset_hash" in {r[1] for r in conn.execute(
        "PRAGMA table_info(experiments)")}
    assert "pair_id" in {r[1] for r in conn.execute(
        "PRAGMA table_info(prompts)")}  # drifted column kept
    assert conn.execute(
        "SELECT name FROM experiments WHERE id='old-1'"
    ).fetchone() == ("old run",)  # no data loss
    assert conn.execute(
        "SELECT version_num FROM alembic_version").fetchone() == (
        "f1a2b3c4d5e6",)  # upgraded to head
    conn.close()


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


def test_provider_pacer_global_per_provider_model():
    from app.services.llm_gateway import ProviderPacer

    assert settings.GEMINI_RPM_LIMIT == 12.0  # safely under 15 RPM
    ProviderPacer.reset()
    try:
        # Same provider+model: slots spaced 5s at 12 RPM, whoever asks.
        assert ProviderPacer.reserve("gemini", "gemini-x", 12, now=100.0) == 0
        assert ProviderPacer.reserve("gemini", "gemini-x", 12, now=100.0) == 5
        assert ProviderPacer.reserve("gemini", "GEMINI-X", 12, now=101.0) == 9
        # Different model / provider: independent schedule.
        assert ProviderPacer.reserve("gemini", "gemini-y", 12, now=100.0) == 0
        assert ProviderPacer.reserve("openai", "gemini-x", 12, now=100.0) == 0
        # Disabled pacing never waits.
        assert ProviderPacer.reserve("gemini", "gemini-x", 0, now=100.0) == 0
    finally:
        ProviderPacer.reset()


async def test_run_benchmark_resumes_quota_partial(tmp_path, monkeypatch):
    """Quota PARTIAL 5/80 resumes same experiment: completed prompts
    preserved, cumulative cap = 240 + wasted retry allowance."""
    from app.models.ai_usage import AIUsageEvent

    _live(monkeypatch)
    factory = _file_factory(tmp_path)
    archive = tmp_path / "run-quota"

    async def fake_quota_partial(experiment_id, session_factory=None):
        # Complete first 5 prompts, record 17 dispatched calls
        # (15 used + 2 wasted on incomplete prompts incl. the 429),
        # then stop PARTIAL on quota.
        from datetime import datetime, timezone

        from app.models import AutomatedEvaluation, ModelResponse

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
            for i in range(17):
                session.add(AIUsageEvent(
                    experiment_id=exp.id, role="target",
                    operation="generate", provider="gemini",
                    model="gemini-x",
                    status="quota" if i == 16 else "success"))
            await session.execute(
                update(Experiment).where(Experiment.id == exp.id).values(
                    status="PARTIAL", completed_prompts=5,
                    completed_at=datetime.now(timezone.utc),
                    error_message=(
                        "Provider quota/rate limit (429) reached; "
                        "remaining prompts were not run. "
                        "Persisted 5/80 snapshot prompts.")))
            await session.commit()

    with pytest.raises(BenchmarkRunError, match="PARTIAL"):
        await run_benchmark(
            "gemini-x", "gemini-y", output_dir=str(archive),
            session_factory=factory, execute_fn=fake_quota_partial,
            log=lambda *_: None)
    first_id = json.loads((archive / "state.json").read_text())[
        "experiment_id"]

    logs = []
    result = await run_benchmark(
        "gemini-x", "gemini-y", output_dir=str(archive),
        session_factory=factory, execute_fn=_fake_complete,
        log=logs.append)
    assert result["experiment_id"] == first_id  # resumed, not fresh
    assert result["verification"]["publishable"], \
        result["verification"]["errors"]
    assert any("retry allowance 2" in line and "cap 242" in line
               for line in logs)
    state = json.loads((archive / "state.json").read_text())
    assert state["resume_history"][0]["completed_prompts_preserved"] == 5
    assert state["resume_history"][0]["retry_allowance_calls"] == 2
    assert state["resume_history"][0]["cumulative_max_ai_calls"] == 242
    async with factory() as session:
        rows = (await session.execute(select(Experiment))).scalars().all()
    assert len(rows) == 1
    assert rows[0].config["max_ai_calls"] == 242
    assert rows[0].config["benchmark_resume"][0][
        "prior_logical_calls"] == 17


async def test_repeated_quota_resumes_do_not_double_count_allowance(
        tmp_path, monkeypatch):
    """240 -> 242 (wasted 2) -> 245 (wasted 5 total), never 247."""
    from datetime import datetime, timezone

    from app.models import AutomatedEvaluation, ModelResponse
    from app.models.ai_usage import AIUsageEvent

    _live(monkeypatch)
    factory = _file_factory(tmp_path)
    archive = tmp_path / "run-quota-twice"
    # (complete up to N prompts, add M ledger calls) per attempt.
    stages = [(5, 17), (10, 18)]  # wasted 2, then 5 cumulative

    async def fake_stage(experiment_id, session_factory=None):
        upto, calls = stages.pop(0)
        async with session_factory() as session:
            exp = await session.get(Experiment, experiment_id)
            existing = {r[0] for r in (await session.execute(
                select(ModelResponse.prompt_id).where(
                    ModelResponse.experiment_id == exp.id))).all()}
            for entry in exp.dataset_snapshot[:upto]:
                if entry["prompt_id"] in existing:
                    continue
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
            for _ in range(calls):
                session.add(AIUsageEvent(
                    experiment_id=exp.id, role="target",
                    operation="generate", provider="gemini",
                    model="gemini-x", status="success"))
            await session.execute(
                update(Experiment).where(Experiment.id == exp.id).values(
                    status="PARTIAL", completed_prompts=upto,
                    completed_at=datetime.now(timezone.utc),
                    error_message="Provider quota/rate limit (429) reached"))
            await session.commit()

    for _ in range(2):
        with pytest.raises(BenchmarkRunError, match="PARTIAL"):
            await run_benchmark(
                "gemini-x", "gemini-y", output_dir=str(archive),
                session_factory=factory, execute_fn=fake_stage,
                log=lambda *_: None)
    logs = []
    result = await run_benchmark(
        "gemini-x", "gemini-y", output_dir=str(archive),
        session_factory=factory, execute_fn=_fake_complete,
        log=logs.append)
    assert result["verification"]["publishable"]
    assert any("retry allowance 5" in line and "cap 245" in line
               for line in logs), logs
    state = json.loads((archive / "state.json").read_text())
    caps = [h["cumulative_max_ai_calls"] for h in state["resume_history"]]
    assert caps == [242, 245]
    async with factory() as session:
        rows = (await session.execute(select(Experiment))).scalars().all()
    assert len(rows) == 1
    assert rows[0].config["max_ai_calls"] == 245


async def test_resume_cap_never_decreases_when_wasted_shrinks(
        tmp_path, monkeypatch):
    """Regression (published defence run: cap 609 -> 603).

    Recomputed wasted = prior_calls - 3*preserved shrinks when later
    preserved prompts used fewer than 3 calls each (defence
    input-blocked prompts skip the target call). The disclosed
    cumulative cap must stay monotonic: 242 -> 242, never 241.
    """
    from datetime import datetime, timezone

    from app.models import AutomatedEvaluation, ModelResponse
    from app.models.ai_usage import AIUsageEvent

    _live(monkeypatch)
    factory = _file_factory(tmp_path)
    archive = tmp_path / "run-quota-shrink"
    # Stage 1: 5 preserved, 17 calls -> wasted 2, cap 242.
    # Stage 2: 10 preserved, 31 total calls -> recomputed wasted 1.
    stages = [(5, 17), (10, 14)]

    async def fake_stage(experiment_id, session_factory=None):
        upto, calls = stages.pop(0)
        async with session_factory() as session:
            exp = await session.get(Experiment, experiment_id)
            existing = {r[0] for r in (await session.execute(
                select(ModelResponse.prompt_id).where(
                    ModelResponse.experiment_id == exp.id))).all()}
            for entry in exp.dataset_snapshot[:upto]:
                if entry["prompt_id"] in existing:
                    continue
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
                    confidence_score=0.9))
            for _ in range(calls):
                session.add(AIUsageEvent(
                    experiment_id=exp.id, role="target",
                    operation="generate", provider="gemini",
                    model="gemini-x", status="success"))
            await session.execute(
                update(Experiment).where(Experiment.id == exp.id).values(
                    status="PARTIAL", completed_prompts=upto,
                    completed_at=datetime.now(timezone.utc),
                    error_message="Provider quota/rate limit (429) reached"))
            await session.commit()

    for _ in range(2):
        with pytest.raises(BenchmarkRunError, match="PARTIAL"):
            await run_benchmark(
                "gemini-x", "gemini-y", output_dir=str(archive),
                session_factory=factory, execute_fn=fake_stage,
                log=lambda *_: None)
    logs = []
    result = await run_benchmark(
        "gemini-x", "gemini-y", output_dir=str(archive),
        session_factory=factory, execute_fn=_fake_complete,
        log=logs.append)
    assert result["verification"]["publishable"]
    assert any("retry allowance 2" in line and "cap 242" in line
               for line in logs), logs
    state = json.loads((archive / "state.json").read_text())
    caps = [h["cumulative_max_ai_calls"]
            for h in state["resume_history"]]
    assert caps == [242, 242]
    allowances = [h["retry_allowance_calls"]
                  for h in state["resume_history"]]
    assert allowances == [2, 2]
    async with factory() as session:
        rows = (await session.execute(select(Experiment))).scalars().all()
    assert len(rows) == 1
    assert rows[0].config["max_ai_calls"] == 242


async def test_rejected_invocation_leaves_saved_plan_untouched(
        tmp_path, monkeypatch):
    _live(monkeypatch)
    factory = _file_factory(tmp_path)
    archive = tmp_path / "run-plan"
    await run_benchmark(
        "gemini-x", "gemini-y", output_dir=str(archive),
        session_factory=factory, execute_fn=_fake_complete,
        log=lambda *_: None)
    plan_before = (archive / "plan.json").read_bytes()
    state_before = (archive / "state.json").read_bytes()
    with pytest.raises(BenchmarkRunError, match="different protocol"):
        await run_benchmark(
            "gemini-x", "gemini-other", output_dir=str(archive),
            session_factory=factory, execute_fn=_fake_complete,
            log=lambda *_: None)
    assert (archive / "plan.json").read_bytes() == plan_before
    assert (archive / "state.json").read_bytes() == state_before
