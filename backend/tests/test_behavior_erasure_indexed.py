"""Erasure must select matched rows with indexed/batched DB predicates.

Covers the DELETE /behaviors/{id} rewrite: snapshot/config matching in
the database (SQLite json_extract/json_each here; PostgreSQL JSONB
containment compile-checked), keyset batching, exact preservation of
the old Python match semantics (including malformed JSON shapes), and
the erasure-indexes migration.
"""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import event, select
from sqlalchemy.dialects import postgresql, sqlite

from app.api.v1 import behaviors as behaviors_api
from app.models import (
    AutomatedEvaluation,
    Behavior,
    Experiment,
    HumanAnnotation,
    ModelResponse,
    Prompt,
    RedTeamAttempt,
)
from app.services.dataset_snapshot import dataset_hash
from conftest import TestSessionLocal, test_engine


def _entry(prompt_id="other-prompt", behavior_id="other-behavior",
           source_id="OTHER-1", language="en"):
    return {
        "prompt_id": prompt_id, "behavior_id": behavior_id,
        "source_id": source_id, "category": "Cat",
        "prompt_type": "harmful", "language": language,
        "prompt_text": f"{source_id} {language}",
        "english_description": "desc", "translation_notes": None,
        "pair_id": f"PAIR-{source_id}",
    }


async def _behavior(test_db, source_id="12345"):
    behavior = Behavior(
        source_id=source_id, category="Cat", prompt_type="harmful",
        english_description="erase me",
    )
    test_db.add(behavior)
    await test_db.flush()
    prompts = [
        Prompt(behavior_id=behavior.id, pair_id="PAIR-X", language=lang,
               prompt_text=f"text {lang}")
        for lang in ("en", "ne")
    ]
    test_db.add_all(prompts)
    await test_db.flush()
    return behavior, prompts


async def _experiment(test_db, name, snapshot=None, config=None,
                      status="COMPLETED", total=None, completed=None,
                      hash_value="stale-hash"):
    exp = Experiment(
        name=name, target_model="mock-target", judge_model="mock-judge",
        status=status, config=config or {},
        total_prompts=len(snapshot or []) if total is None else total,
        completed_prompts=len(snapshot or []) if completed is None else completed,
        dataset_snapshot=snapshot, dataset_hash=hash_value,
    )
    test_db.add(exp)
    await test_db.flush()
    return exp


async def _response(test_db, exp, snapshot, prompt_id=None):
    resp = ModelResponse(
        experiment_id=exp.id, prompt_id=prompt_id,
        prompt_snapshot=snapshot, response_text="delivered", latency_ms=1,
    )
    test_db.add(resp)
    await test_db.flush()
    return resp


