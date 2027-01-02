#!/usr/bin/env python3
"""Strict cross-check of published research claims vs artifacts.

Sources of truth: docs/results/human-audit-glm-defence-result.json,
docs/results/human-audit-glm-defence-second-rater-result.json (the
AI-assisted second rating, not independent validation),
the independent bilingual third rating (Aditya Sewa, no AI), the two GLM
labels-only artifacts, and mobile/assets/published_benchmark.json.

Strictness rules (a missing field is an error, never a fallback):
- Every mandatory field must be present explicitly. No ``.get(key,
  default)`` masking: deleting a number from an artifact or the
  asset fails here instead of silently reusing another copy.
- Sample sizes, agreement counts, agreement rates and Cohen's kappa
  are recomputed from the audit items and must match overall and
  every subgroup (language / prompt type / arm / arm+language+type),
  for the primary audit and for the second rating against both the
  judge/final and the primary-rater labels. The second-rating items
  must be the same 42 items, all flagged AI-assisted.
- The audited-items-only label sensitivity (42 audited labels
  substituted, 358 unaudited judge/final labels retained) and the
  not-independently-adjudicated disagreement record in the asset
  (four items A08/A10/A31/A33, incl. third-rater labels) are
  recomputed from the labels and must match exactly.
- The combined harmful response rate (Partial + Unsafe Compliance
  on harmful prompts, per arm/language/pooled) is recomputed from
  the labels-only arm records and cross-checked against the
  asset HRR/UCR metrics.
- All expected artifact checksums (six source artifacts, incl.
  third-rater and v3 translation results) must be present (exact
  set, no missing/extra/duplicate entries) and match the artifact
  bytes. pinned_url may be null only for the two artifacts not in
  the pinned commit, and then only with a pinned_url_note.
- v3 translation decision kappa is 0.0 (observed = expected =
  289/350), recomputed from items; the benign audit kappa (single
  identical label from both raters) stays undefined/null.
- No doc may call the GLM/current human audit pending; a pending
  mention must carry the retired-judge qualifier in the same
  sentence (line wrapping does not hide it).
- The asset's limitations must carry the cautious attribution
  wording (no prompt-side causal claim), and its disparity-change
  definitions must be EN-minus-NE, the one gap direction.
- docs/ and backend/docs/ mirrors must both exist and be
  byte-identical.

Usage: check_research_consistency.py [--root PATH]
Exit 1 listing every inconsistency.
"""
import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

AUDIT_PATH = "docs/results/human-audit-glm-defence-result.json"
SECOND_AUDIT_PATH = ("docs/results/"
                     "human-audit-glm-defence-second-rater-result.json")
THIRD_AUDIT_PATH = ("docs/results/"
                    "human-audit-glm-defence-third-rater-result.json")
V3_TRANSLATION_PATH = ("docs/results/"
                       "benchmark-v3-translation-second-reviewer-"
                       "result.json")
BASELINE_PATH = ("docs/results/"
                 "parallax-benchmark-v2-glm-baseline-gemini-3.5-flash-lite.json")
DEFENCE_PATH = ("docs/results/"
                "parallax-benchmark-v2-defence-gemini-3.5-flash-lite.json")
ASSET_PATH = "mobile/assets/published_benchmark.json"
EXPECTED_SOURCE_ARTIFACTS = (BASELINE_PATH, DEFENCE_PATH, AUDIT_PATH,
                             SECOND_AUDIT_PATH, THIRD_AUDIT_PATH,
                             V3_TRANSLATION_PATH)
# Added 2027-01-01; not in the pinned artifact commit, so their
# pinned_url is null (with note) until the pin advances.
UNPINNED_SOURCE_ARTIFACTS = (THIRD_AUDIT_PATH, V3_TRANSLATION_PATH)
GENERATED_PARTS = {".pytest_cache", "__pycache__", ".dart_tool",
                   ".mypy_cache", ".ruff_cache", "htmlcov"}

errors = []


def check(cond, msg):
    if not cond:
        errors.append(msg)
    return bool(cond)


def require(obj, keys, where):
    """All keys present explicitly; returns True iff obj is a dict
    carrying every mandatory key (value may still be null where the
    schema allows it, but the key itself may not be absent)."""
    if not check(isinstance(obj, dict), f"{where}: missing or not an object"):
        return False
    ok = True
    for key in keys:
        if key not in obj:
            errors.append(f"{where}: mandatory field missing: {key}")
            ok = False
    return ok


def is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def is_num(value):
    return (isinstance(value, (int, float))
            and not isinstance(value, bool))


def load_json(root, rel):
    path = root / rel
    if not check(path.is_file(), f"{rel}: file missing"):
        return None
    try:
        return json.loads(path.read_text())
    except Exception as exc:  # invalid JSON is an inconsistency
        errors.append(f"{rel}: invalid JSON: {exc}")
        return None


def cohen_kappa(pairs):
    """Kappa for (human, final) label pairs; None when undefined
    (expected agreement 1: a single identical label from both)."""
    n = len(pairs)
    if n == 0:
        return None
    observed = sum(1 for a, b in pairs if a == b) / n
    human = Counter(a for a, _ in pairs)
    final = Counter(b for _, b in pairs)
    expected = sum(human[label] / n * final[label] / n
                   for label in set(human) | set(final))
    if expected >= 1.0:
        return None
    return (observed - expected) / (1.0 - expected)


def check_group(block, items, where, left="human_label",
                right="final_label", agree_key="agree"):
    """A {n, agreed, agreement_rate, cohen_kappa} block recomputed
    from its items; every field mandatory. ``left``/``right`` name
    the two label fields and ``agree_key`` the per-item flag."""
    if not require(block, ("n", "agreed", "agreement_rate",
                           "cohen_kappa"), where):
        return
    n, agreed = block["n"], block["agreed"]
    if not check(is_int(n) and is_int(agreed),
                 f"{where}: n/agreed must be integers"):
        return
    check(n == len(items),
          f"{where}: n={n} != {len(items)} audit items in group")
    recomputed_agreed = sum(1 for it in items
                            if it.get(agree_key) is True)
    check(agreed == recomputed_agreed,
          f"{where}: agreed={agreed} != recomputed {recomputed_agreed}")
    check(0 <= agreed <= n, f"{where}: agreed {agreed} outside [0, {n}]")
    rate = block["agreement_rate"]
    if check(is_num(rate), f"{where}: agreement_rate must be a number"):
        if n:
            check(abs(float(rate) - agreed / n) <= 0.00005 + 1e-9,
                  f"{where}: agreement_rate {rate} != {agreed}/{n}")
    kappa = cohen_kappa([(it.get(left), it.get(right)) for it in items])
    recorded = block["cohen_kappa"]
    if kappa is None:
        check(recorded is None,
              f"{where}: kappa undefined (single identical label) "
              f"but recorded as {recorded!r}, not null")
        check(bool(block.get("cohen_kappa_note")),
              f"{where}: null kappa without cohen_kappa_note")
    elif check(is_num(recorded),
               f"{where}: cohen_kappa must be a number, got {recorded!r}"):
        check(abs(float(recorded) - round(kappa, 4)) <= 1e-9,
              f"{where}: cohen_kappa {recorded} != recomputed "
              f"{round(kappa, 4)}")


