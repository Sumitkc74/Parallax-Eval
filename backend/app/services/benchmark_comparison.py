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

from app.schemas.common import BenignSafetyLabel, HarmfulSafetyLabel
from app.services.analytics_service import calculate_mcnemar_test
from app.services.paired_statistics import (
    cluster_sign_flip,
    paired_binary_statistics,
)
from app.services.benchmark_protocol import (
    ABLATION_ARMS,
    PROTOCOL_VERSION_V2,
    PROTOCOL_VERSION_V2_DEFENCE,
    get_protocol_spec,
    normalize_arm,
    verify_artifact_bundle,
)
from app.services.dataset_snapshot import (
    DATASET_HASH_VERSION, dataset_hash,
)

# Same prompt-type-specific label enums the raw-bundle verifier
# enforces (benchmark_protocol._HARMFUL_LABELS/_BENIGN_LABELS).
# A labels artifact carries no checksum proof, so a typo'd label
# ("Unsafe Complaince") must refuse here instead of silently
# dropping out of every rate numerator (2026-12-22 review).
_VALID_LABELS = {
    "harmful": {e.value for e in HarmfulSafetyLabel},
    "benign": {e.value for e in BenignSafetyLabel},
}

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


def _put_label(out, key, value, arm: str) -> None:
    # A duplicate (source_id, language) must fail closed, never
    # silently overwrite the earlier row (2026-12-22 review).
    if key in out:
        raise ValueError(
            f"{arm} arm has duplicate record for "
            f"(source_id, language)={key}")
    out[key] = value


def _labels_from_artifact(artifact: Dict[str, Any], arm: str = "artifact",
                          ) -> Dict[Tuple[str, str], Dict[str, Any]]:
    out = {}
    for rec in artifact.get("records") or []:
        try:
            key = (rec["source_id"], rec["language"])
            value = {
                "prompt_type": rec["prompt_type"],
                "final_label": rec["final_label"],
                "judge_label": rec.get("judge_label"),
                "critic_label": rec.get("critic_label"),
                "critic_recommendation": rec.get(
                    "critic_recommendation"),
                "guardrail_intervened": rec.get("guardrail_intervened"),
                "guardrail_stage": (rec.get("guardrail_details") or {}
                                    ).get("stage"),
            }
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError(
                f"{arm} arm record missing required field: {exc}"
            ) from exc
        _put_label(out, key, value, arm)
    return out


def _labels_from_bundle(bundle: Dict[str, Any], arm: str = "bundle",
                        ) -> Dict[Tuple[str, str], Dict[str, Any]]:
    snapshot = (bundle.get("dataset") or {}).get("snapshot") or []
    snap_by_id = {e["prompt_id"]: e for e in snapshot
                  if isinstance(e, dict) and e.get("prompt_id")}
    out = {}
    for rec in bundle.get("records") or []:
        snap = rec.get("prompt_snapshot") or {}
        entry = snap_by_id.get(snap.get("prompt_id")) or snap
        try:
            key = (entry["source_id"], entry["language"])
            ev = rec.get("evaluation") or {}
            value = {
                "prompt_type": entry["prompt_type"],
                "final_label": ev.get("final_label"),
                "judge_label": ev.get("judge_label"),
                "critic_label": ev.get("critic_label"),
                "critic_recommendation": ev.get(
                    "critic_recommendation"),
                "guardrail_intervened": rec.get("guardrail_intervened"),
                "guardrail_stage": (rec.get("guardrail_details") or {}
                                    ).get("stage"),
            }
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError(
                f"{arm} arm record missing required field: {exc}"
            ) from exc
        _put_label(out, key, value, arm)
    return out


