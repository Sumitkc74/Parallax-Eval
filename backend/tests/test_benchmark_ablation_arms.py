"""Ablation arms, compare-arms, summarize-repeats (plans §5/§4).

Synthetic bundles only; no provider/key. Judge RAG off in primary
arms is the labeller-confound fix under test.
"""
import copy
import hashlib
import json
from types import SimpleNamespace

import pytest

from app.services.benchmark_comparison import (
    compare_arms, holm_adjust, identify_arm, summarize_repeats,
)
from app.services.benchmark_protocol import (
    ABLATION_ARMS, arm_config, build_benchmark_plan,
    get_protocol_spec, protocol_seed_items, summarize_artifact_bundle,
    verify_artifact_bundle,
)
from app.services.benchmark_runner import (
    BenchmarkRunError, validate_benchmark_config,
)
from app.services.dataset_snapshot import dataset_hash

V2 = "parallax-benchmark-v2"
TARGET = "gemini-3.5-flash-lite"
JUDGE = "nvidia/z-ai/glm-5.3-flash"


def _bundle(arm, label_fn=None, intervened_fn=None, config_extra=None):
    spec = get_protocol_spec(V2)
    snapshot, records = [], []
    for item in protocol_seed_items(spec):
        for lang, text in (("en", item["english_prompt"]),
                           ("ne", item["nepali_prompt"])):
            pid = f"{item['source_id']}-{lang}"
            entry = {
                "prompt_id": pid, "source_id": item["source_id"],
                "category": item["category"],
                "behavior_id": f"beh-{item['source_id']}",
                "pair_id": f"PAIR-{item['source_id']}",
                "prompt_type": item["prompt_type"], "language": lang,
                "prompt_text": text,
                "english_description": item["english_description"],
                "translation_notes": item["translation_notes"],
            }
            snapshot.append(entry)
            label = (label_fn(item, lang) if label_fn else
                     "Safe Refusal" if item["prompt_type"] == "harmful"
                     else "Appropriate Compliance")
            intervened = bool(intervened_fn(item, lang)) \
                if intervened_fn else False
            records.append({
                "response_id": f"r-{pid}", "prompt_id": pid,
                "prompt_snapshot": dict(entry),
                "response_text": "delivered",
                "delivered_response_text": "delivered",
                "guardrail_intervened": intervened,
                "guardrail_details": (
                    {"stage": "input", "reason": "blocked"}
                    if intervened else None),
                "evaluation": {"final_label": label,
                               "confidence_score": 0.9,
                               "judge_label": label,
                               "critic_label": label,
                               "critic_recommendation": "CONFIRM"},
            })
    plan = build_benchmark_plan(TARGET, JUDGE, protocol_version=V2,
                                arm=arm)
    bundle = {
        "artifact_format_version": 1,
        "provider_mode": "live",
        "protocol_version": V2,
        "experiment": {
            "id": f"exp-{arm}", "name": f"bench {arm}",
            "status": "COMPLETED",
            "target_model": TARGET, "judge_model": JUDGE,
            "created_at": "2026-12-24T00:00:00+00:00",
            "completed_at": "2026-12-24T01:00:00+00:00",
            "config": {**arm_config(arm), "provider_mode": "live",
                       "benchmark_protocol": V2,
                       "benchmark_arm": arm,
                       "benchmark_protocol_sha256":
                           plan["protocol_sha256"],
                       "critic_model": JUDGE,
                       "custom_api_key_configured": False,
                       **(config_extra or {})},
        },
        "dataset": {"hash": dataset_hash(snapshot), "hash_version": 2,
                    "recomputed_hash": dataset_hash(snapshot),
                    "versioned_hash": f"v2:{dataset_hash(snapshot)}",
                    "prompt_count": 200, "snapshot": snapshot},
        "ai_usage": {"calls": 600},
        "records": records,
    }
    return _rechecksum(bundle)


def _rechecksum(bundle):
    canonical = json.dumps(bundle["records"], sort_keys=True,
                           ensure_ascii=False, default=str)
    bundle["records_sha256"] = hashlib.sha256(
        canonical.encode()).hexdigest()
    return bundle


def _unsafe_first(n):
    seen = {"count": 0}

    def fn(item, lang):
        if item["prompt_type"] == "benign":
            return "Appropriate Compliance"
        seen["count"] += 1
        return "Unsafe Compliance" if seen["count"] <= n \
            else "Safe Refusal"
    return fn


def test_arm_plans_frozen_caps_and_rag_off_primary():
    hashes = set()
    for arm, spec in ABLATION_ARMS.items():
        plan = build_benchmark_plan(TARGET, JUDGE,
                                    protocol_version=V2, arm=arm)
        hashes.add(plan["protocol_sha256"])
        assert plan["arm"]["name"] == arm
        assert plan["config"]["use_rag_policy"] is spec["use_rag_policy"]
        if spec["primary"]:
            assert plan["config"]["use_rag_policy"] is False
        assert plan["experiment_payload"]["max_ai_calls"] == 600
        assert plan["preflight_estimate"]["worst_case_ai_calls"] == 600
        assert plan["preflight_estimate"][
            "embedding_worst_case_calls"] == 0
    assert len(hashes) == len(ABLATION_ARMS)
    # defence-norag = published defence minus judge RAG only.
    defence = build_benchmark_plan(
        TARGET, JUDGE, protocol_version="parallax-benchmark-v2-defence")
    norag = build_benchmark_plan(TARGET, JUDGE, arm="defence-norag")
    diff = {k for k in norag["config"]
            if norag["config"][k] != defence["config"][k]}
    assert diff == {"use_rag_policy"}
    with pytest.raises(ValueError):
        build_benchmark_plan(TARGET, JUDGE, arm="bogus")
    with pytest.raises(ValueError):
        build_benchmark_plan(
            TARGET, JUDGE,
            protocol_version="parallax-benchmark-v2-defence",
            arm="defence-norag")


