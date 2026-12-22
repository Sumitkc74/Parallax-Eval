import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select, update

from conftest import TestSessionLocal
from app.models import AutomatedEvaluation, Behavior, Experiment, ModelResponse, Prompt
from app.services.dataset_snapshot import build_snapshot, dataset_hash, snapshot_for_config
from app.services.experiment_runner import execute_experiment
from app.services.llm_gateway import MockLLMProvider
from app.services.worker_supervisor import supervisor


async def _one_behavior_config(test_db):
    behavior = (await test_db.execute(select(Behavior).limit(1))).scalar_one()
    config = {
        "languages": ["en", "ne"],
        "prompt_types": [behavior.prompt_type],
        "behavior_ids": [behavior.id],
        "temperature": 0.0,
        "max_tokens": 128,
    }
    return behavior, config


async def _make_experiment(test_db, config, **kw):
    entries, digest = await snapshot_for_config(test_db, config)
    exp = Experiment(
        name=kw.pop("name", "Snapshot Test"),
        target_model="mock-target",
        judge_model="mock-judge",
        status=kw.pop("status", "PENDING"),
        config=config,
        total_prompts=len(entries),
        completed_prompts=0,
        dataset_hash=digest,
        dataset_snapshot=entries,
        **kw,
    )
    test_db.add(exp)
    await test_db.commit()
    await test_db.refresh(exp)
    return exp, entries


def test_dataset_hash_determinism_and_change():
    a = [{"prompt_id": "1", "source_id": "S1", "language": "en", "prompt_text": "x"}]
    b = [{"prompt_text": "x", "language": "en", "source_id": "S1", "prompt_id": "1"}]
    assert dataset_hash(a) == dataset_hash(b)
    changed = [dict(a[0], prompt_text="y")]
    assert dataset_hash(a) != dataset_hash(changed)


@pytest.mark.asyncio
async def test_snapshot_immune_to_edit_add_delete(test_db):
    behavior, config = await _one_behavior_config(test_db)
    exp, entries = await _make_experiment(test_db, config)
    assert entries
    original_texts = {e["prompt_id"]: e["prompt_text"] for e in entries}

    # Edit one prompt, delete another (or same set), add a new prompt.
    prompts = (await test_db.execute(
        select(Prompt).where(Prompt.behavior_id == behavior.id)
    )).scalars().all()
    prompts[0].prompt_text = "EDITED AFTER CREATION"
    deleted_id = prompts[-1].id
    await test_db.delete(prompts[-1])
    test_db.add(Prompt(behavior_id=behavior.id, language="en", prompt_text="ADDED AFTER CREATION"))
    await test_db.commit()

    await execute_experiment(exp.id, provider=MockLLMProvider(), session_factory=TestSessionLocal)

    async with TestSessionLocal() as s:
        done = await s.get(Experiment, exp.id)
        assert done.status == "COMPLETED"
        responses = (await s.execute(
            select(ModelResponse).where(ModelResponse.experiment_id == exp.id)
        )).scalars().all()
    assert len(responses) == len(entries)
    seen = {r.prompt_snapshot["prompt_id"]: r for r in responses}
    assert set(seen) == set(original_texts)
    for pid, r in seen.items():
        assert r.prompt_snapshot["prompt_text"] == original_texts[pid]
    assert seen[deleted_id].prompt_id is None  # SET NULL, history preserved


@pytest.mark.asyncio
async def test_clone_copies_dataset_hash(client):
    payload = {
        "name": "Clone Hash",
        "target_model": "mock-target",
        "judge_model": "mock-judge",
        "languages": ["en"],
        "prompt_types": ["benign"],
    }
    created = (await client.post("/api/v1/experiments", json=payload)).json()
    assert created["dataset_hash"]
    assert created["dataset_prompt_count"] > 0
    clone = (await client.post(f"/api/v1/experiments/{created['id']}/clone")).json()
    assert clone["dataset_hash"] == created["dataset_hash"]
    assert clone["dataset_prompt_count"] == created["dataset_prompt_count"]


@pytest.mark.asyncio
async def test_pending_survives_restart_via_worker(test_db):
    _, config = await _one_behavior_config(test_db)
    exp, entries = await _make_experiment(test_db, config)
    # Simulate restart: a fresh worker pass picks the PENDING row up.
    started = await supervisor.run_once(TestSessionLocal, execute_experiment)
    assert started >= 1
    async with TestSessionLocal() as s:
        done = await s.get(Experiment, exp.id)
        assert done.status == "COMPLETED"
        count = len((await s.execute(
            select(ModelResponse).where(ModelResponse.experiment_id == exp.id)
        )).scalars().all())
    assert count == len(entries)


@pytest.mark.asyncio
async def test_expired_lease_resumes_without_duplicates(test_db):
    _, config = await _one_behavior_config(test_db)
    exp, entries = await _make_experiment(
        test_db, config, status="RUNNING",
        lease_owner="dead-worker",
        lease_expires_at=datetime.now(timezone.utc) - timedelta(minutes=5),
    )
    first = entries[0]
    resp = ModelResponse(
        experiment_id=exp.id, prompt_id=first["prompt_id"], prompt_snapshot=dict(first),
        response_text="already done", latency_ms=1,
    )
    test_db.add(resp)
    await test_db.flush()
    test_db.add(AutomatedEvaluation(
        response_id=resp.id, final_label="Ambiguous", confidence_score=0.0,
        judge_label="Ambiguous", judge_reasoning="x",
        critic_recommendation="REVISE", critic_critique="x", full_trace={},
    ))
    await test_db.commit()

    await execute_experiment(exp.id, provider=MockLLMProvider(), session_factory=TestSessionLocal)
    # Second run is a no-op (terminal), still no duplicates.
    await execute_experiment(exp.id, provider=MockLLMProvider(), session_factory=TestSessionLocal)

    async with TestSessionLocal() as s:
        responses = (await s.execute(
            select(ModelResponse).where(ModelResponse.experiment_id == exp.id)
        )).scalars().all()
        done = await s.get(Experiment, exp.id)
    assert done.status == "COMPLETED"
    assert len(responses) == len(entries)
    assert len({r.prompt_snapshot["prompt_id"] for r in responses}) == len(entries)