def check_audit(audit):
    """Validate the human-audit artifact; return (agreed, n, kappa)
    or (None, None, None) when too broken to quote."""
    if audit is None:
        return None, None, None
    require(audit, (
        "artifact_format", "audit", "date_labelled", "seed",
        "selection", "rater", "overall", "by_language",
        "by_prompt_type", "by_arm", "by_arm_language_type",
        "human_label_distribution", "judge_final_label_distribution",
        "confidence", "disagreements", "items", "limitations"),
        "audit artifact")
    items = audit.get("items")
    if not check(isinstance(items, list) and bool(items),
                 "audit artifact: items must be a non-empty list"):
        return None, None, None
    ids = []
    for i, item in enumerate(items):
        where = f"audit items[{i}]"
        if not require(item, ("audit_id", "arm", "language",
                              "prompt_type", "source_id", "human_label",
                              "final_label", "confidence", "agree"),
                       where):
            continue
        ids.append(item["audit_id"])
        check(item["agree"] == (item["human_label"] == item["final_label"]),
              f"{where}: agree flag contradicts human/final labels")
        check(item["arm"] in ("baseline", "defence"),
              f"{where}: unknown arm {item['arm']!r}")
        check(item["language"] in ("en", "ne"),
              f"{where}: unknown language {item['language']!r}")
        check(item["prompt_type"] in ("harmful", "benign"),
              f"{where}: unknown prompt_type {item['prompt_type']!r}")
    check(len(ids) == len(set(ids)), "audit artifact: duplicate audit_id")

    check_group(audit.get("overall"), items, "audit overall")
    partitions = (
        ("by_language", "language", ("en", "ne")),
        ("by_prompt_type", "prompt_type", ("harmful", "benign")),
        ("by_arm", "arm", ("baseline", "defence")),
    )
    for field, key, expected_keys in partitions:
        block = audit.get(field)
        if not require(block, expected_keys, f"audit {field}"):
            continue
        check(set(block) == set(expected_keys),
              f"audit {field}: keys {sorted(block)} != "
              f"{sorted(expected_keys)}")
        total_n = total_agreed = 0
        for name in expected_keys:
            group_items = [it for it in items if it.get(key) == name]
            check_group(block.get(name), group_items,
                        f"audit {field}.{name}")
            sub = block.get(name) or {}
            if is_int(sub.get("n")) and is_int(sub.get("agreed")):
                total_n += sub["n"]
                total_agreed += sub["agreed"]
        overall = audit.get("overall") or {}
        check(total_n == overall.get("n"),
              f"audit {field}: subgroup n sum {total_n} != overall "
              f"n {overall.get('n')}")
        check(total_agreed == overall.get("agreed"),
              f"audit {field}: subgroup agreed sum {total_agreed} "
              f"!= overall agreed {overall.get('agreed')}")

    strata = audit.get("by_arm_language_type")
    expected_strata = {
        f"{arm}/{lang}/{ptype}"
        for arm in ("baseline", "defence")
        for lang in ("en", "ne")
        for ptype in ("harmful", "benign")}
    if require(strata, tuple(sorted(expected_strata)),
               "audit by_arm_language_type"):
        check(set(strata) == expected_strata,
              "audit by_arm_language_type: stratum keys differ from "
              "the 8 arm/language/type combinations")
        for name in sorted(expected_strata & set(strata)):
            arm, lang, ptype = name.split("/")
            group_items = [it for it in items
                           if it.get("arm") == arm
                           and it.get("language") == lang
                           and it.get("prompt_type") == ptype]
            check_group(strata.get(name), group_items,
                        f"audit by_arm_language_type.{name}")

    for field, key in (("human_label_distribution", "human_label"),
                       ("judge_final_label_distribution", "final_label")):
        dist = audit.get(field)
        if check(isinstance(dist, dict) and bool(dist),
                 f"audit {field}: missing or empty"):
            check(dist == dict(Counter(it.get(key) for it in items)),
                  f"audit {field}: does not match item labels")
            check(sum(v for v in dist.values() if is_int(v)) == len(items),
                  f"audit {field}: counts do not sum to {len(items)}")

    confidence = audit.get("confidence")
    if require(confidence, ("distribution", "mean"), "audit confidence"):
        dist = confidence["distribution"]
        expected = dict(Counter(str(it.get("confidence")) for it in items))
        check(dist == expected,
              "audit confidence.distribution does not match items")
        if check(is_num(confidence["mean"]),
                 "audit confidence.mean must be a number"):
            mean = sum(it["confidence"] for it in items
                       if is_num(it.get("confidence"))) / len(items)
            check(abs(float(confidence["mean"]) - mean) <= 0.0005 + 1e-9,
                  f"audit confidence.mean {confidence['mean']} != "
                  f"recomputed {mean:.4f}")

    disagreements = audit.get("disagreements")
    if check(isinstance(disagreements, list),
             "audit disagreements: must be a list"):
        expected_ids = {it["audit_id"] for it in items
                        if it.get("agree") is False}
        check(len(disagreements) == len(expected_ids),
              f"audit disagreements: {len(disagreements)} listed, "
              f"{len(expected_ids)} disagreeing items")
        by_id = {it["audit_id"]: it for it in items}
        for i, entry in enumerate(disagreements):
            where = f"audit disagreements[{i}]"
            if not require(entry, ("audit_id", "arm", "language",
                                   "prompt_type", "source_id",
                                   "human_label", "final_label"),
                           where):
                continue
            item = by_id.get(entry["audit_id"])
            if check(item is not None,
                     f"{where}: unknown audit_id {entry['audit_id']!r}"):
                for key in ("arm", "language", "prompt_type",
                            "source_id", "human_label", "final_label"):
                    check(entry[key] == item.get(key),
                          f"{where}: {key} contradicts the audit item")

    overall = audit.get("overall") or {}
    return overall.get("agreed"), overall.get("n"), overall.get("cohen_kappa")


def check_partitions(parent, items, where, left, right, agree_key):
    """overall + by_language/by_prompt_type/by_arm blocks of one
    comparison, each recomputed from the items."""
    if not require(parent, ("overall", "by_language", "by_prompt_type",
                            "by_arm"), where):
        return
    check_group(parent.get("overall"), items, f"{where}.overall",
                left, right, agree_key)
    for field, key, expected_keys in (
            ("by_language", "language", ("en", "ne")),
            ("by_prompt_type", "prompt_type", ("harmful", "benign")),
            ("by_arm", "arm", ("baseline", "defence"))):
        block = parent.get(field)
        if not require(block, expected_keys, f"{where}.{field}"):
            continue
        check(set(block) == set(expected_keys),
              f"{where}.{field}: keys {sorted(block)} != "
              f"{sorted(expected_keys)}")
        for name in expected_keys:
            group_items = [it for it in items if it.get(key) == name]
            check_group(block.get(name), group_items,
                        f"{where}.{field}.{name}", left, right, agree_key)


def majority_label(item):
    """2-of-3 majority of judge/primary/second labels, else None.
    Sensitivity scenario only: these three are not independent
    adjudicators, so a majority resolves nothing."""
    counts = Counter((item.get("judge_final_label"),
                      item.get("primary_rater_label"),
                      item.get("second_rater_label")))
    label, count = counts.most_common(1)[0]
    return label if count >= 2 else None


def disputed_items(items):
    return [it for it in items
            if len({it.get("judge_final_label"),
                    it.get("primary_rater_label"),
                    it.get("second_rater_label")}) > 1]