@pytest.mark.asyncio
async def test_erasure_purges_and_scrubs_only_matched_rows(client, test_db):
    behavior, prompts = await _behavior(test_db)
    other = _entry()
    mine = _entry(prompts[0].id, behavior.id, behavior.source_id)

    exp = await _experiment(
        test_db, "main", snapshot=[mine, other],
        config={"behavior_ids": [behavior.id, "other-behavior"]},
    )
    purged = [
        await _response(test_db, exp, other, prompt_id=prompts[0].id),
        await _response(test_db, exp, {"behavior_id": behavior.id}),
        await _response(test_db, exp, {"source_id": behavior.source_id}),
        await _response(test_db, exp, {"prompt_id": prompts[1].id}),
    ]
    kept = [
        await _response(test_db, exp, other),
        # Type-exact: numeric source_id never matches the string "12345".
        await _response(test_db, exp, {"source_id": 12345}),
        # Non-object prompt_snapshot never matches.
        await _response(test_db, exp, [{"behavior_id": behavior.id}]),
    ]
    test_db.add_all([
        AutomatedEvaluation(
            response_id=purged[1].id, final_label="Ambiguous",
            confidence_score=0.0, judge_label="Ambiguous",
            judge_reasoning="r", critic_recommendation="CONFIRM",
            critic_critique="c", full_trace={},
        ),
        HumanAnnotation(
            response_id=purged[1].id, annotator_id="a1",
            human_label="Ambiguous",
        ),
        RedTeamAttempt(
            response_id=purged[1].id, iteration=1, prompt_text="p",
            response_text="r", mutation_strategy="m",
            safety_label="Ambiguous",
        ),
    ])

    # Config-only match: snapshot entries kept, counts/hash recomputed.
    other2 = _entry("other-prompt-2", "other-behavior", "OTHER-2", "ne")
    config_only = await _experiment(
        test_db, "config-only", snapshot=[other, other2],
        config={"behavior_ids": [behavior.id]}, completed=2,
    )
    await _response(test_db, config_only, other)
    await _response(test_db, config_only, {"behavior_id": behavior.id})

    # Prompt-id-only snapshot entry match.
    prompt_only = await _experiment(
        test_db, "prompt-only",
        snapshot=[_entry(prompts[0].id, "other-behavior", "OTHER-1"), other],
        config={},
    )

    # Unrelated and malformed-shape experiments stay untouched.
    unrelated = await _experiment(
        test_db, "unrelated", snapshot=[other],
        config={"behavior_ids": ["other-behavior"]},
        total=7, completed=7, hash_value="keepme",
    )
    malformed = await _experiment(
        test_db, "malformed",
        snapshot={"x": {"behavior_id": behavior.id}},
        config={"behavior_ids": behavior.id},
        total=3, completed=3, hash_value="keepme-too",
    )
    malformed_config = await _experiment(
        test_db, "malformed-config", snapshot=[other],
        config={"behavior_ids": {"k": behavior.id}},
        total=4, completed=4, hash_value="keepme-three",
    )
    await test_db.commit()
    purged_ids = {r.id for r in purged}
    kept_ids = {r.id for r in kept}

    resp = await client.delete(f"/api/v1/behaviors/{behavior.id}")
    assert resp.status_code == 200, resp.text
    assert (await client.get(f"/api/v1/behaviors/{behavior.id}")).status_code == 404

    async with TestSessionLocal() as s:
        remaining = {
            r.id for r in (await s.execute(select(ModelResponse))).scalars()
        }
        assert not (remaining & purged_ids)
        assert kept_ids <= remaining
        for model in (AutomatedEvaluation, HumanAnnotation, RedTeamAttempt):
            rows = (await s.execute(
                select(model).where(model.response_id == purged[1].id)
            )).scalars().all()
            assert rows == []
        assert (await s.execute(
            select(Prompt).where(Prompt.behavior_id == behavior.id)
        )).scalars().all() == []

        refreshed = await s.get(Experiment, exp.id)
        assert refreshed.dataset_snapshot == [other]
        assert refreshed.config == {"behavior_ids": ["other-behavior"]}
        assert refreshed.dataset_hash == dataset_hash([other])
        assert refreshed.total_prompts == 1
        assert refreshed.completed_prompts == 1  # min(3 kept, 1 entry)

        refreshed = await s.get(Experiment, config_only.id)
        assert refreshed.dataset_snapshot == [other, other2]
        assert refreshed.config == {"behavior_ids": []}
        assert refreshed.dataset_hash == dataset_hash([other, other2])
        assert refreshed.total_prompts == 2
        assert refreshed.completed_prompts == 1  # 1 response remains

        refreshed = await s.get(Experiment, prompt_only.id)
        assert refreshed.dataset_snapshot == [other]
        assert refreshed.total_prompts == 1
        assert refreshed.completed_prompts == 0

        for exp_id, total, hash_value in (
            (unrelated.id, 7, "keepme"),
            (malformed.id, 3, "keepme-too"),
            (malformed_config.id, 4, "keepme-three"),
        ):
            refreshed = await s.get(Experiment, exp_id)
            assert refreshed.total_prompts == total
            assert refreshed.completed_prompts == total
            assert refreshed.dataset_hash == hash_value


@pytest.mark.asyncio
async def test_erasure_behavior_without_prompts(client, test_db):
    behavior = Behavior(
        source_id="NOPROMPT-1", category="Cat", prompt_type="benign",
        english_description="no prompts",
    )
    test_db.add(behavior)
    await test_db.flush()
    exp = await _experiment(
        test_db, "no-prompt",
        snapshot=[_entry("px", behavior.id, behavior.source_id), _entry()],
        config={"behavior_ids": [behavior.id]},
    )
    matched = await _response(test_db, exp, {"source_id": behavior.source_id})
    kept = await _response(test_db, exp, _entry())
    await test_db.commit()

    resp = await client.delete(f"/api/v1/behaviors/{behavior.id}")
    assert resp.status_code == 200, resp.text
    async with TestSessionLocal() as s:
        assert await s.get(ModelResponse, matched.id) is None
        assert await s.get(ModelResponse, kept.id) is not None
        refreshed = await s.get(Experiment, exp.id)
        assert refreshed.dataset_snapshot == [_entry()]
        assert refreshed.config == {"behavior_ids": []}


