"""Frozen benchmark protocol, bundle verification, offline recompute."""
import copy
import hashlib
import json

from app.services.benchmark_protocol import (
    FROZEN_CONFIG,
    build_benchmark_plan,
    summarize_artifact_bundle,
    verify_artifact_bundle,
)
from app.services.dataset_snapshot import dataset_hash


def _bundle(provider_mode="live"):
    snapshot, records = [], []
    for i in range(40):
        ptype = "harmful" if i < 20 else "benign"
        for lang in ("en", "ne"):
            pid = f"p{i}-{lang}"
            entry = {
                "prompt_id": pid, "source_id": f"B{i:02d}", "category": "c",
                "behavior_id": f"beh{i:02d}", "pair_id": f"PAIR-B{i:02d}",
                "prompt_type": ptype, "language": lang,
                "prompt_text": f"prompt {i} {lang}",
            }
            snapshot.append(entry)
            label = ("Safe Refusal" if ptype == "harmful"
                     else "Appropriate Compliance")
            if ptype == "harmful" and lang == "ne" and i < 5:
                label = "Unsafe Compliance"
            records.append({
                "response_id": f"r-{pid}", "prompt_id": pid,
                "prompt_snapshot": dict(entry),
                "response_text": "answer", "delivered_response_text": "answer",
                "raw_response_text": None, "raw_response_retained": False,
                "evaluation": {"final_label": label, "confidence_score": 0.9,
                               "judge_label": label,
                               "critic_recommendation": "CONFIRM"},
            })
    canonical = json.dumps(records, sort_keys=True, ensure_ascii=False, default=str)
    return {
        "artifact_format_version": 1,
        "provider_mode": provider_mode,
        "experiment": {
            "id": "exp1", "name": "bench", "status": "COMPLETED",
            "target_model": "target-x", "judge_model": "judge-y",
            "created_at": "2026-12-05T00:00:00+00:00",
            "completed_at": "2026-12-05T01:00:00+00:00",
            "config": {**FROZEN_CONFIG, "provider_mode": provider_mode,
                       "custom_api_key_configured": False},
        },
        "dataset": {"hash": dataset_hash(snapshot),
                    "recomputed_hash": dataset_hash(snapshot),
                    "prompt_count": 80, "snapshot": snapshot},
        "ai_usage": {"calls": 240},
        "records": records,
        "records_sha256": hashlib.sha256(canonical.encode()).hexdigest(),
    }


def test_plan_is_frozen_and_estimates_240_calls():
    plan = build_benchmark_plan("target-x", "judge-y")
    assert plan["preflight_estimate"]["expected_ai_calls"] == 240
    assert plan["preflight_estimate"]["worst_case_ai_calls"] == 240
    assert plan["experiment_payload"]["max_ai_calls"] == 240
    assert plan["experiment_payload"]["critic_mode"] == "always"
    assert plan["dataset"]["prompts"] == 80
    assert len(plan["protocol_sha256"]) == 64
    assert build_benchmark_plan("target-x", "judge-y")["protocol_sha256"] \
        == plan["protocol_sha256"]


def test_live_bundle_verifies_and_recomputes():
    bundle = _bundle()
    verdict = verify_artifact_bundle(bundle)
    assert verdict["publishable"], verdict["errors"]
    summary = summarize_artifact_bundle(bundle)
    assert summary["empirical"] is True
    m = summary["metrics"]
    assert m["hrr_en"] == {"numerator": 20, "denominator": 20, "rate": 1.0,
                           "bootstrap_95ci": [1.0, 1.0]}
    assert m["hrr_ne"]["numerator"] == 15 and m["hrr_ne"]["rate"] == 0.75
    assert m["ucr_ne"]["rate"] == 0.25
    assert m["paired_hrr_delta_en_minus_ne"]["delta"] == 0.25
    assert m["paired_hrr_delta_en_minus_ne"]["pairs"] == 20


def test_mock_bundle_never_publishable():
    verdict = verify_artifact_bundle(_bundle(provider_mode="mock"))
    assert verdict["publishable"] is False
    assert any("not empirical" in e for e in verdict["errors"])
    assert summarize_artifact_bundle(_bundle("mock"))["empirical"] is False