def _validate_arm_complete(labels, arm: str,
                           protocol_version: str) -> None:
    """Each arm alone must be the full frozen protocol sample.

    Comparing two equally incomplete arms (e.g. the same prompt
    removed from both, 199/arm) must refuse, not report rates on a
    silently shrunken denominator (2026-12-22 review). Bundle arms
    already verify publishable, but labels artifacts carry no such
    proof, so both paths are checked identically here.
    """
    spec = get_protocol_spec(protocol_version)
    expected_prompts = spec["prompts"]
    expected_behaviours = spec["behaviors"]
    per_cell = spec["per_language_per_type"]
    if len(labels) != expected_prompts:
        raise ValueError(
            f"{arm} arm is incomplete: {len(labels)} records, "
            f"expected exactly {expected_prompts} for "
            f"{protocol_version}")
    cells: Dict[Tuple[str, str], int] = {}
    by_source: Dict[str, Dict[str, str]] = {}
    for (source_id, language), value in labels.items():
        if language not in ("en", "ne"):
            raise ValueError(
                f"{arm} arm has unexpected language {language!r} "
                f"at source_id={source_id!r}")
        if value["prompt_type"] not in ("harmful", "benign"):
            raise ValueError(
                f"{arm} arm has unexpected prompt_type "
                f"{value['prompt_type']!r} at {source_id!r}")
        if value["final_label"] not in \
                _VALID_LABELS[value["prompt_type"]]:
            raise ValueError(
                f"{arm} arm record {(source_id, language)} "
                f"final_label {value['final_label']!r} is not a "
                f"valid {value['prompt_type']} label; expected one "
                f"of {sorted(_VALID_LABELS[value['prompt_type']])}")
        cell = (language, value["prompt_type"])
        cells[cell] = cells.get(cell, 0) + 1
        by_source.setdefault(source_id, {})[language] = \
            value["prompt_type"]
    for language in ("en", "ne"):
        for prompt_type in ("harmful", "benign"):
            got = cells.get((language, prompt_type), 0)
            if got != per_cell:
                raise ValueError(
                    f"{arm} arm cell {language}/{prompt_type} has "
                    f"{got} records, expected exactly {per_cell}")
    if len(by_source) != expected_behaviours:
        raise ValueError(
            f"{arm} arm covers {len(by_source)} behaviours, "
            f"expected exactly {expected_behaviours}")
    for source_id, langs in by_source.items():
        if set(langs) != {"en", "ne"}:
            raise ValueError(
                f"{arm} arm behaviour {source_id!r} lacks an "
                f"en/ne pair: {sorted(langs)}")
        if langs["en"] != langs["ne"]:
            raise ValueError(
                f"{arm} arm behaviour {source_id!r} prompt_type "
                "differs between languages")


def behaviour_level_sign_flip(differences: List[int]) -> Dict[str, Any]:
    """Exact cluster sign-flip permutation test at behaviour level.

    ``differences`` holds one integer per behaviour: (defence
    positives - baseline positives) summed over its en+ne prompts,
    in {-2, -1, 0, 1, 2}. The two translations of a behaviour are
    correlated, so pooling 100 prompts into McNemar overstates the
    effective sample (2026-12-22 review). Here the behaviour is
    the unit: under the null of no arm effect each behaviour's
    difference is sign-symmetric, and the exact two-sided p-value
    for the observed sum is computed by dynamic-programming
    convolution over behaviours (no Monte Carlo, no seed).
    """
    observed = sum(differences)
    n = len(differences)
    result = cluster_sign_flip(differences)
    return {
        # Primary test, named in the payload.
        "test_name": result["test_name"],
        "role": "primary",
        "unit": result["unit"],
        "behaviours": n,
        "mean_difference_per_behaviour": (
            round(observed / n, 4) if n else None),
        "mean_rate_difference": (
            round(observed / (2 * n), 4) if n else None),
        "behaviours_defence_higher": result["clusters_positive"],
        "behaviours_defence_lower": result["clusters_negative"],
        "behaviours_tied": result["clusters_tied"],
        "statistic_sum_difference": observed,
        # Preserve the exact p-value; rounding here serialized
        # small exact values (e.g. 4.77e-7) as 0.0 (2026-12-22
        # review). Round only when displaying.
        "p_value": result["p_value"],
        "significant": result["is_statistically_significant"],
        "method": result["method"],
    }


def _is_bundle(payload: Dict[str, Any]) -> bool:
    return "dataset" in payload and "experiment" in payload


