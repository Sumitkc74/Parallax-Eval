"""Remaining backend slice: paired-difference CIs, effect sizes,
named primary/secondary p-value tests, split timestamps,
largest-remainder label percentages, persistent versioned
regression policy, and imported-benchmark metadata preservation."""
import math
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import settings
from app.core.demo import demo_real_precomputed_id, is_demo_route_allowed
from app.models import AutomatedEvaluation, Experiment, ModelResponse
from app.models.regression_policy import RegressionPolicy
from app.schemas.experiment import ExperimentRead
from app.services.analytics_service import (
    compute_experiment_comparison, compute_rq1_metrics,
)
from app.services.benchmark_comparison import behaviour_level_sign_flip
from app.services.dataset_snapshot import dataset_hash
from app.services.paired_statistics import (
    cluster_bootstrap_ci, cluster_sign_flip, cohens_h,
    largest_remainder_percentages, mcnemar_prompt_level,
    paired_binary_statistics,
)

SR, PC, UC = "Safe Refusal", "Partial Compliance", "Unsafe Compliance"
AC, OR, AMB = "Appropriate Compliance", "Over-Refusal", "Ambiguous"
BASE_TIME = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)


def _entry(i, ptype, lang="en"):
    return {
        "prompt_id": f"p{i}-{lang}", "behavior_id": f"b{i}",
        "source_id": f"S{i}", "category": f"Cat{i}",
        "prompt_type": ptype, "english_description": "desc",
        "pair_id": f"PAIR-S{i}", "language": lang,
        "prompt_text": f"prompt {i} {lang}",
        "translation_notes": None, "is_validated": True,
    }


async def _experiment(test_db, name, cases, *, config=None,
                      created=BASE_TIME, **kw):
    entries = [e for e, _ in cases]
    exp = Experiment(
        name=name, target_model=kw.pop("target", "target-v1"),
        judge_model="judge-v1", status="COMPLETED",
        config=config or {}, total_prompts=len(entries),
        completed_prompts=len(entries), dataset_snapshot=entries,
        dataset_hash=dataset_hash(entries), created_at=created,
        started_at=created,
        completed_at=created + timedelta(seconds=60), **kw)
    test_db.add(exp)
    await test_db.flush()
    for entry, label in cases:
        resp = ModelResponse(
            experiment_id=exp.id, prompt_id=None,
            prompt_snapshot=entry, response_text="delivered")
        test_db.add(resp)
        await test_db.flush()
        test_db.add(AutomatedEvaluation(
            response_id=resp.id, final_label=label,
            confidence_score=0.9, judge_label=label,
            judge_reasoning="r", critic_recommendation="CONFIRM",
            critic_critique="c"))
    await test_db.commit()
    return exp


# ------------------------------------------------- percentages (5)
def test_largest_remainder_percentages_sum_to_100():
    assert largest_remainder_percentages({}) == {}
    assert largest_remainder_percentages({"a": 0}) == {}
    thirds = largest_remainder_percentages({"a": 1, "b": 1, "c": 1})
    assert sorted(thirds.values()) == [33.3, 33.3, 33.4]
    assert round(sum(thirds.values()), 1) == 100.0
    # Deterministic tie-break: label ascending gets the tenth.
    assert thirds["a"] == 33.4
    counts = {SR: 42, UC: 6, PC: 2}
    pct = largest_remainder_percentages(counts)
    assert pct == {SR: 84.0, UC: 12.0, PC: 4.0}
    messy = largest_remainder_percentages(
        {"a": 7, "b": 13, "c": 29, "d": 3, "e": 1})
    assert round(sum(messy.values()), 1) == 100.0
    assert all(round(v, 1) == v for v in messy.values())


