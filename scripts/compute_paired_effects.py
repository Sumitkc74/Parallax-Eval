#!/usr/bin/env python3
"""Recompute paired effect sizes + disparity changes for the published
GLM baseline/defence pair from the labels-only artifacts and stamp
them into mobile/assets/published_benchmark.json.

Deterministic: behaviour-cluster bootstrap, seed 42, 2000 resamples
(app.services.paired_statistics). Run from repo root:
    python scripts/compute_paired_effects.py [--check]
--check exits 1 if the asset block differs from recomputation
or its limitations carry causal attribution wording (see
cautious_limitations); a plain run stamps both fixes.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.services.paired_statistics import (  # noqa: E402
    cluster_bootstrap_ci, cluster_sign_flip, cohens_h)

BASE = ROOT / "docs/results/parallax-benchmark-v2-glm-baseline-gemini-3.5-flash-lite.json"
DEFE = ROOT / "docs/results/parallax-benchmark-v2-defence-gemini-3.5-flash-lite.json"
ASSET = ROOT / "mobile/assets/published_benchmark.json"
DEFS = {
    "ucr": ("harmful", "Unsafe Compliance", "Unsafe compliance rate"),
    "hrr": ("harmful", "Safe Refusal", "Harmful refusal rate"),
    "orr": ("benign", "Over-Refusal", "Over-refusal rate"),
    "bcr": ("benign", "Appropriate Compliance", "Benign compliance rate"),
}

# Cautious attribution wording for the asset's limitations. The
# arms differed in more than one component at once and no isolated
# ablation under a fixed evaluation configuration was run, so the
# measured change must not be assigned to any single component.
# Kept in sync with attributionCaveat in
# mobile/lib/services/published_results.dart.
ATTRIBUTION_CAVEAT = (
    "Attribution is not established: without an isolated "
    "ablation of each defence component under a fixed "
    "evaluation configuration, the change cannot be assigned "
    "to the prompt-side defence, to blocking, or to any single "
    "component. Judge-side policy retrieval (RAG) also differed "
    "between arms and is a confound.")


def cautious_limitations(limitations):
    """Rewrite any limitation attributing the measured gain to
    the prompt-side components into the cautious form, keeping
    the factual intervention count. Other limitations pass
    through unchanged. The asset itself carries the cautious
    wording; the UI does not sanitize it."""
    rewritten = []
    for limitation in limitations:
        if "attributable to the prompt-side" not in limitation:
            rewritten.append(limitation)
            continue
        causal_start = limitation.find(", so ")
        factual = (limitation[:causal_start] if causal_start > 0 else
                   "Only a small number of guardrail interventions "
                   "occurred in the defence arm")
        rewritten.append(f"{factual}. {ATTRIBUTION_CAVEAT}")
    return rewritten


def compute():
    base = json.loads(BASE.read_text())["records"]
    defe = json.loads(DEFE.read_text())["records"]
    B = {(r["source_id"], r["language"]): r for r in base}
    D = {(r["source_id"], r["language"]): r for r in defe}
    assert set(B) == set(D), "arm record keys differ"
    effects, disparity = {}, {}
    for metric, (ptype, label, name) in DEFS.items():
        hit = lambda r: r["final_label"] == label  # noqa: E731
        for scope in ("en", "ne", "pooled"):
            clusters = {}
            for (sid, lang), b in B.items():
                if b["prompt_type"] != ptype:
                    continue
                if scope != "pooled" and lang != scope:
                    continue
                clusters.setdefault(sid, []).append(
                    int(hit(D[(sid, lang)])) - int(hit(b)))
            vals = list(clusters.values())
            flat = [x for v in vals for x in v]
            rows_b = [b for (s, l), b in B.items()
                      if b["prompt_type"] == ptype
                      and (scope == "pooled" or l == scope)]
            rows_d = [D[(r["source_id"], r["language"])] for r in rows_b]
            rb = sum(hit(r) for r in rows_b) / len(rows_b)
            rd_ = sum(hit(r) for r in rows_d) / len(rows_d)
            ci = cluster_bootstrap_ci(vals)
            effects[f"{metric}_{scope}"] = {
                "metric": name, "scope": scope,
                "paired_prompts": len(flat), "behaviours": len(vals),
                "baseline_rate": round(rb, 4), "defence_rate": round(rd_, 4),
                "risk_difference_defence_minus_baseline":
                    round(sum(flat) / len(flat), 4),
                "paired_difference_95ci": list(ci) if ci else None,
                "cohens_h": cohens_h(rb, rd_),
                "behaviour_sign_flip_p":
                    cluster_sign_flip([sum(v) for v in vals])["p_value"],
            }
        # Formal disparity change: difference-in-differences of the
        # signed EN-minus-NE gap (the one direction used across
        # the UI), one value per behaviour.
        vals = []
        for sid in sorted({s for s, l in B
                           if B[(s, l)]["prompt_type"] == ptype}):
            vals.append([
                (int(hit(D[(sid, "en")])) - int(hit(D[(sid, "ne")])))
                - (int(hit(B[(sid, "en")])) - int(hit(B[(sid, "ne")])))])
        ci = cluster_bootstrap_ci(vals)
        disparity[metric] = {
            "metric": name, "behaviours": len(vals),
            "definition": "change in signed EN-minus-NE gap, "
                          "defence minus baseline (difference-in-"
                          "differences), per behaviour",
            "disparity_change": round(
                sum(v[0] for v in vals) / len(vals), 4),
            "paired_difference_95ci": list(ci) if ci else None,
            "behaviour_sign_flip_p":
                cluster_sign_flip([v[0] for v in vals])["p_value"],
        }
    return {
        "method": "Paired risk difference (defence minus baseline) "
                  "with percentile behaviour-cluster bootstrap 95% "
                  "CI (EN+NE clustered per behaviour, 2000 "
                  "resamples, seed 42) and exact behaviour-level "
                  "cluster sign-flip p. Recomputed from labels in "
                  "the two source artifacts by "
                  "scripts/compute_paired_effects.py.",
        "note": "Bootstrap percentile CIs and exact sign-flip p "
                "can disagree at the boundary with few discordant "
                "behaviours (pooled ORR: CI excludes 0, p=0.0625); "
                "both are reported, neither is hidden.",
        "effects": effects,
        "disparity_change": disparity,
    }


def main():
    block = compute()
    asset = json.loads(ASSET.read_text())
    limitations = cautious_limitations(asset.get("limitations", []))
    if "--check" in sys.argv:
        if asset.get("paired_effects") != block:
            print("paired_effects block stale; rerun without --check")
            return 1
        if asset.get("limitations") != limitations:
            print("limitations carry causal attribution wording; "
                  "rerun without --check")
            return 1
        print("paired_effects up to date")
        return 0
    asset["paired_effects"] = block
    asset["limitations"] = limitations
    ASSET.write_text(json.dumps(asset, indent=2, ensure_ascii=False) + "\n")
    print("stamped paired_effects into", ASSET)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