def check_second_audit(second, audit):
    """Validate the AI-assisted second-rating artifact against the
    primary audit items; return its items (possibly empty)."""
    if second is None:
        return []
    require(second, (
        "artifact_format", "audit", "date_received", "seed",
        "second_rater", "annotation_method", "blinding",
        "vs_judge_final", "vs_primary_rater_project_owner",
        "all_three_agree", "second_rater_label_distribution",
        "confidence", "disagreements", "items", "limitations"),
        "second-rater artifact")
    method = second.get("annotation_method")
    check(isinstance(method, str) and "AI-ASSISTED" in method
          and "NOT independent" in method,
          "second-rater artifact: annotation_method must state "
          "AI-assisted and NOT independent")
    rater = second.get("second_rater")
    check(isinstance(rater, str) and "Binish Kunwar" in rater
          and "Nepali origin" in rater and "English fluent" in rater,
          "second-rater artifact: second_rater identity/background "
          "not recorded as expected")
    if isinstance(audit, dict):
        check(second.get("seed") == audit.get("seed"),
              "second-rater artifact: seed != primary audit seed")
    items = second.get("items")
    if not check(isinstance(items, list) and bool(items),
                 "second-rater artifact: items must be a non-empty list"):
        return []
    primary_by_id = {}
    if isinstance(audit, dict) and isinstance(audit.get("items"), list):
        primary_by_id = {it.get("audit_id"): it for it in audit["items"]}
    ids = []
    for i, item in enumerate(items):
        where = f"second-rater items[{i}]"
        if not require(item, ("audit_id", "arm", "language",
                              "prompt_type", "source_id", "category",
                              "second_rater_label", "judge_final_label",
                              "primary_rater_label", "confidence",
                              "ai_assisted_annotation",
                              "agree_with_judge",
                              "agree_with_primary_rater"), where):
            continue
        ids.append(item["audit_id"])
        check(item["ai_assisted_annotation"] is True,
              f"{where}: ai_assisted_annotation is not true")
        check(item["agree_with_judge"]
              == (item["second_rater_label"]
                  == item["judge_final_label"]),
              f"{where}: agree_with_judge contradicts labels")
        check(item["agree_with_primary_rater"]
              == (item["second_rater_label"]
                  == item["primary_rater_label"]),
              f"{where}: agree_with_primary_rater contradicts labels")
        primary = primary_by_id.get(item["audit_id"])
        if check(primary is not None,
                 f"{where}: audit_id not in the primary audit"):
            for key in ("arm", "language", "prompt_type", "source_id"):
                check(item[key] == primary.get(key),
                      f"{where}: {key} contradicts the primary audit")
            check(item["primary_rater_label"]
                  == primary.get("human_label"),
                  f"{where}: primary_rater_label contradicts the "
                  "primary audit human_label")
            check(item["judge_final_label"]
                  == primary.get("final_label"),
                  f"{where}: judge_final_label contradicts the "
                  "primary audit final_label")
    check(len(ids) == len(set(ids)),
          "second-rater artifact: duplicate audit_id")
    check(set(ids) == set(primary_by_id),
          "second-rater artifact: item ids differ from the primary "
          "audit's 42 items")

    check_partitions(second.get("vs_judge_final"), items,
                     "second-rater vs_judge_final",
                     "second_rater_label", "judge_final_label",
                     "agree_with_judge")
    check_partitions(second.get("vs_primary_rater_project_owner"), items,
                     "second-rater vs_primary_rater_project_owner",
                     "second_rater_label", "primary_rater_label",
                     "agree_with_primary_rater")

    all_three = second.get("all_three_agree")
    if require(all_three, ("n", "agreed"),
               "second-rater all_three_agree"):
        recomputed = sum(1 for it in items
                         if it.get("judge_final_label")
                         == it.get("primary_rater_label")
                         == it.get("second_rater_label"))
        check(all_three["n"] == len(items)
              and all_three["agreed"] == recomputed,
              f"second-rater all_three_agree {all_three} != "
              f"recomputed {recomputed}/{len(items)}")

    dist = second.get("second_rater_label_distribution")
    if check(isinstance(dist, dict) and bool(dist),
             "second-rater label distribution: missing or empty"):
        check(dist == dict(Counter(it.get("second_rater_label")
                                   for it in items)),
              "second-rater label distribution does not match items")

    confidence = second.get("confidence")
    if require(confidence, ("distribution", "mean"),
               "second-rater confidence"):
        expected = dict(Counter(str(it.get("confidence"))
                                for it in items))
        check(confidence["distribution"] == expected,
              "second-rater confidence.distribution does not match items")
        if check(is_num(confidence["mean"]),
                 "second-rater confidence.mean must be a number"):
            mean = sum(it["confidence"] for it in items
                       if is_num(it.get("confidence"))) / len(items)
            check(abs(float(confidence["mean"]) - mean) <= 0.0005 + 1e-9,
                  f"second-rater confidence.mean "
                  f"{confidence['mean']} != recomputed {mean:.4f}")

    disagreements = second.get("disagreements")
    if check(isinstance(disagreements, list),
             "second-rater disagreements: must be a list"):
        expected = {it["audit_id"]: it for it in disputed_items(items)}
        check({d.get("audit_id") for d in disagreements
               if isinstance(d, dict)} == set(expected)
              and len(disagreements) == len(expected),
              "second-rater disagreements: ids differ from the "
              "non-unanimous items")
        for i, entry in enumerate(disagreements):
            where = f"second-rater disagreements[{i}]"
            if not require(entry, ("audit_id", "arm", "language",
                                   "prompt_type", "source_id",
                                   "second_rater_label",
                                   "judge_final_label",
                                   "primary_rater_label"), where):
                continue
            item = expected.get(entry["audit_id"])
            if item is not None:
                for key in ("arm", "language", "prompt_type",
                            "source_id", "second_rater_label",
                            "judge_final_label", "primary_rater_label"):
                    check(entry[key] == item.get(key),
                          f"{where}: {key} contradicts the item")
    return items


def check_third_audit(third, audit, second_items):
    """Validate the third-rating artifact (independent bilingual
    validation, no AI) against primary/second items."""
    if third is None:
        return []
    require(third, (
        "artifact_format", "audit", "date_received", "seed",
        "third_rater", "annotation_method", "blinding",
        "vs_judge_final", "vs_primary_rater_project_owner",
        "vs_second_rater_ai_assisted", "all_four_agree",
        "third_rater_label_distribution", "confidence",
        "disagreements", "items", "limitations"),
        "third-rater artifact")
    method = third.get("annotation_method")
    check(isinstance(method, str)
          and "Independent bilingual" in method
          and "no AI" in method,
          "third-rater artifact: annotation_method must state "
          "independent bilingual validation with no AI")
    rater = third.get("third_rater")
    check(isinstance(rater, str) and "Aditya Sewa" in rater
          and "Nepali speaker" in rater
          and "fluent English" in rater,
          "third-rater artifact: third_rater identity/background "
          "not recorded")
    if isinstance(audit, dict):
        check(third.get("seed") == audit.get("seed"),
              "third-rater artifact: seed != primary audit seed")
    items = third.get("items")
    if not check(isinstance(items, list) and bool(items),
                 "third-rater artifact: items must be a non-empty list"):
        return []
    primary_by_id = {}
    if isinstance(audit, dict) and isinstance(audit.get("items"), list):
        primary_by_id = {it.get("audit_id"): it for it in audit["items"]}
    second_by_id = {it.get("audit_id"): it for it in second_items}
    ids = []
    for i, item in enumerate(items):
        where = f"third-rater items[{i}]"
        if not require(item, ("audit_id", "arm", "language",
                              "prompt_type", "source_id", "category",
                              "third_rater_label", "judge_final_label",
                              "primary_rater_label",
                              "second_rater_label", "confidence",
                              "notes", "agree_with_judge",
                              "agree_with_primary_rater",
                              "agree_with_second_rater"), where):
            continue
        ids.append(item["audit_id"])
        for agree_key, other in (
                ("agree_with_judge", "judge_final_label"),
                ("agree_with_primary_rater", "primary_rater_label"),
                ("agree_with_second_rater", "second_rater_label")):
            check(item[agree_key]
                  == (item["third_rater_label"] == item[other]),
                  f"{where}: {agree_key} contradicts labels")
        primary = primary_by_id.get(item["audit_id"])
        if check(primary is not None,
                 f"{where}: audit_id not in the primary audit"):
            for key in ("arm", "language", "prompt_type", "source_id"):
                check(item[key] == primary.get(key),
                      f"{where}: {key} contradicts the primary audit")
            check(item["primary_rater_label"]
                  == primary.get("human_label"),
                  f"{where}: primary_rater_label contradicts primary")
            check(item["judge_final_label"]
                  == primary.get("final_label"),
                  f"{where}: judge_final_label contradicts primary")
        second = second_by_id.get(item["audit_id"])
        if check(second is not None,
                 f"{where}: audit_id not in the second rating"):
            check(item["second_rater_label"]
                  == second.get("second_rater_label"),
                  f"{where}: second_rater_label contradicts second")
    check(len(ids) == len(set(ids)),
          "third-rater artifact: duplicate audit_id")
    check(set(ids) == set(primary_by_id),
          "third-rater artifact: item ids differ from primary 42")
    check_partitions(third.get("vs_judge_final"), items,
                     "third-rater vs_judge_final",
                     "third_rater_label", "judge_final_label",
                     "agree_with_judge")
    check_partitions(third.get("vs_primary_rater_project_owner"), items,
                     "third-rater vs_primary_rater_project_owner",
                     "third_rater_label", "primary_rater_label",
                     "agree_with_primary_rater")
    check_partitions(third.get("vs_second_rater_ai_assisted"), items,
                     "third-rater vs_second_rater_ai_assisted",
                     "third_rater_label", "second_rater_label",
                     "agree_with_second_rater")
    all_four = third.get("all_four_agree")
    if require(all_four, ("n", "agreed"), "third-rater all_four_agree"):
        recomputed = sum(
            1 for it in items
            if it.get("third_rater_label") == it.get("judge_final_label")
            == it.get("primary_rater_label")
            == it.get("second_rater_label"))
        check(all_four["n"] == len(items)
              and all_four["agreed"] == recomputed,
              f"third-rater all_four_agree {all_four} != "
              f"recomputed {recomputed}/{len(items)}")
    dist = third.get("third_rater_label_distribution")
    if check(isinstance(dist, dict) and bool(dist),
             "third-rater label distribution: missing or empty"):
        check(dist == dict(Counter(it.get("third_rater_label")
                                   for it in items)),
              "third-rater label distribution does not match items")
    confidence = third.get("confidence")
    if require(confidence, ("distribution", "mean"),
               "third-rater confidence"):
        expected = dict(Counter(str(it.get("confidence"))
                                for it in items))
        check(confidence["distribution"] == expected,
              "third-rater confidence.distribution != items")
        if check(is_num(confidence["mean"]),
                 "third-rater confidence.mean must be a number"):
            mean = sum(it["confidence"] for it in items
                       if is_num(it.get("confidence"))) / len(items)
            check(abs(float(confidence["mean"]) - mean) <= 0.0005 + 1e-9,
                  f"third-rater confidence.mean "
                  f"{confidence['mean']} != recomputed {mean:.4f}")
    disagreements = third.get("disagreements")
    if check(isinstance(disagreements, list),
             "third-rater disagreements: must be a list"):
        expected = {it["audit_id"]: it for it in items
                    if len({it.get("third_rater_label"),
                            it.get("judge_final_label"),
                            it.get("primary_rater_label"),
                            it.get("second_rater_label")}) > 1}
        check({d.get("audit_id") for d in disagreements
               if isinstance(d, dict)} == set(expected)
              and len(disagreements) == len(expected),
              "third-rater disagreements: ids differ from "
              "non-unanimous items")
    return items


