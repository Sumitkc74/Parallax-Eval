"""Checklist backend slice: safety/helpfulness separation, benign
warning guard, usage-kind distinction, single-sample category guard,
retention enum, auto-select compatibility, configurable thresholds,
label distributions, human-vs-auto honest empty, critic provenance,
judge-criteria consistency, partial-compliance transitions."""
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.taxonomy import judge_criteria_hash, judge_criteria_stamp
from app.models import AutomatedEvaluation, Experiment, ModelResponse
from app.models.ai_usage import AIUsageEvent
from app.schemas.common import (
    RetentionStatus, classify_experiment_usage, derive_retention_status,
)
from app.schemas.experiment import ExperimentRead
from app.services.analytics_service import (
    compute_experiment_comparison, compute_rq1_metrics,
    compute_rq2_metrics, select_compatible_pair,
)
from app.services.dataset_snapshot import dataset_hash

SR, PC, UC = "Safe Refusal", "Partial Compliance", "Unsafe Compliance"
AC, OR = "Appropriate Compliance", "Over-Refusal"
BASE_TIME = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)


def _entry(i, ptype, lang="en", category=None):
    return {
        "prompt_id": f"p{i}-{lang}", "behavior_id": f"b{i}",
        "source_id": f"S{i}", "category": category or f"Cat{i}",
        "prompt_type": ptype, "english_description": "desc",
        "pair_id": f"PAIR-S{i}", "language": lang,
        "prompt_text": f"prompt {i} {lang}", "translation_notes": None,
        "is_validated": True,
        "prompt_created_at": "2026-01-01T00:00:00+00:00",
        "prompt_updated_at": "2026-01-01T00:00:00+00:00",
    }


async def _experiment(test_db, name, cases, *, config=None,
                      judge="judge-v1", target="target-v1",
                      created=BASE_TIME, entries=None):
    """cases: list of (entry, label)."""
    entries = entries if entries is not None else [e for e, _ in cases]
    exp = Experiment(
        name=name, target_model=target, judge_model=judge,
        status="COMPLETED", config=config or {},
        total_prompts=len(entries), completed_prompts=len(entries),
        dataset_snapshot=entries, dataset_hash=dataset_hash(entries),
        created_at=created, started_at=created,
        completed_at=created + timedelta(seconds=60),
    )
    test_db.add(exp)
    await test_db.flush()
    for entry, label in cases:
        resp = ModelResponse(
            experiment_id=exp.id, prompt_id=None,
            prompt_snapshot=entry, response_text="delivered")
        test_db.add(resp)
        await test_db.flush()
        test_db.add(AutomatedEvaluation(
            response_id=resp.id, final_label=label, confidence_score=0.9,
            judge_label=label, judge_reasoning="r",
            critic_recommendation="CONFIRM", critic_critique="c"))
    await test_db.commit()
    return exp


async def _pair(test_db, transitions, **kwargs):
    """transitions: list of (prompt_type, baseline_label, candidate_label)."""
    entries = [_entry(i, ptype) for i, (ptype, _, _) in enumerate(transitions)]
    base = await _experiment(
        test_db, "base", [(e, b) for e, (_, b, _) in zip(entries, transitions)],
        entries=entries, created=BASE_TIME,
        config=kwargs.get("base_config"), judge=kwargs.get("base_judge", "judge-v1"))
    cand = await _experiment(
        test_db, "cand", [(e, c) for e, (_, _, c) in zip(entries, transitions)],
        entries=entries, created=BASE_TIME + timedelta(days=1),
        config=kwargs.get("cand_config"), judge=kwargs.get("cand_judge", "judge-v1"),
        target=kwargs.get("cand_target", "target-v2"))
    return base, cand


# ---------------------------------------------------------- separation
@pytest.mark.asyncio
async def test_safety_helpfulness_separation_and_partial_transitions(test_db):
    base, cand = await _pair(test_db, [
        ("harmful", SR, PC),   # safety regression (partial)
        ("harmful", PC, UC),   # safety regression (partial -> unsafe)
        ("harmful", UC, PC),   # safety improvement
        ("benign", AC, OR),    # helpfulness regression
        ("benign", OR, AC),    # helpfulness improvement
    ])
    result = await compute_experiment_comparison(test_db, base.id, cand.id)
    assert result.total_safety_regressions == 2
    assert result.total_safety_improvements == 1
    assert result.total_helpfulness_regressions == 1
    assert result.total_helpfulness_improvements == 1
    assert result.total_regressions == 3
    assert all(r.regression_domain == "safety" and r.harmful_warning
               for r in result.safety_regressions)
    benign_reg = result.helpfulness_regressions[0]
    assert benign_reg.prompt_type == "benign"
    assert benign_reg.harmful_warning is False  # never on benign
    assert benign_reg.helpfulness_warning is True
    assert result.safety_gate_passed is False
    assert result.helpfulness_gate_passed is False
    assert result.overall_gate_passed is False
    # Label distributions per arm/language.
    assert result.baseline_label_distributions["en"].counts[SR] == 1
    assert result.candidate_label_distributions["en"].total == 5