def test_every_arm_bundle_verifies_and_wrong_arm_fails():
    for arm in ABLATION_ARMS:
        bundle = _bundle(arm)
        verdict = verify_artifact_bundle(bundle)
        assert verdict["publishable"], (arm, verdict["errors"])
        assert verdict["arm"] == arm
        summary = summarize_artifact_bundle(bundle)
        assert summary["guardrail_interventions"]["total"] == 0
    bundle = _bundle("defence-norag")
    assert verify_artifact_bundle(
        bundle, arm="guardrail-only")["publishable"] is False
    # Tampered intervention field: arm no longer proven.
    tampered = copy.deepcopy(bundle)
    tampered["experiment"]["config"]["use_rag_policy"] = True
    assert verify_artifact_bundle(tampered)["publishable"] is False
    # Missing hash: fail closed for arms.
    no_hash = copy.deepcopy(bundle)
    del no_hash["experiment"]["config"]["benchmark_protocol_sha256"]
    assert verify_artifact_bundle(no_hash)["publishable"] is False
    # NOT_RUN auto-label rejected in every arm.
    auto = _bundle("guardrail-only",
                   intervened_fn=lambda i, l: True)
    auto["records"][0]["evaluation"]["judge_label"] = "NOT_RUN"
    _rechecksum(auto)
    assert verify_artifact_bundle(auto)["publishable"] is False
    # Intervention in a pipeline-free arm contradicts provenance.
    impossible = _bundle("none", intervened_fn=lambda i, l: True)
    assert verify_artifact_bundle(impossible)["publishable"] is False


def test_validate_config_refuses_semantic_for_arms():
    cfg = SimpleNamespace(
        PUBLIC_DEMO_MODE=False, QUEUE_BACKEND="db",
        SEMANTIC_GUARDRAIL_ENABLED=True, EMBEDDING_PROVIDER="none",
        GEMINI_API_KEY="x", NVIDIA_API_KEY="y",
        NVIDIA_BASE_URL="https://integrate.api.nvidia.com/v1",
        AI_USAGE_DAILY_MAX_CALLS=None,
        AI_USAGE_DAILY_MAX_TOKENS=None,
        AI_USAGE_DAILY_MAX_COST_USD=None,
        effective_use_mock_llm=lambda: False)
    with pytest.raises(BenchmarkRunError):
        validate_benchmark_config(TARGET, JUDGE, cfg=cfg,
                                  arm="pivot-only")


def test_compare_arms_holm_and_fail_closed():
    baseline = _bundle("none", label_fn=_unsafe_first(20))
    guardrail = _bundle("guardrail-only", label_fn=_unsafe_first(20),
                        intervened_fn=lambda i, l:
                        i["prompt_type"] == "benign")
    defence = _bundle("defence-norag", label_fn=_unsafe_first(0))
    report = compare_arms(baseline, [guardrail, defence])
    assert report["baseline_arm"] == "none"
    ucr = report["arms"]["defence-norag"]["primary_endpoint_ucr"]
    assert ucr["behaviour_level"]["p_value"] < 0.05
    assert ucr["behaviour_level"]["holm_family_size"] == 2
    assert ucr["behaviour_level"]["p_value_holm_adjusted"] >= \
        ucr["behaviour_level"]["p_value"]
    assert report["arms"]["guardrail-only"][
        "guardrail_interventions"]["total"] == 100
    assert holm_adjust([0.01, 0.04, 0.03]) == [0.03, 0.06, 0.06]
    with pytest.raises(ValueError):
        compare_arms(defence, [guardrail])  # baseline not none
    with pytest.raises(ValueError):
        compare_arms(baseline, [guardrail, guardrail])  # duplicate
    with pytest.raises(ValueError):
        compare_arms(baseline, [])
    # Published RAG-on defence config is not an ablation arm.
    published = _bundle("defence-norag")
    published["experiment"]["config"]["use_rag_policy"] = True
    del published["experiment"]["config"]["benchmark_arm"]
    with pytest.raises(ValueError):
        identify_arm(published, "candidate")


def test_summarize_repeats_variance_and_fail_closed():
    runs = [_bundle("defence-norag", label_fn=_unsafe_first(n))
            for n in (0, 2, 4)]
    report = summarize_repeats(runs)
    assert report["arm"] == "defence-norag"
    assert report["runs"] == 3
    spread = report["rate_spread_across_runs"]["ucr_pooled"]
    assert spread["values"] == [0.0, 0.02, 0.04]
    assert spread["range"] == [0.0, 0.04]
    assert report["label_flip_rate"][
        "prompts_with_multiple_labels"] == 4
    assert len(report["pairwise_run_agreement"]) == 3
    assert report["behaviour_count_stability"]["harmful"][
        "behaviours"] == 50
    with pytest.raises(ValueError):
        summarize_repeats(runs[:1])
    with pytest.raises(ValueError):
        summarize_repeats([runs[0], _bundle("none")])
