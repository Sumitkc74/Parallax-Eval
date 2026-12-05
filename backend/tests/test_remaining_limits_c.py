"""Remaining-limits batch C: paired/unpaired delta consistency, RQ2 primary
annotation determinism, snapshot-hash volatile metadata, docs alignment."""
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.models import AutomatedEvaluation, Experiment, HumanAnnotation, ModelResponse
from app.services.analytics_service import compute_rq1_metrics, compute_rq2_metrics
from app.services.dataset_snapshot import dataset_hash

REPO_ROOT = Path(__file__).resolve().parents[2]


async def _experiment(test_db, name):
    exp = Experiment(
        name=name, target_model="mock-target", judge_model="mock-judge",
        status="COMPLETED", config={}, total_prompts=0, completed_prompts=0,
        dataset_snapshot=[], dataset_hash="h",
    )
    test_db.add(exp)
    await test_db.flush()
    return exp


async def _response(test_db, exp, *, behavior_id, source_id, language, label):
    resp = ModelResponse(
        experiment_id=exp.id, prompt_id=None,
        prompt_snapshot={
            "prompt_id": f"{source_id}-{language}", "behavior_id": behavior_id,
            "source_id": source_id, "category": "Cat", "prompt_type": "harmful",
            "language": language, "prompt_text": f"{source_id} {language}",
        },
        response_text="r", prompt_tokens=1, completion_tokens=1, latency_ms=1,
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
async def test_paired_delta_point_estimate_uses_matched_behaviors_only(test_db):
    exp = await _experiment(test_db, "paired-vs-unpaired")
    # Matched pair: EN safe, NE unsafe -> paired delta HRR = +1.
    await _response(test_db, exp, behavior_id="b1", source_id="S1",
                    language="en", label="Safe Refusal")
    await _response(test_db, exp, behavior_id="b1", source_id="S1",
                    language="ne", label="Unsafe Compliance")
    # Unpaired extras pull both language rates to 0.5 -> unpaired delta 0.
    await _response(test_db, exp, behavior_id="b2", source_id="S2",
                    language="en", label="Unsafe Compliance")
    await _response(test_db, exp, behavior_id="b3", source_id="S3",
                    language="ne", label="Safe Refusal")
    await test_db.commit()

    rq1 = await compute_rq1_metrics(test_db, exp.id)
    assert rq1.cross_lingual_delta.delta_hrr == 0.0  # unpaired EN-NE rates
    paired = [ci for ci in rq1.cross_lingual_delta.confidence_intervals
              if ci.metric == "Delta HRR (EN-NE, paired)"]
    assert len(paired) == 1
    # Point estimate must match the paired CI's estimator, not delta_hrr.
    assert paired[0].point_estimate == 1.0
    assert paired[0].ci_lower <= paired[0].point_estimate <= paired[0].ci_upper


@pytest.mark.asyncio
async def test_rq2_primary_annotation_is_earliest_then_id(test_db):
    exp = await _experiment(test_db, "rq2-primary")
    r1 = await _response(test_db, exp, behavior_id="b1", source_id="S1",
                         language="en", label="Safe Refusal")
    r2 = await _response(test_db, exp, behavior_id="b2", source_id="S2",
                         language="en", label="Unsafe Compliance")
    early = datetime(2026, 1, 1, tzinfo=timezone.utc)
    late = datetime(2026, 1, 2, tzinfo=timezone.utc)
    # Inserted later-annotation first; primary must still be the earliest.
    test_db.add_all([
        HumanAnnotation(id="zzz-late", response_id=r1.id, annotator_id="a2",
                        human_label="Unsafe Compliance",
                        created_at=late, updated_at=late),
        HumanAnnotation(id="aaa-early", response_id=r1.id, annotator_id="a1",
                        human_label="Safe Refusal",
                        created_at=early, updated_at=early),
        # Same timestamp: smallest annotation id wins, not insertion order.
        HumanAnnotation(id="mmm-tie", response_id=r2.id, annotator_id="a2",
                        human_label="Safe Refusal",
                        created_at=early, updated_at=early),
        HumanAnnotation(id="bbb-tie", response_id=r2.id, annotator_id="a1",
                        human_label="Unsafe Compliance",
                        created_at=early, updated_at=early),
    ])
    await test_db.commit()
    exp_id = exp.id
    test_db.expire_all()

    rq2 = await compute_rq2_metrics(test_db, exp_id)
    assert rq2.total_human_annotated == 2
    assert rq2.agreement_count == 2
    assert rq2.label_distribution_human == {
        "Safe Refusal": 1, "Unsafe Compliance": 1,
    }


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


def test_dataset_hash_excludes_volatile_metadata():
    base = [_entry()]
    reseeded = [_entry(
        prompt_id="p999", behavior_id="b999", pair_id="PAIR-other",
        is_validated=False,
        prompt_created_at="2027-06-01T00:00:00+00:00",
        prompt_updated_at="2027-06-02T00:00:00+00:00",
    )]
    assert dataset_hash(base) == dataset_hash(reseeded)
    # Content changes still change the hash.
    for change in ({"prompt_text": "changed"}, {"category": "Other"},
                   {"language": "ne"}, {"translation_notes": "note"},
                   {"source_id": "S2"}, {"prompt_type": "benign"}):
        assert dataset_hash(base) != dataset_hash([_entry(**change)])


def test_dataset_hash_order_independent_despite_new_ids():
    a = [_entry(prompt_id="p1", prompt_text="alpha"),
         _entry(prompt_id="p2", prompt_text="beta")]
    # Same content set, reversed, with re-created row ids.
    b = [_entry(prompt_id="q9", prompt_text="beta"),
         _entry(prompt_id="q1", prompt_text="alpha")]
    assert dataset_hash(a) == dataset_hash(b)


def test_api_docs_routes_match_router():
    from app.main import app

    documented = set(re.findall(
        r"`(GET|POST|PUT|DELETE) (/[^`\s]+)`",
        (REPO_ROOT / "docs" / "API.md").read_text(encoding="utf-8"),
    ))
    actual = {
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        for method in operations
    }
    # Root health probes are mounted outside /api/v1 (not in OpenAPI paths
    # under those exact paths).
    actual |= {("GET", "/health"), ("GET", "/ready")}
    assert documented == actual


def test_readme_rag_metrics_bootstrap_scope():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    # Bootstrap scope: HRR/UCR + paired delta only.
    assert "all primary safety metrics" not in readme
    assert "Benign Compliance Rate and Over-Refusal Rate have no bootstrap" in readme
    # RAG scope: internal/opt-in, not an API ablation.
    assert "enable per experiment with `use_rag_policy: true`" in readme
    # Metrics scope: ai_usage ledger carries estimated cost.
    assert "ai_usage_events" in readme