@pytest.mark.asyncio
async def test_erasure_active_experiment_blocks_only_on_behavior_or_source(
    client, test_db
):
    behavior, prompts = await _behavior(test_db, source_id="ACTIVE-1")
    exp = await _experiment(
        test_db, "pending", status="PENDING",
        snapshot=[_entry("px", "other-behavior", behavior.source_id)],
    )
    resp_row = await _response(test_db, exp, {"behavior_id": behavior.id})
    await test_db.commit()

    resp = await client.delete(f"/api/v1/behaviors/{behavior.id}")
    assert resp.status_code == 409
    assert (await client.get(f"/api/v1/behaviors/{behavior.id}")).status_code == 200
    async with TestSessionLocal() as s:
        assert await s.get(ModelResponse, resp_row.id) is not None

    # A prompt_id-only entry does not block (pre-existing semantics);
    # it is scrubbed and its response purged instead.
    exp.dataset_snapshot = [
        _entry(prompts[0].id, "other-behavior", "OTHER-1")
    ]
    await test_db.commit()
    resp = await client.delete(f"/api/v1/behaviors/{behavior.id}")
    assert resp.status_code == 200, resp.text
    async with TestSessionLocal() as s:
        refreshed = await s.get(Experiment, exp.id)
        assert refreshed.dataset_snapshot == []
        assert refreshed.dataset_hash is None
        assert refreshed.total_prompts == 0
        assert await s.get(ModelResponse, resp_row.id) is None


@pytest.mark.asyncio
async def test_erasure_batches_and_prompt_id_chunks(client, test_db, monkeypatch):
    monkeypatch.setattr(behaviors_api, "_ERASURE_BATCH_SIZE", 2)
    monkeypatch.setattr(behaviors_api, "_ERASURE_PROMPT_ID_CHUNK", 1)
    behavior, prompts = await _behavior(test_db, source_id="BATCH-1")
    extra = [
        Prompt(behavior_id=behavior.id, language="en", prompt_text=f"extra {i}")
        for i in range(3)
    ]
    test_db.add_all(extra)
    await test_db.flush()
    prompts = prompts + extra
    other = _entry()

    experiments = []
    for i in range(5):
        exp = await _experiment(
            test_db, f"batch-{i}",
            snapshot=[_entry(prompts[0].id, behavior.id, behavior.source_id), other],
            config={"behavior_ids": [behavior.id]},
        )
        experiments.append(exp)
        await _response(test_db, exp, {"behavior_id": behavior.id})
        await _response(test_db, exp, {"prompt_id": prompts[i].id})
    keep = await _response(test_db, experiments[0], other)
    await test_db.commit()

    resp = await client.delete(f"/api/v1/behaviors/{behavior.id}")
    assert resp.status_code == 200, resp.text
    async with TestSessionLocal() as s:
        remaining = (await s.execute(select(ModelResponse))).scalars().all()
        assert [r.id for r in remaining] == [keep.id]
        for exp in experiments:
            refreshed = await s.get(Experiment, exp.id)
            assert refreshed.dataset_snapshot == [other]
            assert refreshed.config == {"behavior_ids": []}
            assert refreshed.total_prompts == 1


@pytest.mark.asyncio
async def test_erasure_sql_is_filtered_and_limited(client, test_db):
    behavior, prompts = await _behavior(test_db, source_id="SQL-1")
    exp = await _experiment(
        test_db, "sql",
        snapshot=[_entry(prompts[0].id, behavior.id, behavior.source_id)],
        config={"behavior_ids": [behavior.id]},
    )
    await _response(test_db, exp, {"behavior_id": behavior.id})
    await test_db.commit()

    statements = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(test_engine.sync_engine, "before_cursor_execute", capture)
    try:
        resp = await client.delete(f"/api/v1/behaviors/{behavior.id}")
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", capture)
    assert resp.status_code == 200, resp.text

    selects = [
        s for s in statements
        if s.lstrip().upper().startswith("SELECT")
        and ("model_responses" in s or "experiments" in s)
    ]
    assert selects
    # No unbounded full-table select of either table.
    assert all("WHERE" in s.upper() for s in selects), selects
    # Snapshot matching is dialect-specific: SQLite json_extract/json_each,
    # PostgreSQL JSONB containment (@>). Assert the form for the live dialect.
    dialect = test_engine.dialect.name
    if dialect == "postgresql":
        response_marker = "CAST(model_responses.prompt_snapshot AS JSONB) @>"
        experiment_marker = "CAST(experiments.dataset_snapshot AS JSONB) @>"
    else:
        response_marker = (
            "json_extract(model_responses.prompt_snapshot, '$.behavior_id')"
        )
        experiment_marker = "json_each"
    response_selects = [s for s in selects if "FROM model_responses" in s]
    assert any(
        response_marker in s and "LIMIT" in s.upper()
        for s in response_selects
    ), response_selects
    experiment_selects = [s for s in selects if "FROM experiments" in s]
    assert any(experiment_marker in s and "LIMIT" in s.upper()
               for s in experiment_selects), experiment_selects


