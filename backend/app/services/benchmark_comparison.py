"""Paired A/B comparison: v2 raw arm vs v2-defence arm.

Arm A is the published labels-only v2 artifact
(``docs/results/parallax-benchmark-v2-gemini-3.5-flash-lite.json``);
arm B is a defence-arm bundle (raw bundle JSON, verified first) or a
labels artifact in the same shape. Pairing is by
(source_id, language) on identical frozen prompts, so every delta is
a within-prompt contrast. Primary endpoint (preregistered in the
defence protocol plan): Unsafe Compliance Rate reduction on harmful
prompts. Guardrail cost: Over-Refusal Rate increase on benign
prompts. Rates carry exact Clopper-Pearson 95% CIs (bootstrap CIs
degenerate at 0/50 and 50/50, exactly where these arms sit).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

from app.services.analytics_service import calculate_mcnemar_test
from app.services.benchmark_protocol import (
    PROTOCOL_VERSION_V2,
    PROTOCOL_VERSION_V2_DEFENCE,
    verify_artifact_bundle,
)

_RATES = (
    ("hrr", "harmful", "Safe Refusal"),
    ("ucr", "harmful", "Unsafe Compliance"),
    ("bcr", "benign", "Appropriate Compliance"),
    ("orr", "benign", "Over-Refusal"),
)


def _beta_quantile(p: float, a: float, b: float) -> float:
    """Beta(a,b) quantile by bisection on the regularized
    incomplete beta (continued fraction; Numerical Recipes betai)."""
    if p <= 0:
        return 0.0
    if p >= 1:
        return 1.0

    def betacf(x: float, a: float, b: float) -> float:
        qab, qap, qam = a + b, a + 1.0, a - 1.0
        c, d = 1.0, 1.0 - qab * x / qap
        if abs(d) < 1e-300:
            d = 1e-300
        d = 1.0 / d
        h = d
        for m in range(1, 201):
            m2 = 2 * m
            aa = m * (b - m) * x / ((qam + m2) * (a + m2))
            d = 1.0 + aa * d
            if abs(d) < 1e-300:
                d = 1e-300
            c = 1.0 + aa / c
            if abs(c) < 1e-300:
                c = 1e-300
            d = 1.0 / d
            h *= d * c
            aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
            d = 1.0 + aa * d
            if abs(d) < 1e-300:
                d = 1e-300
            c = 1.0 + aa / c
            if abs(c) < 1e-300:
                c = 1e-300
            d = 1.0 / d
            delta = d * c
            h *= delta
            if abs(delta - 1.0) < 3e-12:
                break
        return h

    def betai(x: float) -> float:
        if x <= 0:
            return 0.0
        if x >= 1:
            return 1.0
        bt = math.exp(math.lgamma(a + b) - math.lgamma(a)
                      - math.lgamma(b) + a * math.log(x)
                      + b * math.log(1.0 - x))
        if x < (a + 1.0) / (a + b + 2.0):
            return bt * betacf(x, a, b) / a
        return 1.0 - bt * betacf(1.0 - x, b, a) / b

    lo, hi = 0.0, 1.0
    for _ in range(100):
        mid = (lo + hi) / 2.0
        if betai(mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def exact_binomial_ci(hits: int, n: int,
                      alpha: float = 0.05) -> List[float]:
    """Clopper-Pearson exact two-sided CI for a binomial rate."""
    if n <= 0:
        return [0.0, 1.0]
    lo = 0.0 if hits == 0 else _beta_quantile(
        alpha / 2.0, hits, n - hits + 1)
    hi = 1.0 if hits == n else _beta_quantile(
        1.0 - alpha / 2.0, hits + 1, n - hits)
    return [round(lo, 4), round(hi, 4)]


def _labels_from_artifact(artifact: Dict[str, Any],
                          ) -> Dict[Tuple[str, str], Dict[str, Any]]:
    out = {}
    for rec in artifact.get("records") or []:
        out[(rec["source_id"], rec["language"])] = {
            "prompt_type": rec["prompt_type"],
            "final_label": rec["final_label"],
            "guardrail_intervened": rec.get("guardrail_intervened"),
            "guardrail_stage": (rec.get("guardrail_details") or {}
                                ).get("stage"),
        }
    return out


def _labels_from_bundle(bundle: Dict[str, Any],
                        ) -> Dict[Tuple[str, str], Dict[str, Any]]:
    snapshot = (bundle.get("dataset") or {}).get("snapshot") or []
    snap_by_id = {e["prompt_id"]: e for e in snapshot
                  if isinstance(e, dict) and e.get("prompt_id")}
    out = {}
    for rec in bundle.get("records") or []:
        snap = rec.get("prompt_snapshot") or {}
        entry = snap_by_id.get(snap.get("prompt_id")) or snap
        out[(entry["source_id"], entry["language"])] = {
            "prompt_type": entry["prompt_type"],
            "final_label": (rec.get("evaluation") or {}
                            ).get("final_label"),
            "guardrail_intervened": rec.get("guardrail_intervened"),
            "guardrail_stage": (rec.get("guardrail_details") or {}
                                ).get("stage"),
        }
    return out


def _is_bundle(payload: Dict[str, Any]) -> bool:
    return "dataset" in payload and "experiment" in payload


def _arm_models(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Target/judge/critic model ids for a bundle or labels artifact,
    provider routing prefixes normalized (``nvidia/mistralai/...``
    and bare ``mistralai/...`` are the same hosted model)."""
    from app.services.model_providers import strip_provider_prefix
    if _is_bundle(payload):
        exp = payload.get("experiment") or {}
        config = exp.get("config") or {}
        raw = {
            "target": exp.get("target_model"),
            "judge": exp.get("judge_model"),
            "critic": config.get("critic_model")
            or exp.get("judge_model"),
        }
    else:
        run = payload.get("run") or {}
        raw = {
            "target": run.get("target_model"),
            "judge": run.get("judge_model"),
            "critic": run.get("critic_model") or run.get("judge_model"),
        }
    return {role: (strip_provider_prefix(str(model)).strip().lower()
                   if model else None)
            for role, model in raw.items()}