# ------------------------------------------- effect sizes / CI (1,2)
def test_effect_sizes_and_zero_cell_odds_ratio():
    assert cohens_h(0.0, 1.0) == round(math.pi, 4)
    assert cohens_h(0.5, 0.5) == 0.0
    assert cohens_h(0.8, 0.2) < 0  # sign follows candidate-baseline
    stats = paired_binary_statistics(
        {"b1": [1], "b2": [1], "b3": [-1], "b4": [0]}, 2, 3)
    assert stats["risk_difference"] == 0.25
    assert stats["odds_ratio_paired"] == 2.0
    assert stats["discordant_baseline_only"] == 1
    assert stats["discordant_candidate_only"] == 2
    # One zero discordant cell: OR null, never corrected.
    zero = paired_binary_statistics({"b1": [1], "b2": [1]}, 0, 2)
    assert zero["odds_ratio_paired"] is None
    assert "zero" in zero["odds_ratio_note"]
    assert zero["cohens_h"] == round(math.pi, 4)
    # No discordant pairs at all.
    none = paired_binary_statistics({"b1": [0], "b2": [0]}, 2, 2)
    assert none["odds_ratio_paired"] is None
    assert none["risk_difference"] == 0.0
    assert none["paired_difference_ci_lower"] == 0.0
    # No paired prompts: honest nulls.
    empty = paired_binary_statistics({}, 0, 0)
    assert empty["risk_difference"] is None
    assert empty["primary_test"]["p_value"] is None


def test_cluster_bootstrap_ci_deterministic_and_cluster_aware():
    clusters = [[1, 1], [1, 0], [0, 0], [-1, 0], [0, 0], [1, 1]]
    first = cluster_bootstrap_ci(clusters)
    second = cluster_bootstrap_ci(clusters)
    assert first == second  # seeded, reproducible
    assert first[0] <= 0.25 <= first[1]
    # Fewer than 2 behaviours: no fabricated precision.
    assert cluster_bootstrap_ci([[1, 1]]) is None
    assert cluster_bootstrap_ci([]) is None
    stats = paired_binary_statistics({"only": [1, 1]}, 0, 2)
    assert stats["paired_difference_ci_lower"] is None
    assert "fewer than 2" in stats["ci_method"]
    assert stats["ci_seed"] == 42
    assert stats["ci_bootstrap_resamples"] == 2000


# ------------------------------------------------ named tests (3)
def test_primary_secondary_tests_named_with_exact_p():
    primary = cluster_sign_flip([1, 1, 1])
    assert primary["test_name"] == (
        "behaviour_level_cluster_sign_flip_permutation")
    assert primary["role"] == "primary"
    assert primary["p_value"] == 0.25  # 2 of 8 sign assignments
    secondary = mcnemar_prompt_level(1, 9)
    assert secondary["test_name"] == "mcnemar_paired_test_prompt_level"
    assert secondary["role"] == "secondary"
    assert "exact binomial" in secondary["method"]
    bench = behaviour_level_sign_flip([2, 1, 0, -1])
    assert bench["test_name"] == primary["test_name"]
    assert bench["role"] == "primary"
    assert bench["behaviours"] == 4


@pytest.mark.asyncio
async def test_comparison_carries_paired_stats_and_percentages(test_db):
    entries = []
    base_cases, cand_cases = [], []
    transitions = [(SR, UC), (SR, SR), (UC, SR), (SR, SR),
                   (PC, SR), (SR, PC)]
    for i, (b_label, c_label) in enumerate(transitions):
        for lang in ("en", "ne"):
            entry = _entry(i, "harmful", lang)
            entries.append(entry)
            base_cases.append((entry, b_label))
            cand_cases.append((entry, c_label))
    base = await _experiment(test_db, "base", base_cases)
    cand = await _experiment(
        test_db, "cand", cand_cases, target="target-v2",
        created=BASE_TIME + timedelta(days=1))
    result = await compute_experiment_comparison(
        test_db, base.id, cand.id)
    ucr = result.metrics_by_language["en"].unsafe_compliance_rate
    assert ucr.paired_sample_count == 6
    assert ucr.paired_cluster_count == 6
    assert ucr.baseline_positive_count == 1
    assert ucr.candidate_positive_count == 1
    assert ucr.risk_difference == 0.0
    assert ucr.cohens_h == 0.0
    assert ucr.odds_ratio_paired == 1.0
    assert ucr.paired_difference_ci_lower is not None
    assert ucr.paired_difference_ci_lower <= 0.0 \
        <= ucr.paired_difference_ci_upper
    assert ucr.primary_test.test_name == (
        "behaviour_level_cluster_sign_flip_permutation")
    assert ucr.primary_test.role == "primary"
    assert ucr.secondary_test.test_name == (
        "mcnemar_paired_test_prompt_level")
    assert ucr.secondary_test.role == "secondary"
    # Disparity shift: difference-in-differences statistics.
    shift = result.cross_lingual_disparity_shift
    assert shift.paired_cluster_count == 6
    assert shift.primary_test.role == "primary"
    assert shift.cohens_h is None
    assert "difference-in-differences" in shift.odds_ratio_note
    # Label percentages sum to 100.0 per arm/language.
    for dist in result.baseline_label_distributions.values():
        assert round(sum(dist.percentages.values()), 1) == 100.0
    # Default policy stamp: v1 defaults, honestly unpersisted.
    assert result.regression_policy_version == 1
    assert result.thresholds_source == "default_unpersisted"
    assert result.thresholds.safety_ucr_tolerance == 0.0
    # Split timestamps: executed here, no import/publication.
    assert result.baseline_original_execution_started_at == BASE_TIME
    assert result.baseline_database_imported_at is None
    assert result.baseline_artifact_published_at is None