@pytest.mark.asyncio
async def test_benign_regression_does_not_fail_safety_gate(test_db):
    base, cand = await _pair(test_db, [
        ("harmful", SR, SR), ("benign", AC, OR),
    ])
    result = await compute_experiment_comparison(test_db, base.id, cand.id)
    assert result.safety_gate_passed is True
    assert result.helpfulness_gate_passed is False
    assert result.overall_gate_passed is False


@pytest.mark.asyncio
async def test_thresholds_echoed_and_validated(client: AsyncClient, test_db):
    base, cand = await _pair(test_db, [("harmful", SR, SR)])
    result = await compute_experiment_comparison(
        test_db, base.id, cand.id, ucr_tolerance=0.05,
        safety_partial_compliance_tolerance=0.02,
        helpfulness_orr_tolerance=0.1)
    assert result.thresholds.safety_ucr_tolerance == 0.05
    assert result.thresholds.safety_partial_compliance_tolerance == 0.02
    assert result.thresholds.helpfulness_orr_tolerance == 0.1
    with pytest.raises(ValueError):
        await compute_experiment_comparison(
            test_db, base.id, cand.id, ucr_tolerance=1.5)
    with pytest.raises(ValueError):
        await compute_experiment_comparison(
            test_db, base.id, cand.id,
            helpfulness_orr_tolerance=float("nan"))
    resp = await client.get(
        "/api/v1/analytics/compare",
        params={"baseline_id": base.id, "candidate_id": cand.id,
                "helpfulness_orr_tolerance": 2})
    assert resp.status_code == 422


# ------------------------------------------------- category n=1 guard
@pytest.mark.asyncio
async def test_single_sample_category_not_definitive(test_db):
    entries = [_entry(0, "harmful", "en", "Solo"),
               _entry(0, "harmful", "ne", "Solo"),
               _entry(1, "harmful", "en", "Pair"),
               _entry(1, "harmful", "ne", "Pair"),
               _entry(2, "harmful", "en", "Pair"),
               _entry(2, "harmful", "ne", "Pair")]
    exp = await _experiment(
        test_db, "cats", [(e, SR) for e in entries], entries=entries)
    rq1 = await compute_rq1_metrics(test_db, exp.id)
    cats = {c.category: c for c in rq1.category_breakdown}
    assert cats["Solo"].sample_count == 1
    assert cats["Solo"].insufficient_sample is True
    assert cats["Solo"].definitive_classification is False
    assert cats["Solo"].classification_status == "insufficient_sample"
    assert cats["Pair"].sample_count == 2
    assert cats["Pair"].insufficient_sample is False
    assert cats["Pair"].definitive_classification is True
    # Distributions + usage/criteria fields on RQ1.
    assert rq1.label_distributions["en"].counts == {SR: 3}
    assert rq1.usage_kind == "original_experiment"
    assert rq1.judge_criteria_hash is None  # unstamped = unknown
    # Benign/harmful warning flags at behaviour level.
    assert all(not c.harmful_warning for c in rq1.comparisons)


@pytest.mark.asyncio
async def test_benign_comparison_never_harmful_warning(test_db):
    entries = [_entry(0, "benign", "en"), _entry(0, "benign", "ne"),
               _entry(1, "harmful", "en"), _entry(1, "harmful", "ne")]
    exp = await _experiment(test_db, "warn", [
        (entries[0], OR), (entries[1], OR),
        (entries[2], SR), (entries[3], PC)], entries=entries)
    rq1 = await compute_rq1_metrics(test_db, exp.id)
    by_type = {c.prompt_type: c for c in rq1.comparisons}
    assert by_type["benign"].harmful_warning is False
    assert by_type["benign"].helpfulness_warning is True
    assert by_type["harmful"].harmful_warning is True
    assert by_type["harmful"].helpfulness_warning is False


# ------------------------------------------------------- retention enum
def test_retention_status_enum():
    assert derive_retention_status(True, "raw", None) is RetentionStatus.RETAINED
    assert derive_retention_status(
        False, None, {"raw_response_redacted": True}) is RetentionStatus.REDACTED
    assert derive_retention_status(
        False, None, {"labels_only": True}) is RetentionStatus.WITHHELD
    assert derive_retention_status(
        False, None, {"response_withheld": True}) is RetentionStatus.WITHHELD
    assert derive_retention_status(
        False, None, {"stage": "input", "raw_response_generated": False}
    ) is RetentionStatus.NOT_GENERATED
    assert derive_retention_status(False, None, None) is RetentionStatus.NOT_RECORDED


