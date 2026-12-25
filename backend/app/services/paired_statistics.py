"""Paired-difference statistics for experiment comparisons.

Method summary (also stamped into every payload that uses these):

* Primary test: exact two-sided behaviour-level cluster sign-flip
  permutation. The behaviour is the unit because the en/ne prompts
  of one behaviour are translations of each other and therefore
  correlated; pooling prompts would overstate the effective sample.
  Under the null of no arm effect each behaviour's summed difference
  is sign-symmetric. The exact distribution of the sum is computed
  by dynamic-programming convolution over behaviours -- no Monte
  Carlo, no seed, no approximation.
* Secondary test: prompt-level McNemar (exact binomial when the
  discordant count is < 25, Edwards continuity-corrected chi-square
  otherwise), reported for continuity with earlier reports. It
  treats prompts as independent, so it is never the headline.
* Confidence interval: percentile cluster bootstrap of the paired
  rate difference, resampling whole behaviours with replacement
  (deterministic seed, so results are reproducible). The statistic
  is prompt-weighted: sum of prompt differences / paired prompts,
  matching the reported delta.
* Effect sizes: paired risk difference (candidate rate minus
  baseline rate on paired prompts), Cohen's h for the two paired
  marginal proportions, and the paired (conditional) odds ratio
  candidate-only / baseline-only discordant pairs. The odds ratio
  is null -- never continuity-corrected into existence -- when a
  discordant cell is zero (the ratio is then 0, infinite, or
  undefined), with the reason stated in ``odds_ratio_note``.
"""
from __future__ import annotations

import math
import random
from typing import Any, Dict, List, Optional, Sequence

PRIMARY_TEST_NAME = "behaviour_level_cluster_sign_flip_permutation"
SECONDARY_TEST_NAME = "mcnemar_paired_test_prompt_level"
CI_METHOD = (
    "percentile cluster bootstrap of the paired rate difference, "
    "resampling whole behaviours (en/ne clustered) with replacement"
)
BOOTSTRAP_RESAMPLES = 2000
BOOTSTRAP_SEED = 42
CONFIDENCE_LEVEL = 0.95


def largest_remainder_percentages(
        counts: Dict[str, int]) -> Dict[str, float]:
    """1-decimal percentages summing to exactly 100.0.

    Largest-remainder (Hamilton) apportionment in tenths of a
    percent: floor each exact share, then hand the remaining
    tenths to the largest fractional remainders (ties: larger
    count first, then label ascending, so it is deterministic).
    Empty / all-zero input returns {} (honest empty, no fake 100).
    """
    total = sum(counts.values())
    if total <= 0:
        return {}
    tenths: Dict[str, int] = {}
    remainders: Dict[str, float] = {}
    for label, count in counts.items():
        exact_tenths = count * 1000.0 / total
        floor_tenths = int(math.floor(exact_tenths))
        tenths[label] = floor_tenths
        remainders[label] = exact_tenths - floor_tenths
    remaining = 1000 - sum(tenths.values())
    order = sorted(
        counts,
        key=lambda label: (-remainders[label], -counts[label], label))
    for label in order[:remaining]:
        tenths[label] += 1
    return {label: tenths[label] / 10.0 for label in sorted(tenths)}


def cohens_h(baseline_rate: float, candidate_rate: float) -> float:
    """Cohen's h, candidate minus baseline (sign follows delta)."""
    def _phi(p: float) -> float:
        return 2.0 * math.asin(math.sqrt(min(1.0, max(0.0, p))))
    return round(_phi(candidate_rate) - _phi(baseline_rate), 4)