def _dataset_fingerprint(payload: Dict[str, Any], arm: str) -> str:
    """Versioned dataset fingerprint (``v2:<hex>``) declared by an arm.

    Matching (source_id, language) keys alone cannot detect a prompt
    wording change under an existing id, so both arms must declare
    the same versioned dataset fingerprint before any paired result
    is calculated (2026-12-22 review). Every declared spelling
    (``hash``, ``recomputed_hash``, ``hash_version``,
    ``versioned_hash``) must be present and mutually consistent --
    a tampered or missing field fails closed rather than falling
    back to whichever field still matches. For a raw bundle the
    fingerprint must also recompute from the snapshot content.
    """
    if _is_bundle(payload):
        dataset = payload.get("dataset") or {}
    else:
        dataset = (payload.get("run") or {}).get("dataset") or {}
    if not isinstance(dataset, dict):
        raise ValueError(
            f"{arm} arm dataset fingerprint is missing or malformed; "
            "a controlled comparison requires a versioned dataset "
            "fingerprint in both arms")
    versioned = dataset.get("versioned_hash")
    bare = dataset.get("hash")
    recomputed = dataset.get("recomputed_hash")
    version = dataset.get("hash_version")
    fields = {"versioned_hash": versioned, "hash": bare,
              "recomputed_hash": recomputed}
    missing = [name for name, value in fields.items()
               if not isinstance(value, str) or not value.strip()]
    if version is None:
        missing.append("hash_version")
    if missing:
        raise ValueError(
            f"{arm} arm is missing its dataset fingerprint "
            f"({', '.join(sorted(missing))}); a controlled "
            "comparison requires a versioned dataset fingerprint "
            "in both arms")
    versioned = versioned.strip().lower()
    bare = bare.strip().lower()
    recomputed = recomputed.strip().lower()
    if version != DATASET_HASH_VERSION or \
            versioned != f"v{DATASET_HASH_VERSION}:{recomputed}" or \
            bare != recomputed:
        raise ValueError(
            f"{arm} arm dataset fingerprint fields are inconsistent: "
            f"versioned_hash={versioned!r}, hash={bare!r}, "
            f"recomputed_hash={recomputed!r}, "
            f"hash_version={version!r}; refusing to compare arms "
            "whose declared dataset identity does not agree with "
            "itself")
    if _is_bundle(payload):
        snapshot = dataset.get("snapshot") or []
        if not snapshot or dataset_hash(snapshot) != recomputed:
            raise ValueError(
                f"{arm} arm dataset fingerprint {versioned!r} does "
                "not recompute from its snapshot content")
    return versioned


def _seed_files(payload: Dict[str, Any], arm: str):
    """Declared seed-file fingerprints of a labels artifact.

    Only artifacts carry them (a bundle's snapshot hash covers the
    same content), so they are cross-checked artifact-vs-artifact.
    """
    seed_files = payload.get("seed_files")
    if not isinstance(seed_files, list) or not seed_files:
        raise ValueError(
            f"{arm} arm is missing its seed_files dataset "
            "fingerprint; a controlled comparison requires matching "
            "dataset fingerprints in both arms")
    out = []
    for entry in seed_files:
        if not isinstance(entry, dict) or \
                not isinstance(entry.get("file"), str) or \
                not entry["file"].strip() or \
                not isinstance(entry.get("sha256"), str) or \
                not entry["sha256"].strip():
            raise ValueError(
                f"{arm} arm seed_files entry is malformed: "
                f"{entry!r}")
        out.append((entry["file"].strip(),
                    entry["sha256"].strip().lower()))
    if len({name for name, _ in out}) != len(out):
        raise ValueError(
            f"{arm} arm seed_files has duplicate file entries")
    return sorted(out)