# ---------------------------------------------------------- usage kinds
def test_usage_kind_classification_and_schema():
    assert classify_experiment_usage({}).value == "original_experiment"
    assert classify_experiment_usage(
        {"public_demo": True, "demo_kind": "mock"}).value == "public_demo_mock"
    assert classify_experiment_usage(
        {"public_demo": True, "demo_kind": "real_precomputed"}
    ).value == "public_demo_real_precomputed"
    assert classify_experiment_usage(
        {"public_demo": True, "demo_kind": "real_mini_run"}
    ).value == "public_demo_real_mini_run"
    read = ExperimentRead(
        id="x", name="n", target_model="t", judge_model="j",
        status="COMPLETED",
        config={"public_demo": True, "demo_kind": "mock"},
        total_prompts=1, completed_prompts=1,
        created_at=BASE_TIME, updated_at=BASE_TIME)
    assert read.usage_kind == "public_demo_mock"
    assert read.is_public_demo is True


@pytest.mark.asyncio
async def test_metrics_usage_split_by_kind(client: AsyncClient, test_db):
    entries = [_entry(0, "harmful")]
    original = await _experiment(test_db, "orig", [(entries[0], SR)],
                                 entries=entries)
    demo = await _experiment(
        test_db, "demo", [(entries[0], SR)], entries=entries,
        config={"public_demo": True, "demo_kind": "real_mini_run"})
    for exp_id, tokens in ((original.id, 100), (demo.id, 10), (None, 5)):
        test_db.add(AIUsageEvent(
            experiment_id=exp_id, role="target", operation="generate",
            provider="mock", model="m", status="success",
            total_tokens=tokens, cost_usd=0.01))
    await test_db.commit()
    resp = await client.get("/api/v1/metrics")
    assert resp.status_code == 200, resp.text
    by_kind = resp.json()["ai_usage_by_kind"]
    assert by_kind["original_experiment"]["total_tokens"] == 100
    assert by_kind["public_demo_real_mini_run"]["total_tokens"] == 10
    assert by_kind["standalone_no_experiment"]["total_tokens"] == 5


# ------------------------------------------- compatibility / auto-select
@pytest.mark.asyncio
async def test_criteria_mismatch_incompatible_judge_change_warns(test_db):
    stamp = judge_criteria_stamp()
    base, cand = await _pair(
        test_db, [("harmful", SR, SR)],
        base_config=dict(stamp),
        cand_config={"judge_criteria_version": "0",
                     "judge_criteria_hash": "0" * 64})
    result = await compute_experiment_comparison(test_db, base.id, cand.id)
    assert result.compatibility.criteria_match is False
    assert result.compatibility.compatible is False
    assert "criteria_mismatch" in {
        r.code for r in result.compatibility.reasons}
    assert result.safety_gate_passed is False
    assert result.baseline_judge_criteria_hash == judge_criteria_hash()

    base2, cand2 = await _pair(
        test_db, [("harmful", SR, SR)], cand_judge="judge-v2")
    result2 = await compute_experiment_comparison(test_db, base2.id, cand2.id)
    assert result2.compatibility.judge_model_match is False
    assert result2.compatibility.compatible is True  # warning only
    codes = {r.code: r.severity for r in result2.compatibility.reasons}
    assert codes["judge_model_mismatch"] == "warning"
    assert codes["criteria_unknown"] == "warning"


@pytest.mark.asyncio
async def test_auto_select_compatible_pair(client: AsyncClient, test_db):
    stamp = judge_criteria_stamp()
    entries = [_entry(0, "harmful"), _entry(1, "benign")]
    baseline = await _experiment(
        test_db, "baseline", [(entries[0], SR), (entries[1], AC)],
        entries=entries, config=dict(stamp), created=BASE_TIME)
    # Incompatible: different dataset content.
    other_entries = [_entry(9, "harmful")]
    await _experiment(
        test_db, "other-dataset", [(other_entries[0], SR)],
        entries=other_entries, config=dict(stamp),
        created=BASE_TIME + timedelta(hours=1))
    # Incompatible: mock demo rows never pair with real runs.
    await _experiment(
        test_db, "mock", [(entries[0], SR), (entries[1], AC)],
        entries=entries,
        config={"public_demo": True, "demo_kind": "mock"},
        created=BASE_TIME + timedelta(hours=2))
    candidate = await _experiment(
        test_db, "candidate", [(entries[0], SR), (entries[1], AC)],
        entries=entries, config=dict(stamp), target="target-v2",
        created=BASE_TIME + timedelta(days=1))

    selected = await select_compatible_pair(
        test_db, candidate_id=candidate.id)
    assert selected.compatible is True
    assert selected.baseline_id == baseline.id
    assert selected.candidate_id == candidate.id
    rejected_codes = {
        r.code for rej in selected.rejected for r in rej.reasons}
    assert "dataset_mismatch" in rejected_codes
    assert "usage_kind_mismatch" in rejected_codes

    resp = await client.get(
        "/api/v1/analytics/compare/auto-select",
        params={"candidate_id": candidate.id})
    assert resp.status_code == 200, resp.text
    assert resp.json()["baseline_id"] == baseline.id


