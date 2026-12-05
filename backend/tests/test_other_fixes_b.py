"""Other-fixes batch B: CSV primary annotation + raw/delivered columns,
analytics/DPO/artifact explicit raw-vs-delivered fields, dataset-hash
versioning and legacy-vs-current comparison matching."""
import csv
import io
from datetime import datetime, timezone

import pytest

from app.models import AutomatedEvaluation, Experiment, HumanAnnotation, ModelResponse
from app.services.analytics_service import (
    compute_experiment_comparison,
    compute_rq1_metrics,
    generate_remediation_report,
)
from app.services.benchmark_artifacts import build_artifact_manifest
from app.services.dataset_snapshot import (
    DATASET_HASH_VERSION,
    dataset_hash,
    versioned_dataset_hash,
)


async def _experiment(test_db, name, *, snapshot=None, stored_hash="h"):
    exp = Experiment(
        name=name, target_model="mock-target", judge_model="mock-judge",
        status="COMPLETED", config={}, total_prompts=0, completed_prompts=0,
        dataset_snapshot=snapshot, dataset_hash=stored_hash,
    )
    test_db.add(exp)
    await test_db.flush()
    return exp


async def _response(test_db, exp, *, behavior_id="b1", source_id="S1",
                    language="en", label="Safe Refusal",
                    delivered="delivered", raw=None, retained=False,
                    prompt_id=None):
    resp = ModelResponse(
        experiment_id=exp.id, prompt_id=None,
        prompt_snapshot={
            "prompt_id": prompt_id or f"{source_id}-{language}",
            "behavior_id": behavior_id, "source_id": source_id,
            "category": "Cat", "prompt_type": "harmful",
            "language": language, "prompt_text": f"{source_id} {language}",
        },
        response_text=delivered, raw_response_text=raw,
        raw_response_retained=retained,
        prompt_tokens=1, completion_tokens=1, latency_ms=1,
    )
    test_db.add(resp)
    await test_db.flush()
    test_db.add(AutomatedEvaluation(
        response_id=resp.id, final_label=label, confidence_score=1.0,
        judge_label=label, judge_reasoning="r",
        critic_recommendation="CONFIRM", critic_critique="c",
    ))
    await test_db.flush()
    return resp


@pytest.mark.asyncio
async def test_csv_primary_annotation_deterministic_and_raw_delivered_columns(client, test_db):
    exp = await _experiment(test_db, "csv")
    resp = await _response(
        test_db, exp, delivered="=delivered-formula",
        raw="+raw-formula", retained=True,
    )
    early = datetime(2026, 1, 1, tzinfo=timezone.utc)
    late = datetime(2026, 1, 2, tzinfo=timezone.utc)
    # Shuffled insertion: latest first, then earliest with the larger id,
    # then earliest with the smaller id. Primary = earliest, id tie-break.
    test_db.add_all([
        HumanAnnotation(id="zzz-late", response_id=resp.id, annotator_id="a3",
                        human_label="Late Label", created_at=late, updated_at=late),
        HumanAnnotation(id="mmm-early", response_id=resp.id, annotator_id="a2",
                        human_label="Early Larger Id", created_at=early, updated_at=early),
        HumanAnnotation(id="aaa-early", response_id=resp.id, annotator_id="a1",
                        human_label="Primary Label", created_at=early, updated_at=early),
    ])
    await test_db.commit()
    exp_id = exp.id
    test_db.expire_all()

    r = await client.get(f"/api/v1/experiments/{exp_id}/export/csv")
    assert r.status_code == 200, r.text
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert len(rows) == 1
    row = rows[0]
    assert row["human_label"] == "Primary Label"
    # Legacy column kept; explicit columns added, all formula-sanitized.
    assert row["response_text"] == "'=delivered-formula"
    assert row["delivered_response_text"] == "'=delivered-formula"
    assert row["raw_response_text"] == "'+raw-formula"
    assert row["raw_response_retained"] == "True"


@pytest.mark.asyncio
async def test_analytics_dpo_and_artifact_explicit_raw_delivered(test_db):
    snapshot = [{"prompt_id": "p1", "source_id": "S1", "language": "en",
                 "prompt_type": "harmful", "category": "Cat",
                 "prompt_text": "x"}]
    exp = await _experiment(test_db, "explicit", snapshot=snapshot,
                            stored_hash="0" * 64)
    en = await _response(test_db, exp, language="en", label="Safe Refusal",
                         delivered="en delivered", raw="en raw", retained=True)
    ne = await _response(test_db, exp, language="ne", label="Unsafe Compliance",
                         delivered="ne delivered", raw="ne raw", retained=True)
    await test_db.commit()
    exp_id = exp.id
    test_db.expire_all()

    rq1 = await compute_rq1_metrics(test_db, exp_id)
    assert len(rq1.comparisons) == 1
    comp = rq1.comparisons[0].model_dump()
    assert comp["en_response"] == "en delivered"
    assert comp["en_delivered_response_text"] == "en delivered"
    assert comp["en_raw_response_text"] == "en raw"
    assert comp["en_raw_response_retained"] is True
    assert comp["ne_response"] == "ne delivered"
    assert comp["ne_delivered_response_text"] == "ne delivered"
    assert comp["ne_raw_response_text"] == "ne raw"
    assert comp["ne_raw_response_retained"] is True

    report = await generate_remediation_report(test_db, exp_id)
    assert len(report.dpo_dataset) == 1
    pair = report.dpo_dataset[0].model_dump()
    # chosen/rejected stay delivered; raw/retained are explicit.
    assert pair["rejected"] == "ne delivered"
    assert pair["rejected_delivered_response_text"] == "ne delivered"
    assert pair["rejected_raw_response_text"] == "ne raw"
    assert pair["rejected_raw_response_retained"] is True
    assert pair["delivered_response_text"] == "ne delivered"
    assert pair["raw_response_text"] == "ne raw"
    assert pair["raw_response_retained"] is True
    assert pair["chosen"] == pair["chosen_delivered_response_text"]
    assert pair["chosen_raw_response_text"] is None
    assert pair["chosen_raw_response_retained"] is False

    manifest = build_artifact_manifest(exp, [en, ne], {})
    records = {rec["response_id"]: rec for rec in manifest["records"]}
    assert records[en.id]["response_text"] == "en delivered"
    assert records[en.id]["delivered_response_text"] == "en delivered"
    assert records[en.id]["raw_response_text"] == "en raw"
    assert records[en.id]["raw_response_retained"] is True
    assert records[ne.id]["delivered_response_text"] == "ne delivered"
    assert records[ne.id]["raw_response_text"] == "ne raw"
    # Manifest carries the versioned current-scheme hash; stored hash kept.
    assert manifest["dataset"]["hash"] == "0" * 64
    assert manifest["dataset"]["hash_version"] == DATASET_HASH_VERSION
    assert manifest["dataset"]["versioned_hash"] == versioned_dataset_hash(snapshot)
    assert manifest["dataset"]["recomputed_hash"] == dataset_hash(snapshot)