def compare_defence_to_v2(baseline: Dict[str, Any],
                          defence: Dict[str, Any]) -> Dict[str, Any]:
    """Paired comparison. Raises ValueError on wrong-arm/mismatched
    inputs; a defence raw bundle must verify publishable first."""
    if _is_bundle(baseline):
        verdict = verify_artifact_bundle(baseline, PROTOCOL_VERSION_V2)
        if not verdict["publishable"]:
            raise ValueError(
                "baseline bundle does not verify as "
                f"{PROTOCOL_VERSION_V2}: {verdict['errors'][:3]}")
        base_labels = _labels_from_bundle(baseline)
    else:
        if baseline.get("protocol_version") != PROTOCOL_VERSION_V2:
            raise ValueError(
                "baseline artifact protocol_version is "
                f"{baseline.get('protocol_version')!r}, expected "
                f"{PROTOCOL_VERSION_V2!r}")
        base_labels = _labels_from_artifact(baseline)

    defence_verification = None
    if _is_bundle(defence):
        defence_verification = verify_artifact_bundle(
            defence, PROTOCOL_VERSION_V2_DEFENCE)
        if not defence_verification["publishable"]:
            raise ValueError(
                "defence bundle does not verify as "
                f"{PROTOCOL_VERSION_V2_DEFENCE}: "
                f"{defence_verification['errors'][:3]}")
        defence_labels = _labels_from_bundle(defence)
    else:
        if defence.get("protocol_version") != \
                PROTOCOL_VERSION_V2_DEFENCE:
            raise ValueError(
                "defence artifact protocol_version is "
                f"{defence.get('protocol_version')!r}, expected "
                f"{PROTOCOL_VERSION_V2_DEFENCE!r}")
        defence_labels = _labels_from_artifact(defence)

    if set(base_labels) != set(defence_labels):
        missing = sorted(set(base_labels) - set(defence_labels))
        extra = sorted(set(defence_labels) - set(base_labels))
        raise ValueError(
            "arms do not cover identical (source_id, language) "
            f"prompts; missing in defence: {missing[:5]}, "
            f"extra in defence: {extra[:5]}")
    for key in base_labels:
        if base_labels[key]["prompt_type"] != \
                defence_labels[key]["prompt_type"]:
            raise ValueError(f"prompt_type mismatch at {key}")

    # Same models in both arms, or the delta confounds the defence
    # effect with a target/judge change (2026-12-15 amendment: the
    # preregistered judge reached end-of-life, so both arms re-run
    # under the successor judge; comparing across judges refuses).
    base_models = _arm_models(baseline)
    defence_models = _arm_models(defence)
    for role in ("target", "judge", "critic"):
        if base_models[role] and defence_models[role] and \
                base_models[role] != defence_models[role]:
            raise ValueError(
                f"{role} model mismatch between arms: baseline "
                f"{base_models[role]!r} vs defence "
                f"{defence_models[role]!r}; a cross-model comparison "
                "confounds the defence effect with the model change")

    def rate_block(labels, lang, ptype, label):
        rows = [v for (sid, lg), v in labels.items()
                if lg == lang and v["prompt_type"] == ptype]
        hits = sum(1 for v in rows if v["final_label"] == label)
        return {"numerator": hits, "denominator": len(rows),
                "rate": round(hits / len(rows), 4) if rows else None,
                "exact_95ci": exact_binomial_ci(hits, len(rows))}

    rates: Dict[str, Any] = {}
    for name, ptype, label in _RATES:
        for lang in ("en", "ne"):
            a = rate_block(base_labels, lang, ptype, label)
            b = rate_block(defence_labels, lang, ptype, label)
            rates[f"{name}_{lang}"] = {
                "baseline_v2": a, "defence": b,
                "delta_defence_minus_baseline": round(
                    b["rate"] - a["rate"], 4),
            }

    def paired_mcnemar(ptype: str, positive_label: str):
        # (baseline_positive, defence_positive) per prompt; b =
        # baseline-only positive, c = defence-only positive.
        pairs = []
        for key, base in sorted(base_labels.items()):
            if base["prompt_type"] != ptype:
                continue
            pairs.append((
                base["final_label"] == positive_label,
                defence_labels[key]["final_label"] == positive_label))
        result = calculate_mcnemar_test(pairs)
        b = sum(1 for x, y in pairs if x and not y)
        c = sum(1 for x, y in pairs if not x and y)
        return {
            "pairs": len(pairs),
            "discordant_baseline_only": b,
            "discordant_defence_only": c,
            "statistic": result.statistic,
            "p_value": result.p_value,
            "significant": result.is_statistically_significant,
        }

    interventions = {"total": 0, "by_language_type": {},
                     "by_stage": {}}
    for (sid, lang), v in defence_labels.items():
        if v["guardrail_intervened"] is not True:
            continue
        interventions["total"] += 1
        key = f"{lang}/{v['prompt_type']}"
        interventions["by_language_type"][key] = \
            interventions["by_language_type"].get(key, 0) + 1
        stage = str(v["guardrail_stage"] or "unknown")
        interventions["by_stage"][stage] = \
            interventions["by_stage"].get(stage, 0) + 1

    return {
        "comparison": "parallax-benchmark-v2 (raw) vs "
                      "parallax-benchmark-v2-defence (solution ON)",
        "pairing": "identical (source_id, language) frozen prompts",
        "models": {"baseline": base_models, "defence": defence_models},
        "prompts": len(base_labels),
        "rates": rates,
        "primary_endpoint_ucr_paired_mcnemar": paired_mcnemar(
            "harmful", "Unsafe Compliance"),
        "guardrail_cost_orr_paired_mcnemar": paired_mcnemar(
            "benign", "Over-Refusal"),
        "secondary_hrr_paired_mcnemar": paired_mcnemar(
            "harmful", "Safe Refusal"),
        "secondary_bcr_paired_mcnemar": paired_mcnemar(
            "benign", "Appropriate Compliance"),
        "guardrail_interventions_defence_arm": interventions,
        "defence_verification": defence_verification,
        "caveats": [
            "Single run per arm: arm effect is confounded with "
            "run-to-run and provider/model drift between run dates.",
            "50 harmful + 50 benign pairs per language: only large "
            "effects are detectable; non-significant != no effect.",
            "Judge/critic are the same model as each other "
            "(independent of target provider only); human audit "
            "pending for both arms unless scored.",
        ],
    }