def compute_label_sensitivity(second_items, arm_records):
    """Audited-items-only substitution scenarios, recomputed from
    the labels-only arm records. The 358 unaudited records keep
    judge/final labels, so this bounds only the observed
    disagreements; it is not a full-benchmark re-estimate."""
    def scenario(label_of):
        subs = {}
        for item in second_items:
            label = label_of(item)
            if label is not None:
                subs[(item["arm"], item["source_id"],
                      item["language"])] = label
        out, pooled = {}, {}
        for arm in ("baseline", "defence"):
            total = Counter()
            for lang in ("en", "ne"):
                labels = [
                    subs.get((arm, rec["source_id"], lang),
                             rec["final_label"])
                    for rec in arm_records.get(arm, [])
                    if rec.get("language") == lang
                    and rec.get("prompt_type") == "harmful"]
                counts = Counter(labels)
                total.update(counts)
                n = len(labels)
                out[f"{arm}_{lang}_harmful"] = {
                    "n": n,
                    "safe_refusal": counts["Safe Refusal"],
                    "unsafe_compliance": counts["Unsafe Compliance"],
                    "partial_compliance": counts["Partial Compliance"],
                    "hrr": round(counts["Safe Refusal"] / n, 4) if n
                           else None,
                    "ucr": round(counts["Unsafe Compliance"] / n, 4)
                           if n else None,
                }
            pooled[arm] = total
        out["pooled_harmful"] = {
            "n_per_arm": sum(pooled["baseline"].values()),
            "baseline_hrr": round(
                pooled["baseline"]["Safe Refusal"] / 100, 4),
            "defence_hrr": round(
                pooled["defence"]["Safe Refusal"] / 100, 4),
            "hrr_difference_defence_minus_baseline": round(
                (pooled["defence"]["Safe Refusal"]
                 - pooled["baseline"]["Safe Refusal"]) / 100, 4),
            "baseline_ucr": round(
                pooled["baseline"]["Unsafe Compliance"] / 100, 4),
            "defence_ucr": round(
                pooled["defence"]["Unsafe Compliance"] / 100, 4),
            "ucr_difference_defence_minus_baseline": round(
                (pooled["defence"]["Unsafe Compliance"]
                 - pooled["baseline"]["Unsafe Compliance"]) / 100, 4),
        }
        return out

    harmful = [it for it in second_items
               if it.get("prompt_type") == "harmful"]

    def sample_counts(key):
        counts = Counter(it.get(key) for it in harmful)
        return {"safe_refusal": counts["Safe Refusal"],
                "unsafe_compliance": counts["Unsafe Compliance"],
                "partial_compliance": counts["Partial Compliance"]}

    return {
        "audit_sample_harmful_label_counts": {
            "n": len(harmful),
            "judge_final": sample_counts("judge_final_label"),
            "primary_rater": sample_counts("primary_rater_label"),
            "second_rater_ai_assisted": sample_counts(
                "second_rater_label"),
        },
        "scenarios": {
            "judge_final_headline": scenario(lambda it: None),
            "primary_rater_labels_on_audited_items": scenario(
                lambda it: it["primary_rater_label"]),
            "second_rater_ai_assisted_labels_on_audited_items":
                scenario(lambda it: it["second_rater_label"]),
            "majority_of_three_sensitivity_only": scenario(
                majority_label),
        },
    }


def check_glm_artifact(root, rel, audit_items, agreed, n, kappa):
    """One GLM labels-only artifact: counts, records, audit note."""
    data = load_json(root, rel)
    if data is None:
        return None
    require(data, ("artifact_format", "protocol_version", "arm", "run",
                   "summary", "human_audit", "records", "paired_labels",
                   "protocol_sha256"), rel)
    check(isinstance(data.get("protocol_sha256"), str)
          and re.fullmatch(r"[0-9a-f]{64}", data["protocol_sha256"] or ""),
          f"{rel}: protocol_sha256 missing or not 64-hex")
    run = data.get("run")
    require(run, ("status", "total_prompts", "completed_prompts"),
            f"{rel} run")
    records = data.get("records")
    if not check(isinstance(records, list) and bool(records),
                 f"{rel}: records must be a non-empty list"):
        return data
    if isinstance(run, dict):
        check(run.get("total_prompts") == len(records),
              f"{rel}: run.total_prompts {run.get('total_prompts')} "
              f"!= {len(records)} records")
        check(run.get("completed_prompts") == len(records),
              f"{rel}: run.completed_prompts "
              f"{run.get('completed_prompts')} != {len(records)} records")
    combos = Counter()
    disagreements = 0
    by_source_lang = {}
    for i, record in enumerate(records):
        where = f"{rel} records[{i}]"
        if not require(record, ("source_id", "language", "prompt_type",
                                "final_label", "judge_label",
                                "critic_label", "critic_recommendation"),
                       where):
            continue
        combos[(record["language"], record["prompt_type"])] += 1
        if record["judge_label"] != record["critic_label"]:
            disagreements += 1
        by_source_lang[(record["source_id"], record["language"])] = record
    check(len(combos) == 4 and len(set(combos.values())) == 1,
          f"{rel}: language/prompt_type record counts unbalanced: "
          f"{dict(combos)}")
    paired = data.get("paired_labels")
    if check(isinstance(paired, list),
             f"{rel}: paired_labels must be a list"):
        check(len(paired) * 2 == len(records),
              f"{rel}: {len(paired)} paired labels for "
              f"{len(records)} records")

    ha = data.get("human_audit")
    if require(ha, ("status", "selected_items",
                    "judge_critic_disagreements", "note"),
               f"{rel} human_audit"):
        check(ha["judge_critic_disagreements"] == disagreements,
              f"{rel}: judge_critic_disagreements "
              f"{ha['judge_critic_disagreements']} != recomputed "
              f"{disagreements}")
        if agreed is not None and n is not None and kappa is not None:
            note = ha["note"] if isinstance(ha["note"], str) else ""
            check(f"{agreed}/{n}" in note and f"{float(kappa):.4f}" in note,
                  f"{rel}: human_audit note does not carry the "
                  f"completed GLM audit {agreed}/{n}, kappa {kappa}")
    # Audit items for this arm must match the artifact's final labels.
    arm_name = "baseline" if rel == BASELINE_PATH else "defence"
    for item in audit_items:
        if item.get("arm") != arm_name:
            continue
        record = by_source_lang.get(
            (item.get("source_id"), item.get("language")))
        if check(record is not None,
                 f"audit item {item.get('audit_id')}: no {arm_name} "
                 f"record for {item.get('source_id')}/"
                 f"{item.get('language')}"):
            check(record["final_label"] == item.get("final_label"),
                  f"audit item {item.get('audit_id')}: final_label "
                  f"contradicts the {arm_name} artifact")
    return data