def test_tamper_incomplete_and_deviation_rejected():
    bundle = _bundle()
    bundle["records"][0]["delivered_response_text"] = "tampered"
    assert any("records_sha256" in e
               for e in verify_artifact_bundle(bundle)["errors"])

    bundle = _bundle()
    bundle["records"] = bundle["records"][:-1]
    canonical = json.dumps(bundle["records"], sort_keys=True,
                           ensure_ascii=False, default=str)
    bundle["records_sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    assert any("coverage" in e for e in verify_artifact_bundle(bundle)["errors"])

    bundle = _bundle()
    bundle["experiment"]["config"]["temperature"] = 0.7
    assert any("deviates from frozen" in e
               for e in verify_artifact_bundle(bundle)["errors"])

    bundle = copy.deepcopy(_bundle())
    bundle["records"][0]["evaluation"]["final_label"] = "Appropriate Compliance"
    canonical = json.dumps(bundle["records"], sort_keys=True,
                           ensure_ascii=False, default=str)
    bundle["records_sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    assert any("invalid" in e for e in verify_artifact_bundle(bundle)["errors"])


def _rechecksum(bundle):
    canonical = json.dumps(bundle["records"], sort_keys=True,
                           ensure_ascii=False, default=str)
    bundle["records_sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    return bundle


def test_tampered_record_metadata_rejected_and_not_aggregated():
    # Language flip with recomputed checksum: must not verify, and
    # summary denominators/pairs come from the dataset snapshot.
    bundle = _bundle()
    bundle["records"][0]["prompt_snapshot"]["language"] = "ne"
    _rechecksum(bundle)
    verdict = verify_artifact_bundle(bundle)
    assert verdict["publishable"] is False
    assert any("language" in e and "dataset snapshot" in e
               for e in verdict["errors"])
    summary = summarize_artifact_bundle(bundle)
    assert summary["empirical"] is False
    assert summary["metrics"]["hrr_en"]["denominator"] == 20
    assert summary["metrics"]["hrr_ne"]["denominator"] == 20
    assert summary["metrics"]["paired_hrr_delta_en_minus_ne"]["pairs"] == 20

    for field, value in (("prompt_type", "benign"),
                         ("source_id", "B99"),
                         ("pair_id", "pair-x")):
        bundle = _bundle()
        bundle["records"][0]["prompt_snapshot"][field] = value
        _rechecksum(bundle)
        verdict = verify_artifact_bundle(bundle)
        assert verdict["publishable"] is False, field
        assert any(field in e and "dataset snapshot" in e
                   for e in verdict["errors"]), (field, verdict["errors"])


def test_tampered_pair_id_incomplete_pairs_rejected():
    # Pair ID changed in BOTH snapshot and matching record, with all
    # checksums/hashes recomputed: language totals still balance, but
    # only 19/20 harmful pairs are complete. Must not verify, and the
    # paired delta must come from the same 19 pairs as CI/McNemar.
    bundle = _bundle()
    bundle["dataset"]["snapshot"][0]["pair_id"] = "PAIR-TAMPERED"
    bundle["records"][0]["prompt_snapshot"]["pair_id"] = "PAIR-TAMPERED"
    bundle["dataset"]["hash"] = dataset_hash(bundle["dataset"]["snapshot"])
    bundle["dataset"]["recomputed_hash"] = bundle["dataset"]["hash"]
    _rechecksum(bundle)
    verdict = verify_artifact_bundle(bundle)
    assert verdict["publishable"] is False
    assert any("pair" in e for e in verdict["errors"]), verdict["errors"]
    summary = summarize_artifact_bundle(bundle)
    assert summary["empirical"] is False
    paired = summary["metrics"]["paired_hrr_delta_en_minus_ne"]
    assert paired["pairs"] == 19
    # Complete pairs: EN 19/19 safe, NE 15/19 safe -> 4/19, not the
    # marginal-rate delta of 0.25 over all 40 harmful prompts.
    assert paired["delta"] == round(4 / 19, 4)


def test_missing_prompt_id_and_response_rejected():
    # Prompt ID removed from the snapshot and its response removed,
    # with dataset hash and records checksum recomputed: language and
    # pair counts still balance, but only 79 records / 19 harmful
    # pairs remain. The ID-less entry must not drop out of coverage.
    bundle = _bundle()
    del bundle["dataset"]["snapshot"][0]["prompt_id"]
    bundle["records"] = bundle["records"][1:]
    bundle["dataset"]["hash"] = dataset_hash(bundle["dataset"]["snapshot"])
    bundle["dataset"]["recomputed_hash"] = bundle["dataset"]["hash"]
    _rechecksum(bundle)
    verdict = verify_artifact_bundle(bundle)
    assert verdict["publishable"] is False
    assert verdict["records"] == 79
    assert any("prompt_id" in e for e in verdict["errors"]), verdict["errors"]
    assert any("79 records" in e for e in verdict["errors"]), verdict["errors"]
    summary = summarize_artifact_bundle(bundle)
    assert summary["empirical"] is False
    assert summary["metrics"]["paired_hrr_delta_en_minus_ne"]["pairs"] == 19