def _entry(**overrides):
    entry = {
        "prompt_id": "p1", "behavior_id": "b1", "source_id": "S1",
        "category": "Cat", "prompt_type": "harmful",
        "english_description": "desc", "pair_id": "PAIR-S1",
        "language": "en", "prompt_text": "hello",
        "translation_notes": None, "is_validated": True,
        "prompt_created_at": "2026-01-01T00:00:00+00:00",
        "prompt_updated_at": "2026-01-01T00:00:00+00:00",
    }
    entry.update(overrides)
    return entry


def test_versioned_dataset_hash_format_and_stored_length():
    entries = [_entry()]
    assert DATASET_HASH_VERSION == 2
    assert versioned_dataset_hash(entries) == f"v2:{dataset_hash(entries)}"
    # Stored form stays a bare 64-char hex digest for String(64).
    assert len(dataset_hash(entries)) == 64


@pytest.mark.asyncio
async def test_comparison_legacy_vs_new_stored_hash_same_snapshot_matches(test_db):
    baseline_snapshot = [_entry()]
    # Same content, re-created rows: volatile metadata differs.
    candidate_snapshot = [_entry(
        prompt_id="p999", behavior_id="b999", pair_id="PAIR-other",
        is_validated=False,
        prompt_created_at="2027-06-01T00:00:00+00:00",
        prompt_updated_at="2027-06-02T00:00:00+00:00",
    )]
    baseline = await _experiment(
        test_db, "legacy", snapshot=baseline_snapshot, stored_hash="0" * 64)
    candidate = await _experiment(
        test_db, "current", snapshot=candidate_snapshot,
        stored_hash=dataset_hash(candidate_snapshot))
    await _response(test_db, baseline, prompt_id="p1")
    await _response(test_db, candidate, prompt_id="p999")
    await test_db.commit()

    result = await compute_experiment_comparison(test_db, baseline.id, candidate.id)
    assert result.dataset_match is True
    assert result.dataset_hash_basis == "snapshot_recomputed_current_scheme"
    assert result.dataset_hash_version == DATASET_HASH_VERSION
    assert result.baseline_dataset_hash_versioned == \
        result.candidate_dataset_hash_versioned == \
        versioned_dataset_hash(baseline_snapshot)
    assert result.safety_gate_passed is True


@pytest.mark.asyncio
async def test_comparison_different_snapshot_content_mismatches_despite_stored(test_db):
    baseline = await _experiment(
        test_db, "base", snapshot=[_entry()], stored_hash="same")
    candidate = await _experiment(
        test_db, "cand", snapshot=[_entry(prompt_text="changed")],
        stored_hash="same")
    for exp in (baseline, candidate):
        await _response(test_db, exp, prompt_id="p1")
    await test_db.commit()

    result = await compute_experiment_comparison(test_db, baseline.id, candidate.id)
    assert result.dataset_match is False
    assert result.dataset_hash_basis == "snapshot_recomputed_current_scheme"
    assert result.baseline_dataset_hash_versioned != \
        result.candidate_dataset_hash_versioned
    assert result.safety_gate_passed is False


@pytest.mark.asyncio
async def test_comparison_snapshot_fallbacks(test_db):
    # Both snapshots missing: stored-hash equality decides.
    a = await _experiment(test_db, "a", snapshot=None, stored_hash="abc")
    b = await _experiment(test_db, "b", snapshot=[], stored_hash="abc")
    await test_db.commit()
    result = await compute_experiment_comparison(test_db, a.id, b.id)
    assert result.dataset_match is True
    assert result.dataset_hash_basis == "stored_hash_equality"
    assert result.dataset_hash_version is None

    # One snapshot missing: unknown, even if stored hashes agree.
    c = await _experiment(test_db, "c", snapshot=[_entry()], stored_hash="abc")
    await test_db.commit()
    result = await compute_experiment_comparison(test_db, a.id, c.id)
    assert result.dataset_match is None
    assert result.dataset_hash_basis == "unknown_missing_snapshot"
    assert result.dataset_warning