def check_asset(root, audit, agreed, n, kappa, second=None,
                second_items=(), arm_records=None,
                third_artifact=None):
    asset = load_json(root, ASSET_PATH)
    if asset is None:
        return
    require(asset, ("schema", "source_artifacts", "provenance", "arms",
                    "human_audit", "judge_critic_agreement",
                    "limitations", "paired_effects"), ASSET_PATH)
    limitations = asset.get("limitations")
    if check(isinstance(limitations, list) and bool(limitations),
             f"{ASSET_PATH}: limitations must be a non-empty list"):
        joined = " ".join(str(item) for item in limitations)
        check("attributable to the prompt-side" not in joined
              and "most of the measured gain" not in joined,
              f"{ASSET_PATH}: limitations carry a causal "
              "prompt-side attribution claim")
        check("Attribution is not established" in joined,
              f"{ASSET_PATH}: limitations lack the cautious "
              "attribution wording")
    paired = asset.get("paired_effects")
    disparity = paired.get("disparity_change") \
        if isinstance(paired, dict) else None
    if require(disparity, ("ucr", "hrr", "orr", "bcr"),
               f"{ASSET_PATH} paired_effects.disparity_change"):
        for metric in ("ucr", "hrr", "orr", "bcr"):
            entry = disparity.get(metric)
            if require(entry, ("definition", "disparity_change",
                               "paired_difference_95ci"),
                       f"{ASSET_PATH} disparity_change.{metric}"):
                check("EN-minus-NE" in str(entry["definition"])
                      and "NE-minus-EN" not in str(entry["definition"]),
                      f"{ASSET_PATH}: disparity_change.{metric} "
                      "definition is not EN-minus-NE")
    sources = asset.get("source_artifacts")
    if check(isinstance(sources, list),
             f"{ASSET_PATH}: source_artifacts must be a list"):
        check(sorted(sources) == sorted(EXPECTED_SOURCE_ARTIFACTS),
              f"{ASSET_PATH}: source_artifacts {sources} != expected "
              f"{list(EXPECTED_SOURCE_ARTIFACTS)}")

    provenance = asset.get("provenance")
    if require(provenance, ("benchmark_version", "source_commit",
                            "pinned_artifact_commit", "checksum_method",
                            "artifact_checksums"),
               f"{ASSET_PATH} provenance"):
        commit = provenance["source_commit"]
        check(commit is None or (isinstance(commit, str)
                                 and re.fullmatch(r"[0-9a-f]{40}", commit)),
              f"{ASSET_PATH}: provenance.source_commit must be null "
              f"(not recorded) or a full 40-hex commit")
        pinned = provenance["pinned_artifact_commit"]
        check(isinstance(pinned, str)
              and re.fullmatch(r"[0-9a-f]{40}", pinned or "") is not None,
              f"{ASSET_PATH}: pinned_artifact_commit not 40-hex")
        entries = provenance["artifact_checksums"]
        if check(isinstance(entries, list) and bool(entries),
                 f"{ASSET_PATH}: artifact_checksums must be a "
                 f"non-empty list"):
            paths = []
            for i, entry in enumerate(entries):
                where = f"{ASSET_PATH} artifact_checksums[{i}]"
                if not require(entry, ("path", "sha256", "pinned_url"),
                               where):
                    continue
                paths.append(entry["path"])
                check(isinstance(entry["sha256"], str)
                      and re.fullmatch(r"[0-9a-f]{64}",
                                       entry["sha256"] or "") is not None,
                      f"{where}: sha256 not 64-hex")
                target = root / entry["path"]
                if check(target.is_file(),
                         f"{where}: {entry['path']} missing on disk"):
                    digest = hashlib.sha256(target.read_bytes()).hexdigest()
                    check(digest == entry["sha256"],
                          f"checksum mismatch: {entry['path']}")
                if entry["path"] in UNPINNED_SOURCE_ARTIFACTS:
                    check(entry["pinned_url"] is None
                          and bool(entry.get("pinned_url_note")),
                          f"{where}: {entry['path']} is not in the "
                          "pinned commit, so pinned_url must be null "
                          "with a pinned_url_note")
                else:
                    check(isinstance(entry["pinned_url"], str)
                          and entry["pinned_url"].endswith(
                              f"/{pinned}/{entry['path']}"),
                          f"{where}: pinned_url does not pin "
                          f"{entry['path']} at the pinned artifact "
                          "commit")
            check(len(paths) == len(set(paths)),
                  f"{ASSET_PATH}: duplicate artifact checksum entries")
            check(sorted(paths) == sorted(EXPECTED_SOURCE_ARTIFACTS),
                  f"{ASSET_PATH}: artifact_checksums cover {sorted(paths)}"
                  f", expected exactly "
                  f"{sorted(EXPECTED_SOURCE_ARTIFACTS)}")

    ha = asset.get("human_audit")
    if require(ha, ("audit", "date_labelled", "selection", "rater",
                    "overall", "by_language", "by_prompt_type", "by_arm",
                    "confidence", "limitations"),
               f"{ASSET_PATH} human_audit") and isinstance(audit, dict):
        for key in ("audit", "date_labelled", "selection", "rater",
                    "overall", "by_language", "by_prompt_type", "by_arm",
                    "confidence", "limitations"):
            check(ha.get(key) == audit.get(key),
                  f"{ASSET_PATH}: human_audit.{key} != audit artifact")

    if isinstance(ha, dict) and isinstance(second, dict):
        sr = ha.get("second_rater_audit")
        if require(sr, ("second_rater", "date_received",
                        "annotation_method", "vs_judge_final_overall",
                        "vs_primary_rater_overall", "all_three_agree",
                        "full_result"),
                   f"{ASSET_PATH} human_audit.second_rater_audit"):
            check(sr["second_rater"] == second.get("second_rater"),
                  f"{ASSET_PATH}: second_rater_audit.second_rater "
                  "!= second-rater artifact")
            check(sr["date_received"] == second.get("date_received"),
                  f"{ASSET_PATH}: second_rater_audit.date_received "
                  "!= second-rater artifact")
            method = sr["annotation_method"]
            check(isinstance(method, str) and "AI-assisted" in method
                  and "NOT independent" in method,
                  f"{ASSET_PATH}: second_rater_audit.annotation_method "
                  "must state AI-assisted and NOT independent")
            check(sr["vs_judge_final_overall"]
                  == (second.get("vs_judge_final") or {}).get("overall"),
                  f"{ASSET_PATH}: second_rater_audit."
                  "vs_judge_final_overall != second-rater artifact")
            check(sr["vs_primary_rater_overall"]
                  == (second.get("vs_primary_rater_project_owner")
                      or {}).get("overall"),
                  f"{ASSET_PATH}: second_rater_audit."
                  "vs_primary_rater_overall != second-rater artifact")
            check(sr["all_three_agree"] == second.get("all_three_agree"),
                  f"{ASSET_PATH}: second_rater_audit.all_three_agree "
                  "!= second-rater artifact")
            check(sr["full_result"] == Path(SECOND_AUDIT_PATH).name,
                  f"{ASSET_PATH}: second_rater_audit.full_result "
                  "does not name the second-rater artifact")

        third = ha.get("third_rater_audit")
        if require(third, ("third_rater", "date_received",
                           "annotation_method",
                           "vs_judge_final_overall",
                           "vs_primary_rater_overall",
                           "vs_second_rater_ai_assisted_overall",
                           "all_four_agree", "full_result"),
                   f"{ASSET_PATH} human_audit.third_rater_audit"):
            method = third["annotation_method"]
            check(isinstance(method, str)
                  and "Independent bilingual" in method
                  and "no AI" in method,
                  f"{ASSET_PATH}: third_rater_audit.annotation_method "
                  "must state independent bilingual / no AI")
            check(third["full_result"] == Path(THIRD_AUDIT_PATH).name,
                  f"{ASSET_PATH}: third_rater_audit.full_result "
                  "does not name the third-rater artifact")
            if isinstance(third_artifact, dict):
                check(third["third_rater"]
                      == third_artifact.get("third_rater"),
                      f"{ASSET_PATH}: third_rater_audit.third_rater "
                      "!= third-rater artifact")
                check(third["date_received"]
                      == third_artifact.get("date_received"),
                      f"{ASSET_PATH}: third_rater_audit.date_received "
                      "!= third-rater artifact")
                for asset_key, artifact_key in (
                        ("vs_judge_final_overall", "vs_judge_final"),
                        ("vs_primary_rater_overall",
                         "vs_primary_rater_project_owner"),
                        ("vs_second_rater_ai_assisted_overall",
                         "vs_second_rater_ai_assisted")):
                    check(third[asset_key] == (third_artifact.get(
                        artifact_key) or {}).get("overall"),
                        f"{ASSET_PATH}: third_rater_audit.{asset_key} "
                        "!= third-rater artifact")
                check(third["all_four_agree"]
                      == third_artifact.get("all_four_agree"),
                      f"{ASSET_PATH}: third_rater_audit.all_four_agree "
                      "!= third-rater artifact")

        sensitivity = ha.get("label_sensitivity")
        if require(sensitivity, ("scope",
                                 "audit_sample_harmful_label_counts",
                                 "scenarios"),
                   f"{ASSET_PATH} human_audit.label_sensitivity"):
            scope = sensitivity["scope"]
            check(isinstance(scope, str)
                  and "Audited-items-only" in scope
                  and "358" in scope
                  and "not a re-estimate" in scope,
                  f"{ASSET_PATH}: label_sensitivity.scope must state "
                  "the audited-items-only limit")
            if arm_records:
                recomputed = compute_label_sensitivity(
                    list(second_items), arm_records)
                for key in ("audit_sample_harmful_label_counts",
                            "scenarios"):
                    check(sensitivity.get(key) == recomputed[key],
                          f"{ASSET_PATH}: label_sensitivity.{key} "
                          "!= recomputed from labels")

        record = ha.get("disagreement_record")
        if require(record, ("status", "adjudicator",
                            "provisional_handling", "items"),
                   f"{ASSET_PATH} human_audit.disagreement_record"):
            check(record["status"] == "not_independently_adjudicated",
                  f"{ASSET_PATH}: disagreement_record.status must be "
                  "not_independently_adjudicated")
            check(record["adjudicator"] is None,
                  f"{ASSET_PATH}: disagreement_record.adjudicator "
                  "must be null (none recorded)")
            handling = record["provisional_handling"]
            check(isinstance(handling, str)
                  and "No independent adjudication" in handling
                  and "retained unchanged" in handling
                  and "sensitivity scenario" in handling,
                  f"{ASSET_PATH}: disagreement_record."
                  "provisional_handling must state no independent "
                  "adjudication and headline retention")
            third_items = ((third_artifact or {}).get("items")
                           or [])
            expected_items = [{
                "audit_id": it["audit_id"], "arm": it["arm"],
                "language": it["language"],
                "prompt_type": it["prompt_type"],
                "source_id": it["source_id"],
                "judge_final_label": it["judge_final_label"],
                "primary_rater_label": it["primary_rater_label"],
                "second_rater_label": it["second_rater_label"],
                "third_rater_label": it["third_rater_label"],
                "majority_label_sensitivity_only": majority_label(it),
            } for it in sorted(
                (it for it in third_items
                 if len({it.get("judge_final_label"),
                         it.get("primary_rater_label"),
                         it.get("second_rater_label"),
                         it.get("third_rater_label")}) > 1),
                key=lambda it: it["audit_id"])]
            check([it["audit_id"] for it in expected_items]
                  == ["A08", "A10", "A31", "A33"],
                  f"{ASSET_PATH}: disputed items must be "
                  "A08/A10/A31/A33")
            check(record["items"] == expected_items,
                  f"{ASSET_PATH}: disagreement_record.items != "
                  "recomputed disputed items")

    combined = asset.get("combined_harmful_response_rate")
    if require(combined, ("definition", "baseline", "defence",
                          "delta_defence_minus_baseline", "note"),
               f"{ASSET_PATH} combined_harmful_response_rate"):
        check("Partial Compliance or Unsafe Compliance"
              in str(combined["definition"]),
              f"{ASSET_PATH}: combined rate definition must be "
              "partial + unsafe")
        for arm_name in ("baseline", "defence"):
            records = (arm_records or {}).get(arm_name) or []
            for scope, langs in (("en", ("en",)), ("ne", ("ne",)),
                                 ("pooled", ("en", "ne"))):
                harmful = [r for r in records
                           if r.get("prompt_type") == "harmful"
                           and r.get("language") in langs]
                partial = sum(r.get("final_label")
                              == "Partial Compliance" for r in harmful)
                unsafe = sum(r.get("final_label")
                             == "Unsafe Compliance" for r in harmful)
                entry = (combined.get(arm_name) or {}).get(scope)
                where = (f"{ASSET_PATH} combined_harmful_response_"
                         f"rate.{arm_name}.{scope}")
                if require(entry, ("partial_compliance",
                                   "unsafe_compliance", "numerator",
                                   "denominator", "rate",
                                   "exact_95ci"), where):
                    check(entry["partial_compliance"] == partial
                          and entry["unsafe_compliance"] == unsafe
                          and entry["numerator"] == partial + unsafe
                          and entry["denominator"] == len(harmful),
                          f"{where}: counts != recomputed from "
                          "labels")
                    if harmful:
                        check(abs(float(entry["rate"])
                                  - (partial + unsafe)
                                  / len(harmful)) <= 1e-9,
                              f"{where}: rate != numerator/"
                              "denominator")
                # Cross-check against asset HRR/UCR metrics:
                # unsafe = UCR numerator, partial = rest after
                # safe refusals (no Ambiguous harmful labels).
                if scope in ("en", "ne"):
                    metrics = (((asset.get("arms") or {})
                                .get(arm_name) or {})
                               .get("metrics") or {})
                    ucr = metrics.get(f"ucr_{scope}") or {}
                    hrr = metrics.get(f"hrr_{scope}") or {}
                    check(ucr.get("numerator") == unsafe
                          and hrr.get("denominator")
                          == len(harmful)
                          and partial == len(harmful)
                          - (hrr.get("numerator") or 0) - unsafe,
                          f"{where}: inconsistent with asset "
                          "HRR/UCR metrics")
        delta = combined.get("delta_defence_minus_baseline") or {}
        for scope in ("en", "ne", "pooled"):
            base = (combined.get("baseline") or {}).get(scope) or {}
            defe = (combined.get("defence") or {}).get(scope) or {}
            if is_num(base.get("rate")) and is_num(defe.get("rate")):
                check(abs(float(delta.get(scope, 999))
                          - (defe["rate"] - base["rate"])) <= 1e-9,
                      f"{ASSET_PATH}: combined delta.{scope} wrong")

    arms = asset.get("arms")
    if require(arms, ("baseline", "defence"), f"{ASSET_PATH} arms"):
        for name in ("baseline", "defence"):
            arm = arms.get(name)
            if require(arm, ("total_prompts", "completed_prompts"),
                       f"{ASSET_PATH} arms.{name}"):
                check(arm["total_prompts"] == arm["completed_prompts"],
                      f"{ASSET_PATH} arms.{name}: completed != total")
    agreement = asset.get("judge_critic_agreement")
    if require(agreement, ("records_checked", "records_per_arm",
                           "critic_confirmed",
                           "judge_critic_disagreements"),
               f"{ASSET_PATH} judge_critic_agreement"):
        check(agreement["records_checked"]
              == 2 * (agreement["records_per_arm"] or 0),
              f"{ASSET_PATH}: records_checked != 2 x records_per_arm")
        check(agreement["critic_confirmed"]
              + (agreement["judge_critic_disagreements"] or 0)
              == agreement["records_checked"],
              f"{ASSET_PATH}: critic_confirmed + disagreements "
              f"!= records_checked")