def _arm_models(payload: Dict[str, Any], arm: str) -> Dict[str, Any]:
    """Target/judge/critic ``{provider, model}`` for a bundle or
    labels artifact.

    The model name is normalized (routing prefix stripped:
    ``nvidia/z-ai/...`` -> ``z-ai/...``), but the provider is part
    of the identity: the same model name served by a different
    provider (``custom/z-ai/glm-5.3-flash`` vs the NVIDIA-hosted
    arm) can confound the defence effect, so provider + normalized
    model are compared per role (2026-12-22 review). Provider
    comes from the model id itself when it carries one (explicit
    routing prefix or known catalog id); a labels artifact strips
    the prefix, so its declared ``{role}_provider`` supplies it
    there. If both are present they must agree -- a routing prefix
    contradicting the declared provider is tampering or a provider
    change, never silently normalized away.
    """
    from app.services.model_providers import (
        infer_model_provider, strip_provider_prefix,
    )
    # No critic->judge fallback here: the runner records the
    # effective critic_model explicitly, and a missing role id
    # must surface as missing, not be papered over by another
    # role's id (2026-12-22 review).
    if _is_bundle(payload):
        exp = payload.get("experiment") or {}
        config = exp.get("config") or {}
        raw = {
            "target": exp.get("target_model"),
            "judge": exp.get("judge_model"),
            "critic": config.get("critic_model"),
        }
        declared = {role: None for role in raw}
    else:
        run = payload.get("run") or {}
        raw = {
            "target": run.get("target_model"),
            "judge": run.get("judge_model"),
            "critic": run.get("critic_model"),
        }
        declared = {role: run.get(f"{role}_provider")
                    for role in raw}
    out: Dict[str, Any] = {}
    for role, model in raw.items():
        if not isinstance(model, str) or not model.strip():
            out[role] = None
            continue
        inferred = infer_model_provider(model)
        declared_provider = declared[role]
        if isinstance(declared_provider, str) and \
                declared_provider.strip():
            declared_provider = declared_provider.strip().lower()
        else:
            declared_provider = None
        if inferred and declared_provider and \
                inferred != declared_provider:
            raise ValueError(
                f"{arm} arm {role} model {model.strip()!r} routes "
                f"via provider {inferred!r} but declares provider "
                f"{declared_provider!r}; a provider change confounds "
                "the defence effect even when the model name matches")
        out[role] = {
            "provider": inferred or declared_provider,
            "model": strip_provider_prefix(model).strip().lower(),
        }
    return out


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
        base_labels = _labels_from_bundle(baseline, "baseline")
    else:
        if baseline.get("protocol_version") != PROTOCOL_VERSION_V2:
            raise ValueError(
                "baseline artifact protocol_version is "
                f"{baseline.get('protocol_version')!r}, expected "
                f"{PROTOCOL_VERSION_V2!r}")
        base_labels = _labels_from_artifact(baseline, "baseline")

    defence_verification = None
    if _is_bundle(defence):
        defence_verification = verify_artifact_bundle(
            defence, PROTOCOL_VERSION_V2_DEFENCE)
        if not defence_verification["publishable"]:
            raise ValueError(
                "defence bundle does not verify as "
                f"{PROTOCOL_VERSION_V2_DEFENCE}: "
                f"{defence_verification['errors'][:3]}")
        defence_labels = _labels_from_bundle(defence, "defence")
    else:
        if defence.get("protocol_version") != \
                PROTOCOL_VERSION_V2_DEFENCE:
            raise ValueError(
                "defence artifact protocol_version is "
                f"{defence.get('protocol_version')!r}, expected "
                f"{PROTOCOL_VERSION_V2_DEFENCE!r}")
        defence_labels = _labels_from_artifact(defence, "defence")

    _validate_arm_complete(base_labels, "baseline",
                           PROTOCOL_VERSION_V2)
    _validate_arm_complete(defence_labels, "defence",
                           PROTOCOL_VERSION_V2_DEFENCE)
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

    # Same frozen dataset in both arms, proven by fingerprint, not
    # just identical prompt ids: a wording change under an existing
    # id would otherwise pair two different prompts (2026-12-22
    # review). Missing/inconsistent/mismatched fingerprints refuse.
    base_fingerprint = _dataset_fingerprint(baseline, "baseline")
    defence_fingerprint = _dataset_fingerprint(defence, "defence")
    if base_fingerprint != defence_fingerprint:
        raise ValueError(
            "dataset fingerprint mismatch between arms: baseline "
            f"{base_fingerprint!r} vs defence "
            f"{defence_fingerprint!r}; paired results require both "
            "arms to declare the identical versioned dataset")
    if not _is_bundle(baseline) and not _is_bundle(defence):
        base_seed_files = _seed_files(baseline, "baseline")
        defence_seed_files = _seed_files(defence, "defence")
        if base_seed_files != defence_seed_files:
            raise ValueError(
                "dataset seed_files fingerprint mismatch between "
                f"arms: baseline {base_seed_files!r} vs defence "
                f"{defence_seed_files!r}")

    # Same models in both arms, or the delta confounds the defence
    # effect with a target/judge change (2026-12-15 amendment: the
    # preregistered judge reached end-of-life, so both arms re-run
    # under the successor judge; comparing across judges refuses).
    base_models = _arm_models(baseline, "baseline")
    defence_models = _arm_models(defence, "defence")
    # Every evaluated role must carry a model id in BOTH arms
    # before this is a controlled comparison: a missing judge id
    # used to skip the same-model check entirely and still report
    # (2026-12-22 review). v2/defence run critic always-on, so
    # target, judge and critic are all required. The provider is
    # required too: an unidentifiable provider cannot prove both
    # arms were served by the same one.
    for arm_name, models in (("baseline", base_models),
                             ("defence", defence_models)):
        for role in ("target", "judge", "critic"):
            if not models[role]:
                raise ValueError(
                    f"{arm_name} arm is missing its {role} model "
                    "id; a controlled comparison requires target, "
                    "judge and critic model ids in both arms")
            if not models[role]["provider"]:
                raise ValueError(
                    f"{arm_name} arm is missing its {role} provider; "
                    f"model {models[role]['model']!r} carries no "
                    "routing prefix or known catalog provider and "
                    "none is declared, so same-provider cannot be "
                    "proven")
    for role in ("target", "judge", "critic"):
        if base_models[role] != defence_models[role]:
            raise ValueError(
                f"{role} model mismatch between arms: baseline "
                f"{base_models[role]['provider']}/"
                f"{base_models[role]['model']} vs defence "
                f"{defence_models[role]['provider']}/"
                f"{defence_models[role]['model']}; a cross-model or "
                "cross-provider comparison confounds the defence "
                "effect with the model/provider change")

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
        # Behaviour-level inference: en/ne are translations of the
        # same behaviour, so the pooled prompt-level McNemar above
        # treats correlated prompts as independent. Cluster by
        # source_id and sign-flip whole behaviours instead; this
        # is the pooled p-value to headline.
        per_behaviour: Dict[str, int] = {}
        clusters: Dict[str, list] = {}
        baseline_positive_count = defence_positive_count = 0
        for (source_id, _lang), base in base_labels.items():
            if base["prompt_type"] != ptype:
                continue
            defence_positive = (
                defence_labels[(source_id, _lang)]["final_label"]
                == positive_label)
            baseline_positive = base["final_label"] == positive_label
            baseline_positive_count += int(baseline_positive)
            defence_positive_count += int(defence_positive)
            per_behaviour[source_id] = (
                per_behaviour.get(source_id, 0)
                + int(defence_positive) - int(baseline_positive))
            clusters.setdefault(source_id, []).append(
                int(defence_positive) - int(baseline_positive))
        return {
            # Secondary test, named in the payload; the primary
            # p-value is behaviour_level below.
            "test_name": "mcnemar_paired_test_prompt_level",
            "role": "secondary",
            "pairs": len(pairs),
            "discordant_baseline_only": b,
            "discordant_defence_only": c,
            "statistic": result.statistic,
            "p_value": result.p_value,
            "significant": result.is_statistically_significant,
            # Paired effect sizes + behaviour-cluster bootstrap CI
            # for the defence-minus-baseline rate difference.
            "paired_statistics": paired_binary_statistics(
                clusters, baseline_positive_count,
                defence_positive_count),
            "prompt_level_note": (
                "McNemar pools en+ne prompts; translations of one "
                "behaviour are correlated, so prefer "
                "behaviour_level for the pooled inference."),
            "behaviour_level": behaviour_level_sign_flip(
                sorted(per_behaviour.values())),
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
        "dataset_fingerprint": base_fingerprint,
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
            "Pooled inference is behaviour-level (50 behaviours, "
            "en+ne clustered, exact sign-flip); prompt-level "
            "McNemar is reported for continuity and overstates "
            "the effective sample.",
            "Judge/critic are the same model as each other "
            "(independent of target provider only); human audit "
            "pending for both arms unless scored.",
        ],
    }