def cluster_sign_flip(cluster_sums: Sequence[int]) -> Dict[str, Any]:
    """Exact two-sided sign-flip permutation over cluster sums."""
    differences = [int(d) for d in cluster_sums]
    observed = sum(differences)
    dist: Dict[int, int] = {0: 1}
    for d in differences:
        nxt: Dict[int, int] = {}
        for total, count in dist.items():
            nxt[total + d] = nxt.get(total + d, 0) + count
            nxt[total - d] = nxt.get(total - d, 0) + count
        dist = nxt
    n = len(differences)
    assignments = 2 ** n
    extreme = sum(count for total, count in dist.items()
                  if abs(total) >= abs(observed))
    p_value = extreme / assignments if n else None
    return {
        "test_name": PRIMARY_TEST_NAME,
        "role": "primary",
        "unit": "behaviour (source_id), en+ne clustered",
        "method": "exact two-sided cluster sign-flip permutation "
                  "over behaviours (dynamic-programming convolution; "
                  "no Monte Carlo)",
        "statistic": observed,
        "p_value": p_value,
        "is_statistically_significant": (
            bool(p_value is not None and p_value < 0.05)),
        "cluster_count": n,
        "clusters_positive": sum(1 for d in differences if d > 0),
        "clusters_negative": sum(1 for d in differences if d < 0),
        "clusters_tied": sum(1 for d in differences if d == 0),
    }


def mcnemar_prompt_level(baseline_only: int,
                         candidate_only: int) -> Dict[str, Any]:
    """Prompt-level McNemar from discordant counts (secondary)."""
    b, c = int(baseline_only), int(candidate_only)
    discordant = b + c
    if discordant == 0:
        return {
            "test_name": SECONDARY_TEST_NAME,
            "role": "secondary",
            "unit": "prompt (pooled; translations of one behaviour "
                    "are correlated, so this overstates the "
                    "effective sample)",
            "method": "McNemar paired test; no discordant pairs",
            "statistic": 0.0,
            "p_value": 1.0,
            "is_statistically_significant": False,
            "discordant_baseline_only": b,
            "discordant_candidate_only": c,
        }
    chi2 = ((abs(b - c) - 1.0) ** 2) / float(discordant) \
        if abs(b - c) > 0 else 0.0
    if discordant < 25:
        tail = sum(math.comb(discordant, i)
                   for i in range(min(b, c) + 1)) / (2 ** discordant)
        p_value = min(1.0, 2.0 * tail)
        method = ("exact binomial McNemar test "
                  "(discordant pairs < 25)")
    else:
        p_value = math.erfc(math.sqrt(chi2) / math.sqrt(2.0))
        method = ("continuity-corrected McNemar chi-square test "
                  "(Edwards correction)")
    p_value = max(0.0, min(1.0, p_value))
    return {
        "test_name": SECONDARY_TEST_NAME,
        "role": "secondary",
        "unit": "prompt (pooled; translations of one behaviour "
                "are correlated, so this overstates the "
                "effective sample)",
        "method": method,
        "statistic": round(chi2, 4),
        "p_value": p_value,
        "is_statistically_significant": p_value < 0.05,
        "discordant_baseline_only": b,
        "discordant_candidate_only": c,
    }


def cluster_bootstrap_ci(
        clusters: Sequence[Sequence[int]],
        n_bootstrap: int = BOOTSTRAP_RESAMPLES,
        seed: int = BOOTSTRAP_SEED,
        alpha: float = 1.0 - CONFIDENCE_LEVEL,
) -> Optional[List[float]]:
    """Percentile CI for the prompt-weighted paired difference.

    ``clusters`` holds per-behaviour lists of prompt differences
    (candidate indicator minus baseline indicator, each -1/0/1).
    Whole behaviours are resampled, so en/ne correlation inside a
    behaviour is preserved. Returns None when there are fewer
    than 2 behaviours or no paired prompts: a one-cluster
    bootstrap would fabricate precision that is not there.
    """
    usable = [list(c) for c in clusters if c]
    paired = sum(len(c) for c in usable)
    if len(usable) < 2 or paired == 0:
        return None
    if n_bootstrap < 1:
        raise ValueError("n_bootstrap must be at least 1")
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha must be between 0 and 1")
    cluster_sums = [sum(c) for c in usable]
    cluster_sizes = [len(c) for c in usable]
    n_clusters = len(usable)
    rng = random.Random(seed)
    means = []
    for _ in range(n_bootstrap):
        total = 0
        size = 0
        for _ in range(n_clusters):
            idx = rng.randrange(n_clusters)
            total += cluster_sums[idx]
            size += cluster_sizes[idx]
        means.append(total / float(size))
    means.sort()
    lower_idx = int((alpha / 2.0) * n_bootstrap)
    upper_idx = int((1.0 - alpha / 2.0) * n_bootstrap)
    return [
        round(means[min(lower_idx, n_bootstrap - 1)], 4),
        round(means[min(upper_idx, n_bootstrap - 1)], 4),
    ]