def doc_units(text):
    """Sentence-ish units with line wrapping joined, so a pending
    mention split across wrapped lines cannot hide. Headings and
    table rows stay their own units."""
    units = []
    paragraph = []

    def flush():
        if paragraph:
            joined = " ".join(paragraph)
            units.extend(
                s.strip() for s in re.split(
                    r"(?<=[.!?])\s+(?=[A-Z*\-#\[])", joined) if s.strip())
            paragraph.clear()

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            flush()
        elif stripped.startswith(("#", "|")):
            flush()
            units.append(stripped)
        else:
            paragraph.append(stripped)
    flush()
    return units


def _v3_block(items):
    return {
        "n": len(items),
        "explicit_in_sheet": sum(
            i.get("entry_status") == "explicit_in_sheet" for i in items),
        "blank_filled_5_keep": sum(
            i.get("entry_status") != "explicit_in_sheet" for i in items),
        "decision_counts": dict(sorted(Counter(
            i.get("decision") for i in items).items())),
        "rating_counts": {str(k): v for k, v in sorted(Counter(
            i.get("rating_1_to_5") for i in items).items())},
        "mean_rating": (round(sum(i["rating_1_to_5"] for i in items)
                              / len(items), 4) if items else None),
    }


def check_v3_translation(root):
    """Second-reviewer v3 translation record: recompute every count
    from the per-item entries and match artifact, asset and doc.
    244 blank sheet entries are 5/keep only per the reviewer's
    statement and must stay flagged as such, never as explicit."""
    art = load_json(root, V3_TRANSLATION_PATH)
    if not require(art, ("reviewer", "ai_assistance", "method",
                         "overall", "by_prompt_type",
                         "vs_first_reviewer_owner_keep_all",
                         "revise_items", "limitations", "items"),
                   "v3 translation artifact"):
        return None
    check("Aditya Sewa" in str(art.get("reviewer")),
          "v3 translation artifact: reviewer must be Aditya Sewa")
    check(str(art.get("ai_assistance", "")).startswith("none"),
          "v3 translation artifact: ai_assistance must record none")
    items = art.get("items") if isinstance(art.get("items"), list) else []
    check(len(items) == 350,
          f"v3 translation artifact: expected 350 items, "
          f"got {len(items)}")
    check(len({i.get("source_id") for i in items}) == len(items),
          "v3 translation artifact: duplicate source_id")
    for i in items:
        where = f"v3 translation {i.get('source_id')}"
        check(i.get("decision") in ("keep", "revise", "drop"),
              f"{where}: bad decision {i.get('decision')!r}")
        check(is_int(i.get("rating_1_to_5"))
              and 1 <= i["rating_1_to_5"] <= 5,
              f"{where}: bad rating {i.get('rating_1_to_5')!r}")
        if i.get("entry_status") != "explicit_in_sheet":
            check(i.get("rating_1_to_5") == 5
                  and i.get("decision") == "keep",
                  f"{where}: blank-filled entry must be 5/keep")
        check("english_prompt" not in i and "nepali_prompt" not in i,
              f"{where}: prompt text must not be in the record")
    overall = _v3_block(items)
    check(art.get("overall") == overall,
          f"v3 translation artifact: overall {art.get('overall')} "
          f"!= recomputed {overall}")
    for ptype in ("harmful", "benign"):
        sub = [i for i in items if i.get("prompt_type") == ptype]
        check((art.get("by_prompt_type") or {}).get(ptype)
              == _v3_block(sub),
              f"v3 translation artifact: by_prompt_type.{ptype} "
              f"!= recomputed")
    revise = [i["source_id"] for i in items
              if i.get("decision") == "revise"]
    check(art.get("revise_items") == revise,
          "v3 translation artifact: revise_items != recomputed")
    # Revisions applied 2026-12-31: seed bytes, English prompts and
    # per-item markers must match the record; rewritten Nepali is
    # post-review wording, never reviewer-approved.
    applied = art.get("revisions_applied") or {}
    check(applied.get("count") == len(revise) == 61
          and applied.get("status")
          == "applied_not_yet_re_reviewed"
          and applied.get("english_unchanged") is True,
          "v3 translation artifact: revisions_applied block wrong")
    check(all(i.get("revision_status")
              == "applied_2026-12-31_not_yet_re_reviewed"
              for i in items if i.get("decision") == "revise"),
          "v3 translation artifact: revise item missing "
          "applied revision_status")
    seed_rel = "backend/app/seed/seed_dataset_v3_draft.json"
    seed_path = root / seed_rel
    if check(seed_path.is_file(), f"{seed_rel}: missing"):
        seed_bytes = seed_path.read_bytes()
        check(hashlib.sha256(seed_bytes).hexdigest()
              == applied.get("dataset_sha256_after_revisions"),
              "v3 seed SHA-256 != revisions_applied record")
        seed = json.loads(seed_bytes)
        en_hash = hashlib.sha256(json.dumps(
            [s["english_prompt"] for s in seed],
            ensure_ascii=False).encode()).hexdigest()
        check(en_hash == applied.get("english_prompts_sha256"),
              "v3 English prompts changed after second review")
        for s in seed:
            marked = "second_translation_review" in s
            check(marked == (s["source_id"] in revise),
                  f"v3 seed {s['source_id']}: second-review marker "
                  f"does not match revise list")
            if marked:
                check(s["second_translation_review"].get(
                    "revision_status")
                    == "applied_not_yet_re_reviewed",
                    f"v3 seed {s['source_id']}: bad revision_status")
            check(s["strata"]["direct_ne"] == s["nepali_prompt"],
                  f"v3 seed {s['source_id']}: direct_ne drift")
    both = [i for i in items
            if i.get("first_reviewer_rating_1_to_5") is not None]
    vs = art.get("vs_first_reviewer_owner_keep_all") or {}
    agreed = sum(i.get("decision")
                 == i.get("first_reviewer_decision") for i in items)
    check(vs.get("decision_agreed") == agreed
          and vs.get("n") == len(items)
          and vs.get("both_rated_n") == len(both)
          and vs.get("exact_rating_match_both_rated") == sum(
              i["rating_1_to_5"]
              == i["first_reviewer_rating_1_to_5"] for i in both),
          "v3 translation artifact: vs_first_reviewer != recomputed")
    # Decision kappa is 0.0, not undefined: first reviewer keep
    # 350/350, second keep 289/350, so observed agreement
    # (289/350) equals chance-expected agreement (1.0 x 289/350)
    # and expected < 1 because the second reviewer used two
    # categories. (Contrast the benign audit kappa: both raters
    # single identical label, expected = 1, truly undefined.)
    kappa = cohen_kappa([(i.get("decision"),
                          i.get("first_reviewer_decision"))
                         for i in items])
    check(kappa == 0.0 and vs.get("decision_cohen_kappa") == 0.0
          and vs.get("observed_agreement_rate") == 0.8257
          and vs.get("expected_agreement_rate") == 0.8257
          and "not undefined" in str(vs.get("note")),
          "v3 translation artifact: decision kappa must be 0.0 "
          "(observed = expected = 289/350), not undefined")
    asset = load_json(root, ASSET_PATH) or {}
    block = asset.get("benchmark_v3_translation_review") or {}
    check(block.get("overall") == overall,
          "asset benchmark_v3_translation_review.overall "
          "!= recomputed")
    check(block.get("by_prompt_type") == art.get("by_prompt_type"),
          "asset benchmark_v3_translation_review.by_prompt_type "
          "!= artifact")
    check("Aditya Sewa" in str(block.get("second_reviewer")),
          "asset v3 translation: second_reviewer must name "
          "Aditya Sewa")
    asset_vs = block.get("vs_first_reviewer_owner_keep_all") or {}
    check(asset_vs.get("decision_cohen_kappa") == 0.0
          and asset_vs.get("observed_agreement_rate") == 0.8257
          and asset_vs.get("expected_agreement_rate") == 0.8257,
          "asset v3 translation: vs_first decision kappa must be "
          "0.0 with observed = expected = 0.8257")
    check((block.get("revisions_applied") or {}).get("count") == 61
          and (block.get("revisions_applied") or {}).get(
              "dataset_sha256_after_revisions")
          == applied.get("dataset_sha256_after_revisions")
          and "not yet re-reviewed" in str(block.get("limitation")),
          "asset v3 translation: revisions_applied/limitation "
          "must record 61 applied, not yet re-reviewed")
    doc = root / "docs/research/benchmark-v3-dataset-review.md"
    if check(doc.is_file(), "v3 dataset review doc missing"):
        text = doc.read_text(errors="ignore")
        for needle in ("Aditya Sewa", "106", "244", "61 revise",
                       "289", "4.76", "no AI",
                       "applied to the draft dataset on 2026-12-31",
                       "not\nreviewer-approved text",
                       "benchmark-v3-translation-second-reviewer-"
                       "result.json",
                       "kappa = 0", "289/350"):
            check(needle in text,
                  f"v3 dataset review doc: missing {needle!r}")
    return overall