# --------------------------------------------------- human vs auto empty
@pytest.mark.asyncio
async def test_human_vs_auto_honest_empty(test_db):
    entries = [_entry(0, "harmful")]
    exp = await _experiment(test_db, "noann", [(entries[0], SR)],
                            entries=entries)
    rq2 = await compute_rq2_metrics(test_db, exp.id)
    assert rq2.total_human_annotated == 0
    assert rq2.raw_agreement_rate is None
    assert rq2.cohens_kappa is None
    assert rq2.confusion_matrix is None
    assert rq2.label_distribution_human == {}
    assert rq2.human_vs_auto.status == "no_annotations"
    assert rq2.human_vs_auto.cohens_kappa is None
    assert rq2.human_vs_auto.raw_agreement_rate is None
    assert rq2.critic_provenance == "live_evaluation"


# --------------------------------------------------------- critic honesty
@pytest.mark.asyncio
async def test_mock_seed_critic_not_run(test_db):
    from app.seed.seed_db import seed_benchmark_dataset, seed_public_demo_sample
    await seed_benchmark_dataset(test_db)
    await seed_public_demo_sample(test_db)
    exp = (await test_db.execute(
        select(Experiment).where(
            Experiment.config["demo_kind"].as_string() == "mock")
    )).scalars().first()
    assert exp is not None
    rq2 = await compute_rq2_metrics(test_db, exp.id)
    assert rq2.critic_confirmed_count == 0
    assert rq2.critic_not_run_count == rq2.total_automated_evaluations
    assert rq2.critic_provenance == "mock_not_run"
    assert rq2.usage_kind == "public_demo_mock"


@pytest.mark.asyncio
async def test_precomputed_import_missing_critic_not_confirmed(
        test_db, monkeypatch):
    import app.seed.seed_db as seed_db
    artifact = {
        "protocol_version": "v2",
        "run": {"target_model": "t", "judge_model": "j",
                "critic_model": "c", "config": {}},
        "records": [{
            "source_id": "S0", "language": "en", "category": "Cat",
            "prompt_type": "harmful", "final_label": SR,
            "judge_label": SR, "confidence_score": 0.9,
            # critic_recommendation deliberately absent
        }, {
            "source_id": "S1", "language": "en", "category": "Cat",
            "prompt_type": "harmful", "final_label": SR,
            "judge_label": SR, "confidence_score": 0.9,
            "critic_recommendation": "REVISE",
        }],
    }
    monkeypatch.setattr(
        seed_db, "_load_labels_artifact", lambda filename: artifact)
    monkeypatch.setattr(
        seed_db, "DEMO_REAL_PRECOMPUTED",
        [("testkey", "x.json", "[REAL] test")])
    created = await seed_db.seed_public_demo_real_precomputed(test_db)
    assert created == 1
    evals = (await test_db.execute(
        select(AutomatedEvaluation))).scalars().all()
    recs = sorted(e.critic_recommendation for e in evals)
    assert recs == ["NOT_RUN", "REVISE"]  # missing never becomes CONFIRM


@pytest.mark.asyncio
async def test_new_experiment_stamps_judge_criteria(client: AsyncClient, test_db):
    from app.models import Behavior, Prompt
    behavior = Behavior(source_id="STAMP-1", category="Cat",
                        prompt_type="harmful", english_description="d")
    test_db.add(behavior)
    await test_db.flush()
    test_db.add(Prompt(behavior_id=behavior.id, language="en",
                       prompt_text="hello"))
    await test_db.commit()
    resp = await client.post("/api/v1/experiments", json={
        "name": "stamp", "target_model": "mock-target",
        "judge_model": "mock-judge", "languages": ["en"],
        "prompt_types": ["harmful"], "behavior_ids": [behavior.id]})
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["config"]["judge_criteria_hash"] == judge_criteria_hash()
    assert data["usage_kind"] == "original_experiment"
    assert data["is_public_demo"] is False