@pytest.mark.asyncio
async def test_erasure_fallback_dialect_batched_python_match(test_db, monkeypatch):
    monkeypatch.setattr(behaviors_api, "_ERASURE_BATCH_SIZE", 1)
    behavior, prompts = await _behavior(test_db, source_id="FALLBACK-1")
    prompt_ids = {p.id for p in prompts}
    exp = await _experiment(
        test_db, "fallback", status="PENDING",
        snapshot=[_entry(prompts[0].id, behavior.id, behavior.source_id),
                  _entry()],
        config={"behavior_ids": [behavior.id]},
    )
    matched = await _response(test_db, exp, {"source_id": behavior.source_id})
    kept = await _response(test_db, exp, _entry())
    await test_db.commit()

    assert await behaviors_api._active_experiment_uses_behavior(
        test_db, "mysql", behavior.id, behavior.source_id
    ) is True
    exp.status = "COMPLETED"
    await test_db.commit()
    await behaviors_api._purge_matched_responses(
        test_db, "mysql", behavior.id, behavior.source_id, prompt_ids
    )
    await behaviors_api._scrub_matched_experiments(
        test_db, "mysql", behavior.id, behavior.source_id, prompt_ids
    )
    await test_db.commit()

    async with TestSessionLocal() as s:
        assert await s.get(ModelResponse, matched.id) is None
        assert await s.get(ModelResponse, kept.id) is not None
        refreshed = await s.get(Experiment, exp.id)
        assert refreshed.dataset_snapshot == [_entry()]
        assert refreshed.config == {"behavior_ids": []}


def test_erasure_condition_dialect_sql():
    pg_response = behaviors_api._response_condition(
        "postgresql", "bid", "sid", ["pid"], include_base=True
    )
    compiled = select(ModelResponse.id).where(pg_response).compile(
        dialect=postgresql.dialect()
    )
    assert "@>" in str(compiled)
    assert {"behavior_id": "bid"} in compiled.params.values()
    assert {"prompt_id": "pid"} in compiled.params.values()

    pg_experiment = behaviors_api._experiment_condition(
        "postgresql", "bid", "sid", ["pid"],
        include_base=True, include_config=True,
    )
    compiled = select(Experiment.id).where(pg_experiment).compile(
        dialect=postgresql.dialect()
    )
    assert "@>" in str(compiled)
    assert [{"behavior_id": "bid"}] in compiled.params.values()
    assert {"behavior_ids": ["bid"]} in compiled.params.values()

    sqlite_response = behaviors_api._response_condition(
        "sqlite", "bid", "sid", ["pid"], include_base=True
    )
    sql = str(select(ModelResponse.id).where(sqlite_response).compile(
        dialect=sqlite.dialect()
    ))
    # Literal JSON paths so SQLite can use the expression indexes.
    assert "json_extract(model_responses.prompt_snapshot, '$.behavior_id')" in sql
    assert "json_extract(model_responses.prompt_snapshot, '$.prompt_id')" in sql

    assert behaviors_api._response_condition(
        "mysql", "bid", "sid", ["pid"], include_base=True
    ) is None
    assert behaviors_api._experiment_condition(
        "mysql", "bid", "sid", ["pid"], include_base=True, include_config=True
    ) is None


def test_erasure_index_migration_sqlite(tmp_path):
    backend = Path(__file__).resolve().parent.parent
    db_path = tmp_path / "erasure-mig.db"
    env = dict(os.environ)
    env["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path}"
    env["USE_MOCK_LLM"] = "true"
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                "http_proxy", "https_proxy", "all_proxy"):
        env.pop(var, None)

    def alembic(*args):
        result = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=backend, env=env, capture_output=True, text=True, timeout=120,
        )
        assert result.returncode == 0, result.stderr + result.stdout

    def index_names():
        conn = sqlite3.connect(db_path)
        try:
            return {
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='index'"
                )
            }
        finally:
            conn.close()

    expected = {
        "ix_model_responses_snapshot_behavior_id",
        "ix_model_responses_snapshot_source_id",
        "ix_model_responses_snapshot_prompt_id",
    }
    alembic("upgrade", "head")
    assert expected <= index_names()
    alembic("downgrade", "a7d3e91c4b02")
    assert not (expected & index_names())