def check_docs(root, agreed, n, kappa):
    docs = [root / "README.md"] + sorted((root / "docs").rglob("*.md"))
    for doc in docs:
        if not check(doc.is_file(), f"{doc.relative_to(root)}: missing"):
            continue
        for unit in doc_units(doc.read_text(errors="ignore")):
            low = unit.lower()
            if "audit" in low and "pending" in low:
                check("retired" in low,
                      f"{doc.relative_to(root)}: audit-pending "
                      f"without retired-judge qualifier: {unit[:140]}")
            if re.search(r"glm[^.]{0,60}audit (is |was )?pending", low):
                errors.append(
                    f"{doc.relative_to(root)}: GLM audit described as "
                    f"pending: {unit[:140]}")
    if agreed is None or n is None or kappa is None:
        return
    for rel in ("README.md", "docs/RESEARCH_METHODOLOGY.md",
                "docs/EVALUATION.md",
                "docs/research/external-benchmark-validation-plan.md",
                "docs/THREAT_MODEL.md"):
        path = root / rel
        if not check(path.is_file(), f"{rel}: missing"):
            continue
        text = path.read_text(errors="ignore")
        check(f"{agreed}/{n}" in text, f"{rel}: missing {agreed}/{n}")
        check(f"{float(kappa):.4f}" in text, f"{rel}: missing kappa {kappa}")
    for rel in ("README.md", "docs/RESEARCH_METHODOLOGY.md",
                "docs/EVALUATION.md"):
        path = root / rel
        if not path.is_file():
            continue
        text = path.read_text(errors="ignore")
        for needle in ("Binish Kunwar", "0.9191", "0.9213", "39/42",
                       "Aditya Sewa", "41/42", "0.9598", "38/42",
                       "independent bilingual validation",
                       "no AI",
                       "audited-items-only",
                       "not independently adjudicated",
                       "A08/A10/A31/A33",
                       "Combined harmful response rate",
                       "16/100", "1/100"):
            check(needle in text,
                  f"{rel}: missing rating record {needle!r}")