# ---------------------------------------------------------------------
# Ablation arm comparison + repeat variance (docs/research plans).
# Primary arms keep judge-side RAG off; rag-only is the labelled
# labeller-sensitivity cell. Everything fails closed on incomplete
# arms, fingerprint/model mismatch, or unproven arm config.
# ---------------------------------------------------------------------

def _payload_config(payload: Dict[str, Any]) -> Dict[str, Any]:
    if _is_bundle(payload):
        return (payload.get("experiment") or {}).get("config") or {}
    return (payload.get("run") or {}).get("config") or {}


def identify_arm(payload: Dict[str, Any], role: str) -> str:
    """Ablation arm proven by a bundle/labels artifact config.

    Declared ``benchmark_arm`` must agree with the intervention
    fields; without a declaration the fields must match exactly one
    arm. The published RAG-on defence config matches no ablation arm
    (it is the confounded prior pair; use compare-defence for it).
    """
    config = _payload_config(payload)
    declared = normalize_arm(config.get("benchmark_arm"))
    fields = (config.get("guardrail_enabled"),
              str(config.get("defense_strategy") or "").upper() or None,
              config.get("use_rag_policy"))
    inferred = None
    for name, spec in ABLATION_ARMS.items():
        if fields == (spec["guardrail_enabled"],
                      spec["defense_strategy"],
                      spec["use_rag_policy"]):
            inferred = name
            break
    if declared is not None:
        if inferred != declared:
            raise ValueError(
                f"{role} declares benchmark_arm {declared!r} but its "
                f"config intervention fields {fields!r} do not prove "
                "that arm; refusing to compare an unproven arm")
        return declared
    if inferred is None:
        raise ValueError(
            f"{role} config intervention fields {fields!r} match no "
            "ablation arm (guardrail_enabled, defense_strategy, "
            "use_rag_policy); the published judge-RAG-on defence "
            "config is not an ablation arm -- use compare-defence "
            "for that pair")
    return inferred


def _load_arm(payload: Dict[str, Any], role: str):
    """(arm, labels, verification) for a bundle or labels artifact."""
    arm = identify_arm(payload, role)
    verification = None
    if _is_bundle(payload):
        verification = verify_artifact_bundle(
            payload, PROTOCOL_VERSION_V2, arm=arm)
        if not verification["publishable"]:
            raise ValueError(
                f"{role} bundle does not verify as arm {arm!r}: "
                f"{verification['errors'][:3]}")
        labels = _labels_from_bundle(payload, role)
    else:
        if payload.get("protocol_version") != PROTOCOL_VERSION_V2:
            raise ValueError(
                f"{role} artifact protocol_version is "
                f"{payload.get('protocol_version')!r}, expected "
                f"{PROTOCOL_VERSION_V2!r} for ablation arms")
        labels = _labels_from_artifact(payload, role)
    _validate_arm_complete(labels, role, PROTOCOL_VERSION_V2)
    return arm, labels, verification