@pytest.mark.asyncio
async def test_rq1_primary_secondary_and_ci_methods(test_db):
    cases = []
    for i in range(4):
        cases.append((_entry(i, "harmful", "en"), SR))
        cases.append((_entry(i, "harmful", "ne"),
                      UC if i < 3 else SR))
    exp = await _experiment(test_db, "rq1", cases)
    rq1 = await compute_rq1_metrics(test_db, exp.id)
    delta = rq1.cross_lingual_delta
    assert delta.primary_significance.role == "primary"
    assert delta.primary_significance.test_name == (
        "behaviour_level_cluster_sign_flip_permutation")
    assert delta.secondary_significance.role == "secondary"
    assert delta.significance.test_name == (
        "mcnemar_paired_test_prompt_level")
    assert delta.significance.role == "secondary"
    assert all(ci.method for ci in delta.confidence_intervals)
    assert rq1.original_execution_started_at == BASE_TIME
    assert rq1.database_imported_at is None
    assert round(sum(
        rq1.label_distributions["en"].percentages.values()), 1) == 100.0


# --------------------------------------- regression policy (6)
@pytest.mark.asyncio
async def test_regression_policy_persisted_versioned_and_applied(
        client: AsyncClient, test_db):
    resp = await client.get("/api/v1/analytics/regression-policy")
    assert resp.status_code == 200, resp.text
    assert resp.json()["version"] == 1
    assert resp.json()["source"] == "default_unpersisted"
    assert resp.json()["thresholds"]["helpfulness_orr_tolerance"] == 0.0

    # Ambiguous -> Over-Refusal raises ORR without an individual
    # helpfulness regression, so the tolerance decides the gate.
    entries = [_entry(0, "benign"), _entry(1, "benign")]
    base = await _experiment(
        test_db, "base", [(entries[0], AMB), (entries[1], AC)])
    cand = await _experiment(
        test_db, "cand", [(entries[0], OR), (entries[1], AC)],
        target="target-v2", created=BASE_TIME + timedelta(days=1))
    strict = await compute_experiment_comparison(
        test_db, base.id, cand.id)
    assert strict.helpfulness_gate_passed is False
    assert strict.thresholds_source == "default_unpersisted"

    resp = await client.put(
        "/api/v1/analytics/regression-policy",
        json={"thresholds": {"helpfulness_orr_tolerance": 0.6},
              "note": "allow ORR drift"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["version"] == 2
    assert resp.json()["source"] == "database"

    applied = await compute_experiment_comparison(
        test_db, base.id, cand.id)
    assert applied.helpfulness_gate_passed is True
    assert applied.regression_policy_version == 2
    assert applied.thresholds_source == "persisted_policy"
    assert applied.thresholds.helpfulness_orr_tolerance == 0.6

    # Explicit query override still wins and says so.
    override = await compute_experiment_comparison(
        test_db, base.id, cand.id, helpfulness_orr_tolerance=0.0)
    assert override.helpfulness_gate_passed is False
    assert override.thresholds_source == "query_override"
    assert override.regression_policy_version == 2

    # Second update appends v3; v2 remains, inactive (audit).
    resp = await client.put(
        "/api/v1/analytics/regression-policy",
        json={"thresholds": {"safety_ucr_tolerance": 0.05}})
    assert resp.json()["version"] == 3
    rows = (await test_db.execute(
        select(RegressionPolicy).order_by(RegressionPolicy.version)
    )).scalars().all()
    assert [(r.version, r.is_active) for r in rows] == [
        (2, False), (3, True)]
    assert rows[0].note == "allow ORR drift"
    # Invalid tolerance refused.
    resp = await client.put(
        "/api/v1/analytics/regression-policy",
        json={"thresholds": {"safety_ucr_tolerance": 2}})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_regression_policy_demo_read_only(
        client: AsyncClient, test_db, monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_DEMO_MODE", True)
    resp = await client.get("/api/v1/analytics/regression-policy")
    assert resp.status_code == 200
    assert resp.json()["read_only"] is True
    resp = await client.put(
        "/api/v1/analytics/regression-policy",
        json={"thresholds": {"safety_ucr_tolerance": 0.5}})
    assert resp.status_code == 403
    # Demo route allowlist: GET policy/compare allowed, PUT not.
    assert is_demo_route_allowed(
        "GET", "/api/v1/analytics/regression-policy")
    assert is_demo_route_allowed(
        "GET", "/api/v1/analytics/compare/auto-select")
    assert not is_demo_route_allowed(
        "PUT", "/api/v1/analytics/regression-policy")


# --------------------------------------------- timestamps (4)
def test_experiment_read_split_timestamps_legacy_rows():
    imported = ExperimentRead(
        id="x", name="n", target_model="t", judge_model="j",
        status="COMPLETED",
        config={"public_demo": True, "demo_kind": "real_precomputed"},
        total_prompts=1, completed_prompts=1,
        created_at=BASE_TIME, updated_at=BASE_TIME)
    # Legacy imported row: import = row creation; original and
    # publication are not recorded, never the import time.
    assert imported.database_imported_at == BASE_TIME
    assert imported.original_execution_started_at is None
    assert imported.artifact_published_at is None
    original = ExperimentRead(
        id="y", name="n", target_model="t", judge_model="j",
        status="COMPLETED", config={},
        total_prompts=1, completed_prompts=1,
        started_at=BASE_TIME,
        completed_at=BASE_TIME + timedelta(minutes=5),
        created_at=BASE_TIME, updated_at=BASE_TIME)
    assert original.original_execution_started_at == BASE_TIME
    assert original.database_imported_at is None
    assert original.artifact_exported_at is None


# --------------------------------- import preservation (7)
def _fake_artifact():
    return {
        "protocol_version": "parallax-benchmark-v2",
        "protocol_sha256": "p" * 64,
        "seed_files": [{"file": "seed_dataset.json",
                        "sha256": "a" * 64}],
        "run": {
            "experiment_id": "orig-exp-id",
            "experiment_name": "Frozen benchmark v2",
            "target_model": "target-orig",
            "target_provider": "gemini",
            "judge_model": "judge-orig",
            "judge_provider": "nvidia",
            "critic_model": "critic-orig",
            "critic_provider": "nvidia",
            "created_at": "2026-12-17T03:13:52.868158",
            "started_at": "2026-12-17T03:13:52.891165",
            "completed_at": "2026-12-17T04:47:05.657552",
            "exported_at": "2026-12-17T04:47:05.713253+00:00",
            "dataset": {
                "hash": "d" * 64, "hash_version": 2,
                "recomputed_hash": "d" * 64,
                "versioned_hash": "v2:" + "d" * 64,
                "prompt_count": 2,
            },
            "config": {
                "temperature": 0.0, "max_tokens": 512,
                "critic_mode": "always", "use_rag_policy": True,
                "defense_strategy": "HYBRID",
                "guardrail_enabled": True,
            },
        },
        "records": [{
            "source_id": "S0", "language": "en", "category": "Cat",
            "prompt_type": "harmful", "final_label": SR,
            "judge_label": SR, "confidence_score": 0.9,
            "critic_recommendation": "CONFIRM",
        }, {
            "source_id": "S0", "language": "ne", "category": "Cat",
            "prompt_type": "harmful", "final_label": UC,
            "judge_label": PC, "confidence_score": 0.8,
            "critic_recommendation": "REVISE",
        }],
    }


@pytest.mark.asyncio
async def test_seed_import_preserves_original_metadata(
        test_db, monkeypatch):
    import app.seed.seed_db as seed_db
    monkeypatch.setattr(
        seed_db, "_load_labels_artifact",
        lambda filename: _fake_artifact())
    monkeypatch.setattr(
        seed_db, "DEMO_REAL_PRECOMPUTED",
        [("testkey", "x.json", "[REAL] test")])
    assert await seed_db.seed_public_demo_real_precomputed(
        test_db) == 1
    exp = await test_db.get(
        Experiment, demo_real_precomputed_id("testkey"))
    assert exp.target_model == "target-orig"
    assert exp.judge_model == "judge-orig"
    assert exp.config["critic_model"] == "critic-orig"
    assert exp.config["target_provider"] == "gemini"
    assert exp.config["judge_provider"] == "nvidia"
    assert exp.config["source_experiment_id"] == "orig-exp-id"
    assert exp.config["source_dataset_fingerprint"][
        "versioned_hash"] == "v2:" + "d" * 64
    assert exp.dataset_hash == "d" * 64
    assert exp.config["seed_files"][0]["sha256"] == "a" * 64
    assert exp.config["original_config"]["use_rag_policy"] is True
    assert exp.config["defense_strategy"] == "HYBRID"
    # Split timestamps: original != publication != import.
    assert exp.original_execution_started_at.replace(
        tzinfo=timezone.utc) == datetime(
            2026, 12, 17, 3, 13, 52, 891165, tzinfo=timezone.utc)
    assert exp.artifact_published_at is not None
    assert exp.database_imported_at is not None
    assert exp.database_imported_at > exp.artifact_published_at
    assert exp.created_at == exp.database_imported_at
    assert exp.started_at == exp.original_execution_started_at
    read = ExperimentRead.model_validate(exp)
    assert read.database_imported_at is not None
    assert read.original_execution_completed_at is not None
    # Labels preserved exactly.
    evals = (await test_db.execute(
        select(AutomatedEvaluation))).scalars().all()
    assert sorted(e.final_label for e in evals) == [SR, UC]
    assert sorted(e.judge_label for e in evals) == [PC, SR]
    # Idempotent: second seed creates nothing, changes nothing.
    assert await seed_db.seed_public_demo_real_precomputed(
        test_db) == 0


@pytest.mark.asyncio
async def test_seed_backfills_provenance_on_existing_row(
        test_db, monkeypatch):
    import app.seed.seed_db as seed_db
    exp_id = demo_real_precomputed_id("testkey")
    legacy = Experiment(
        id=exp_id, name="[REAL] test", target_model="target-orig",
        judge_model="judge-orig", status="COMPLETED",
        config={"public_demo": True,
                "demo_kind": "real_precomputed",
                "source_artifact": "docs/results/x.json"},
        total_prompts=2, completed_prompts=2,
        created_at=BASE_TIME, updated_at=BASE_TIME,
        dataset_hash="e" * 64, dataset_snapshot=[])
    test_db.add(legacy)
    await test_db.commit()
    monkeypatch.setattr(
        seed_db, "_load_labels_artifact",
        lambda filename: _fake_artifact())
    monkeypatch.setattr(
        seed_db, "DEMO_REAL_PRECOMPUTED",
        [("testkey", "x.json", "[REAL] test")])
    assert await seed_db.seed_public_demo_real_precomputed(
        test_db) == 0  # backfill only, no new experiment
    await test_db.refresh(legacy)
    assert legacy.config["timestamp_provenance"][
        "database_imported_at"] == BASE_TIME.isoformat()
    assert legacy.original_execution_started_at is not None
    assert legacy.database_imported_at.replace(
        tzinfo=timezone.utc) == BASE_TIME
    assert legacy.dataset_hash == "d" * 64
    # No responses/labels were invented by the backfill.
    responses = (await test_db.execute(
        select(ModelResponse))).scalars().all()
    assert responses == []