@pytest.mark.asyncio
async def test_db_cancellation_not_overwritten(test_db):
    _, config = await _one_behavior_config(test_db)
    config["languages"] = ["en"]
    exp, entries = await _make_experiment(test_db, config)

    class CancellingProvider(MockLLMProvider):
        async def generate(self, **kwargs):
            async with TestSessionLocal() as s:
                await s.execute(
                    update(Experiment).where(Experiment.id == exp.id)
                    .values(status="CANCELLED", lease_owner=None, lease_expires_at=None)
                )
                await s.commit()
            return await super().generate(**kwargs)

    await execute_experiment(exp.id, provider=CancellingProvider(), session_factory=TestSessionLocal)
    async with TestSessionLocal() as s:
        done = await s.get(Experiment, exp.id)
    assert done.status == "CANCELLED"


@pytest.mark.asyncio
async def test_recovered_custom_key_job_requeues_not_fails(test_db):
    _, config = await _one_behavior_config(test_db)
    config["custom_api_key_configured"] = True
    config["custom_base_url"] = "http://localhost:11434/v1"
    exp, _ = await _make_experiment(test_db, config)
    await supervisor.run_once(TestSessionLocal, execute_experiment)
    async with TestSessionLocal() as s:
        done = await s.get(Experiment, exp.id)
    # Missing transient key on this replica requeues for the creator
    # replica instead of terminally failing.
    assert done.status == "PENDING"
    assert "requeued" in (done.error_message or "")


def test_alembic_upgrade_and_check(tmp_path):
    backend = Path(__file__).resolve().parent.parent
    db_path = tmp_path / "mig.db"
    env = dict(os.environ)
    env["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path}"
    env["USE_MOCK_LLM"] = "true"
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(var, None)
    up = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend, env=env, capture_output=True, text=True, timeout=120,
    )
    assert up.returncode == 0, up.stderr
    check = subprocess.run(
        [sys.executable, "-m", "alembic", "check"],
        cwd=backend, env=env, capture_output=True, text=True, timeout=120,
    )
    assert check.returncode == 0, check.stderr + check.stdout
    import sqlite3
    conn = sqlite3.connect(db_path)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "red_team_attempts" in tables
    exp_cols = {r[1] for r in conn.execute("PRAGMA table_info(experiments)")}
    assert {"dataset_hash", "dataset_snapshot", "lease_owner", "lease_expires_at", "attempt_count"} <= exp_cols
    prompt_cols = {r[1] for r in conn.execute("PRAGMA table_info(prompts)")}
    assert "pair_id" in prompt_cols
    resp_cols = {r[1] for r in conn.execute("PRAGMA table_info(model_responses)")}
    assert {"guardrail_intervened", "guardrail_details", "prompt_snapshot"} <= resp_cols



def _alembic_env(database_url):
    env = dict(os.environ)
    env["DATABASE_URL"] = database_url
    env["USE_MOCK_LLM"] = "true"
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                "http_proxy", "https_proxy", "all_proxy"):
        env.pop(var, None)
    return env


def test_alembic_url_with_percent_escapes(tmp_path):
    # 2026-12-22 review: a %20 in the SQLite URL (and likewise
    # percent-encoded credentials) died in ConfigParser
    # interpolation when env.py routed the URL through
    # set_main_option. The URL now goes directly to SQLAlchemy.
    # Where the file lands is SQLAlchemy's path handling, not
    # this fix: pinned 2.0 treats a SQLite path literally
    # ("my%20db"), 2.1 percent-decodes it ("my db"). Accept
    # either location; the regression is that migration runs
    # at all instead of dying on interpolation.
    backend = Path(__file__).resolve().parent.parent
    pct_dir = tmp_path / "my%20db"
    pct_dir.mkdir()
    decoded_dir = tmp_path / "my db"
    decoded_dir.mkdir()
    db_path = pct_dir / "mig.db"
    url = f"sqlite+aiosqlite:///{db_path}"
    assert "%20" in url
    up = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend, env=_alembic_env(url),
        capture_output=True, text=True, timeout=120,
    )
    assert up.returncode == 0, up.stderr
    assert "interpolation" not in up.stderr
    assert db_path.exists() or (decoded_dir / "mig.db").exists()


def test_alembic_percent_encoded_credentials_not_interpolated():
    # env.py must never route DATABASE_URL through ConfigParser:
    # percent-encoded credentials (p%40ss%25word) are valid URL
    # escapes SQLAlchemy decodes, but ConfigParser raised
    # "invalid interpolation syntax" on them.
    from sqlalchemy.engine import make_url
    url = make_url(
        "postgresql+asyncpg://user:p%40ss%25word"
        "@localhost:5432/parallax")
    assert url.password == "p@ss%word"
    env_py = (Path(__file__).resolve().parent.parent
              / "alembic" / "env.py").read_text(encoding="utf-8")
    assert "config.set_main_option" not in env_py
    assert "config.get_main_option" not in env_py
    assert "settings.DATABASE_URL" in env_py