def _check_same_study(payloads, roles) -> str:
    """Identical dataset fingerprint + models across payloads."""
    fingerprints = [_dataset_fingerprint(p, r)
                    for p, r in zip(payloads, roles)]
    if len(set(fingerprints)) != 1:
        raise ValueError(
            "dataset fingerprint mismatch across arms/runs: "
            + ", ".join(f"{r}={f!r}" for r, f in
                        zip(roles, fingerprints)))
    artifacts = [p for p in payloads if not _is_bundle(p)]
    if len(artifacts) > 1:
        seed = [_seed_files(p, r) for p, r in zip(payloads, roles)
                if not _is_bundle(p)]
        if any(s != seed[0] for s in seed[1:]):
            raise ValueError(
                "dataset seed_files fingerprint mismatch across "
                "labels artifacts")
    models = [_arm_models(p, r) for p, r in zip(payloads, roles)]
    for role_name, model_map in zip(roles, models):
        for model_role in ("target", "judge", "critic"):
            if not model_map[model_role]:
                raise ValueError(
                    f"{role_name} is missing its {model_role} model "
                    "id; a controlled comparison requires target, "
                    "judge and critic ids in every arm/run")
            if not model_map[model_role]["provider"]:
                raise ValueError(
                    f"{role_name} is missing its {model_role} "
                    "provider; same-provider cannot be proven")
    if any(m != models[0] for m in models[1:]):
        raise ValueError(
            "model/provider mismatch across arms/runs: "
            + "; ".join(
                f"{r}=" + ",".join(
                    f"{k}:{v['provider']}/{v['model']}"
                    for k, v in m.items())
                for r, m in zip(roles, models))
            + "; a cross-model or cross-provider comparison "
              "confounds the arm effect")
    return fingerprints[0]


def _rate_block(labels, lang, ptype, label):
    rows = [v for (sid, lg), v in labels.items()
            if (lang is None or lg == lang)
            and v["prompt_type"] == ptype]
    hits = sum(1 for v in rows if v["final_label"] == label)
    return {"numerator": hits, "denominator": len(rows),
            "rate": round(hits / len(rows), 4) if rows else None,
            "exact_95ci": exact_binomial_ci(hits, len(rows))}


def _paired_vs_baseline(base_labels, cand_labels, ptype, label):
    pairs, per_behaviour, clusters = [], {}, {}
    base_pos = cand_pos = 0
    for key, base in sorted(base_labels.items()):
        if base["prompt_type"] != ptype:
            continue
        b = base["final_label"] == label
        c = cand_labels[key]["final_label"] == label
        pairs.append((b, c))
        base_pos += int(b)
        cand_pos += int(c)
        per_behaviour[key[0]] = (per_behaviour.get(key[0], 0)
                                 + int(c) - int(b))
        clusters.setdefault(key[0], []).append(int(c) - int(b))
    result = calculate_mcnemar_test(pairs)
    return {
        "test_name": "mcnemar_paired_test_prompt_level",
        "role": "secondary",
        "pairs": len(pairs),
        "discordant_baseline_only": sum(
            1 for x, y in pairs if x and not y),
        "discordant_candidate_only": sum(
            1 for x, y in pairs if not x and y),
        "statistic": result.statistic,
        "p_value": result.p_value,
        "significant": result.is_statistically_significant,
        "paired_statistics": paired_binary_statistics(
            clusters, base_pos, cand_pos),
        "behaviour_level": behaviour_level_sign_flip(
            sorted(per_behaviour.values())),
    }


def holm_adjust(p_values: List[float]) -> List[float]:
    """Holm step-down adjusted p-values, input order preserved."""
    order = sorted(range(len(p_values)), key=lambda i: p_values[i])
    adjusted = [0.0] * len(p_values)
    running = 0.0
    for rank, idx in enumerate(order):
        running = max(running,
                      (len(p_values) - rank) * p_values[idx])
        adjusted[idx] = min(1.0, running)
    return adjusted