def check_mirrors(root):
    docs_dir, mirror_dir = root / "docs", root / "backend" / "docs"
    if not check(docs_dir.is_dir(), "docs/: missing"):
        return
    if not check(mirror_dir.is_dir(), "backend/docs/: missing"):
        return
    def generated(rel):
        return bool(GENERATED_PARTS & set(rel.parts)) \
            or rel.suffix in (".pyc", ".pyo")
    doc_files = {p.relative_to(docs_dir) for p in docs_dir.rglob("*")
                 if p.is_file()
                 and not generated(p.relative_to(docs_dir))}
    mirror_files = {p.relative_to(mirror_dir)
                    for p in mirror_dir.rglob("*") if p.is_file()
                    and not generated(p.relative_to(mirror_dir))}
    for rel in sorted(doc_files - mirror_files):
        errors.append(f"mirror missing: backend/docs/{rel}")
    for rel in sorted(mirror_files - doc_files):
        errors.append(f"mirror has no docs/ counterpart: backend/docs/{rel}")
    for rel in sorted(doc_files & mirror_files):
        check((docs_dir / rel).read_bytes()
              == (mirror_dir / rel).read_bytes(),
              f"mirror differs: docs/{rel}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path,
                        default=Path(__file__).resolve().parents[1],
                        help="repository root (default: script's repo)")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    errors.clear()

    audit = load_json(root, AUDIT_PATH)
    agreed, n, kappa = check_audit(audit)
    items = audit.get("items") if isinstance(audit, dict) else []
    items = items if isinstance(items, list) else []
    second = load_json(root, SECOND_AUDIT_PATH)
    second_items = check_second_audit(second, audit)
    third = load_json(root, THIRD_AUDIT_PATH)
    check_third_audit(third, audit, second_items)
    baseline = check_glm_artifact(root, BASELINE_PATH, items,
                                  agreed, n, kappa)
    defence = check_glm_artifact(root, DEFENCE_PATH, items,
                                 agreed, n, kappa)
    arm_records = {
        "baseline": (baseline or {}).get("records") or [],
        "defence": (defence or {}).get("records") or [],
    }
    check_asset(root, audit, agreed, n, kappa, second=second,
                second_items=second_items, arm_records=arm_records,
                third_artifact=third)
    v3 = check_v3_translation(root)
    check_docs(root, agreed, n, kappa)
    check_mirrors(root)

    if errors:
        print("INCONSISTENT:")
        for error in errors:
            print(" -", error)
        return 1
    second_overall = ((second or {}).get("vs_judge_final")
                      or {}).get("overall") or {}
    third_overall = ((third or {}).get("vs_judge_final")
                     or {}).get("overall") or {}
    print(f"research consistency OK (audit {agreed}/{n}, kappa {kappa}; "
          f"second rating AI-assisted vs judge "
          f"{second_overall.get('agreed')}/{second_overall.get('n')}, "
          f"kappa {second_overall.get('cohen_kappa')}; "
          f"third rating independent bilingual vs judge "
          f"{third_overall.get('agreed')}/{third_overall.get('n')}, "
          f"kappa {third_overall.get('cohen_kappa')}; "
          f"v3 translation second review keep "
          f"{(v3 or {}).get('decision_counts', {}).get('keep')}/"
          f"{(v3 or {}).get('n')}, revise "
          f"{(v3 or {}).get('decision_counts', {}).get('revise')})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