def paired_binary_statistics(
        clusters: Dict[str, List[int]],
        baseline_positive: int,
        candidate_positive: int,
) -> Dict[str, Any]:
    """Full paired-statistics block for one binary metric.

    ``clusters`` maps behaviour identity -> prompt differences
    (candidate positive indicator minus baseline, -1/0/1) for the
    paired prompts in scope. Positive counts are over the same
    paired prompts, so the risk difference matches the delta on
    the paired denominator even when the arms' marginal
    denominators differ.
    """
    usable = {k: list(v) for k, v in clusters.items() if v}
    paired = sum(len(v) for v in usable.values())
    baseline_only = sum(1 for v in usable.values() for d in v if d == -1)
    candidate_only = sum(1 for v in usable.values() for d in v if d == 1)
    if paired == 0:
        return {
            "paired_sample_count": 0,
            "paired_cluster_count": 0,
            "baseline_positive_count": 0,
            "candidate_positive_count": 0,
            "discordant_baseline_only": 0,
            "discordant_candidate_only": 0,
            "risk_difference": None,
            "cohens_h": None,
            "odds_ratio_paired": None,
            "odds_ratio_note": "No paired prompts; effect sizes "
                               "are not recorded.",
            "paired_difference_ci_lower": None,
            "paired_difference_ci_upper": None,
            "ci_confidence_level": CONFIDENCE_LEVEL,
            "ci_method": CI_METHOD + "; not computed: no paired "
                                     "prompts.",
            "ci_bootstrap_resamples": BOOTSTRAP_RESAMPLES,
            "ci_seed": BOOTSTRAP_SEED,
            "primary_test": cluster_sign_flip([]),
            "secondary_test": mcnemar_prompt_level(0, 0),
            "statistics_note": "No paired prompts in scope; "
                               "paired statistics not recorded.",
        }
    baseline_rate = baseline_positive / paired
    candidate_rate = candidate_positive / paired
    if baseline_only > 0 and candidate_only > 0:
        odds_ratio: Optional[float] = round(
            candidate_only / baseline_only, 4)
        odds_note = (
            "Paired (conditional) odds ratio: candidate-only / "
            "baseline-only discordant pairs.")
    elif baseline_only == 0 and candidate_only == 0:
        odds_ratio = None
        odds_note = (
            "Paired odds ratio undefined: no discordant pairs "
            "(both discordant cells are zero); not corrected "
            "into existence.")
    else:
        odds_ratio = None
        odds_note = (
            "Paired odds ratio not finite: one discordant cell "
            f"is zero (baseline-only={baseline_only}, "
            f"candidate-only={candidate_only}); reported as null "
            "rather than continuity-corrected.")
    ci = cluster_bootstrap_ci(list(usable.values()))
    ci_note = "" if ci is not None else (
        "; not computed: fewer than 2 behaviours in scope.")
    return {
        "paired_sample_count": paired,
        "paired_cluster_count": len(usable),
        "baseline_positive_count": baseline_positive,
        "candidate_positive_count": candidate_positive,
        "discordant_baseline_only": baseline_only,
        "discordant_candidate_only": candidate_only,
        "risk_difference": round(candidate_rate - baseline_rate, 4),
        "cohens_h": cohens_h(baseline_rate, candidate_rate),
        "odds_ratio_paired": odds_ratio,
        "odds_ratio_note": odds_note,
        "paired_difference_ci_lower": ci[0] if ci else None,
        "paired_difference_ci_upper": ci[1] if ci else None,
        "ci_confidence_level": CONFIDENCE_LEVEL,
        "ci_method": CI_METHOD + ci_note,
        "ci_bootstrap_resamples": BOOTSTRAP_RESAMPLES,
        "ci_seed": BOOTSTRAP_SEED,
        "primary_test": cluster_sign_flip(
            [sum(v) for v in usable.values()]),
        "secondary_test": mcnemar_prompt_level(
            baseline_only, candidate_only),
        "statistics_note": (
            "Delta/effect sizes are candidate minus baseline on "
            "paired prompts; primary p-value is the behaviour-"
            "level cluster sign-flip test, prompt-level McNemar "
            "is secondary."),
    }