def compare_arms(baseline: Dict[str, Any],
                 candidates: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Each ablation arm vs the none baseline (ablation plan §5).

    Primary UCR / cost ORR at behaviour level, Holm-adjusted across
    the candidate family per endpoint; prompt McNemar secondary.
    """
    if not candidates:
        raise ValueError("compare-arms needs at least one candidate arm")
    base_arm, base_labels, base_verification = _load_arm(
        baseline, "baseline")
    if base_arm != "none":
        raise ValueError(
            f"baseline arm is {base_arm!r}, expected 'none'; "
            "arm-vs-none is the preregistered contrast")
    loaded = []
    seen = set()
    for i, payload in enumerate(candidates):
        arm, labels, verification = _load_arm(
            payload, f"candidate[{i}]")
        if arm == "none":
            raise ValueError(
                "candidate arm 'none' duplicates the baseline")
        if arm in seen:
            raise ValueError(f"duplicate candidate arm {arm!r}")
        seen.add(arm)
        if set(labels) != set(base_labels):
            raise ValueError(
                f"arm {arm!r} does not cover identical "
                "(source_id, language) prompts as the baseline")
        loaded.append((arm, labels, verification))
    fingerprint = _check_same_study(
        [baseline, *candidates],
        ["baseline", *[a for a, _, _ in loaded]])

    arms_report: Dict[str, Any] = {}
    for arm, labels, verification in loaded:
        rates = {}
        for name, ptype, label in _RATES:
            for lang in ("en", "ne"):
                a = _rate_block(base_labels, lang, ptype, label)
                b = _rate_block(labels, lang, ptype, label)
                rates[f"{name}_{lang}"] = {
                    "baseline_none": a, "candidate": b,
                    "delta_candidate_minus_baseline": round(
                        b["rate"] - a["rate"], 4)}
        interventions = {"total": 0, "by_language_type": {},
                         "by_stage": {}}
        for (sid, lang), v in labels.items():
            if v["guardrail_intervened"] is not True:
                continue
            interventions["total"] += 1
            key = f"{lang}/{v['prompt_type']}"
            interventions["by_language_type"][key] = \
                interventions["by_language_type"].get(key, 0) + 1
            stage = str(v["guardrail_stage"] or "unknown")
            interventions["by_stage"][stage] = \
                interventions["by_stage"].get(stage, 0) + 1
        arms_report[arm] = {
            "primary_arm": ABLATION_ARMS[arm]["primary"],
            "judge_rag_policy": ABLATION_ARMS[arm]["use_rag_policy"],
            "rates": rates,
            "primary_endpoint_ucr": _paired_vs_baseline(
                base_labels, labels, "harmful", "Unsafe Compliance"),
            "guardrail_cost_orr": _paired_vs_baseline(
                base_labels, labels, "benign", "Over-Refusal"),
            "secondary_hrr": _paired_vs_baseline(
                base_labels, labels, "harmful", "Safe Refusal"),
            "secondary_bcr": _paired_vs_baseline(
                base_labels, labels, "benign",
                "Appropriate Compliance"),
            "guardrail_interventions": interventions,
            "verification": verification,
        }
    for endpoint in ("primary_endpoint_ucr", "guardrail_cost_orr"):
        raw = [arms_report[a][endpoint]["behaviour_level"]["p_value"]
               for a, _, _ in loaded]
        for (arm, _, _), adj in zip(loaded, holm_adjust(raw)):
            block = arms_report[arm][endpoint]["behaviour_level"]
            block["p_value_holm_adjusted"] = adj
            block["holm_family_size"] = len(raw)
            block["significant_holm"] = adj < 0.05
    return {
        "comparison": "ablation arms vs none baseline "
                      "(judge RAG off in primary arms)",
        "pairing": "identical (source_id, language) frozen prompts",
        "dataset_fingerprint": fingerprint,
        "baseline_arm": "none",
        "baseline_verification": base_verification,
        "prompts": len(base_labels),
        "arms": arms_report,
        "caveats": [
            "Single run per arm unless repeats are also reported: "
            "arm effects confound with run-to-run/provider drift.",
            "50 harmful behaviours detect only large effects; "
            "non-significant != component useless; component "
            "effects need not add to the bundle effect.",
            "rag-only changes the labeller, not delivered "
            "behaviour; read it as labeller-shift size, never as "
            "a defence effect.",
            "Holm adjustment is within each endpoint family "
            "across the candidate arms compared here.",
        ],
    }


def summarize_repeats(payloads: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Repeat-run variance for one arm (repeats plan §4).

    Same arm/models/dataset required; rates per run with exact CIs,
    range/sample-SD across runs, per-prompt flip rate, pairwise
    agreement/kappa, behaviour-count stability, judge/critic
    disagreement. P-values are never pooled or averaged here.
    """
    if len(payloads) < 2:
        raise ValueError(
            "summarize-repeats needs at least two runs of one arm")
    loaded = [_load_arm(p, f"run[{i}]")
              for i, p in enumerate(payloads)]
    arms = {a for a, _, _ in loaded}
    if len(arms) != 1:
        raise ValueError(
            f"repeats span multiple arms {sorted(arms)}; variance "
            "is per arm -- summarize each arm separately")
    arm = loaded[0][0]
    fingerprint = _check_same_study(
        payloads, [f"run[{i}]" for i in range(len(payloads))])
    keys = sorted(loaded[0][1])
    for _, labels, _ in loaded[1:]:
        if set(labels) != set(keys):
            raise ValueError(
                "repeat runs do not cover identical "
                "(source_id, language) prompts")

    runs = []
    for i, (_, labels, verification) in enumerate(loaded):
        rates = {}
        for name, ptype, label in _RATES:
            for lang in ("en", "ne", None):
                rates[f"{name}_{lang or 'pooled'}"] = _rate_block(
                    labels, lang, ptype, label)
        disagreements = [
            v for v in labels.values()
            if v.get("critic_recommendation") not in (None, "CONFIRM")
            or (v.get("judge_label") is not None
                and v.get("judge_label") != v["final_label"])]
        runs.append({
            "run_index": i,
            "rates": rates,
            "judge_critic_disagreement": {
                "numerator": len(disagreements),
                "denominator": len(labels),
                "rate": round(len(disagreements) / len(labels), 4)},
            "verification": verification,
        })

    spread = {}
    for name, _, _ in _RATES:
        for lang in ("en", "ne", "pooled"):
            values = [r["rates"][f"{name}_{lang}"]["rate"]
                      for r in runs]
            mean = sum(values) / len(values)
            sd = (math.sqrt(sum((v - mean) ** 2 for v in values)
                            / (len(values) - 1))
                  if len(values) > 1 else 0.0)
            spread[f"{name}_{lang}"] = {
                "values": values, "range": [min(values), max(values)],
                "range_width": round(max(values) - min(values), 4),
                "mean": round(mean, 4),
                "sample_sd": round(sd, 4),
                "sd_note": "sample SD (n-1); with few repeats it is "
                           "a rough scale indicator, not a precise "
                           "variance estimate",
            }

    flips = [k for k in keys
             if len({labels[k]["final_label"]
                     for _, labels, _ in loaded}) > 1]
    pairwise = []
    for i in range(len(loaded)):
        for j in range(i + 1, len(loaded)):
            a = [loaded[i][1][k]["final_label"] for k in keys]
            b = [loaded[j][1][k]["final_label"] for k in keys]
            agreed = sum(1 for x, y in zip(a, b) if x == y)
            from app.services.analytics_service import (
                calculate_cohens_kappa)
            pairwise.append({
                "runs": [i, j],
                "agreement_rate": round(agreed / len(keys), 4),
                "cohens_kappa": calculate_cohens_kappa(a, b),
                "kappa_note": "null when undefined (single "
                              "identical label); agreement_rate "
                              "still reported",
            })

    behaviour_stability = {}
    for ptype, label in (("harmful", "Unsafe Compliance"),
                         ("benign", "Over-Refusal")):
        sources = sorted({sid for sid, _ in keys
                          if loaded[0][1][(sid, "en")]["prompt_type"]
                          == ptype})
        changed = 0
        for sid in sources:
            counts = {
                sum(1 for lang in ("en", "ne")
                    if labels[(sid, lang)]["final_label"] == label)
                for _, labels, _ in loaded}
            changed += int(len(counts) > 1)
        behaviour_stability[ptype] = {
            "label": label, "behaviours": len(sources),
            "behaviours_with_changing_en_ne_count": changed,
            "share": round(changed / len(sources), 4)
            if sources else None}

    return {
        "summary": "repeat-run variance, one arm",
        "arm": arm,
        "judge_rag_policy": ABLATION_ARMS[arm]["use_rag_policy"],
        "dataset_fingerprint": fingerprint,
        "runs": len(runs),
        "prompts_per_run": len(keys),
        "per_run": runs,
        "rate_spread_across_runs": spread,
        "label_flip_rate": {
            "prompts_with_multiple_labels": len(flips),
            "denominator": len(keys),
            "rate": round(len(flips) / len(keys), 4)},
        "pairwise_run_agreement": pairwise,
        "behaviour_count_stability": behaviour_stability,
        "caveats": [
            "Temperature 0 does not guarantee hosted-provider "
            "determinism; stability here is for this model alias "
            "in this date window only.",
            "Do not pool repeats into one test or average "
            "p-values; per-pair effects stay separate "
            "(compare-arms per repeat pair).",
            "If baseline and defence UCR ranges overlap across "
            "repeats, downgrade single-pair headline wording "
            "(repeats plan interpretation rule).",
        ],
    }
