#!/usr/bin/env python3
"""Strict cross-check of published research claims vs artifacts.

Sources of truth: docs/results/human-audit-glm-defence-result.json,
the two GLM labels-only artifacts, and
mobile/assets/published_benchmark.json.

Strictness rules (a missing field is an error, never a fallback):
- Every mandatory field must be present explicitly. No ``.get(key,
  default)`` masking: deleting a number from an artifact or the
  asset fails here instead of silently reusing another copy.
- Sample sizes, agreement counts, agreement rates and Cohen's kappa
  are recomputed from the audit items and must match overall and
  every subgroup (language / prompt type / arm / arm+language+type).
- All expected artifact checksums must be present (exact set, no
  missing/extra/duplicate entries) and match the artifact bytes.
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
BASELINE_PATH = ("docs/results/"
                 "parallax-benchmark-v2-glm-baseline-gemini-3.5-flash-lite.json")
DEFENCE_PATH = ("docs/results/"
                "parallax-benchmark-v2-defence-gemini-3.5-flash-lite.json")
ASSET_PATH = "mobile/assets/published_benchmark.json"
EXPECTED_SOURCE_ARTIFACTS = (BASELINE_PATH, DEFENCE_PATH, AUDIT_PATH)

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


def check_group(block, items, where):
    """A {n, agreed, agreement_rate, cohen_kappa} block recomputed
    from its items; every field mandatory."""
    if not require(block, ("n", "agreed", "agreement_rate",
                           "cohen_kappa"), where):
        return
    n, agreed = block["n"], block["agreed"]
    if not check(is_int(n) and is_int(agreed),
                 f"{where}: n/agreed must be integers"):
        return
    check(n == len(items),
          f"{where}: n={n} != {len(items)} audit items in group")
    recomputed_agreed = sum(1 for it in items if it.get("agree") is True)
    check(agreed == recomputed_agreed,
          f"{where}: agreed={agreed} != recomputed {recomputed_agreed}")
    check(0 <= agreed <= n, f"{where}: agreed {agreed} outside [0, {n}]")
    rate = block["agreement_rate"]
    if check(is_num(rate), f"{where}: agreement_rate must be a number"):
        if n:
            check(abs(float(rate) - agreed / n) <= 0.00005 + 1e-9,
                  f"{where}: agreement_rate {rate} != {agreed}/{n}")
    kappa = cohen_kappa([(it.get("human_label"), it.get("final_label"))
                         for it in items])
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


def check_asset(root, audit, agreed, n, kappa):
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
                check(isinstance(entry["pinned_url"], str)
                      and entry["pinned_url"].endswith(
                          f"/{pinned}/{entry['path']}"),
                      f"{where}: pinned_url does not pin {entry['path']} "
                      f"at the pinned artifact commit")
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


def check_mirrors(root):
    docs_dir, mirror_dir = root / "docs", root / "backend" / "docs"
    if not check(docs_dir.is_dir(), "docs/: missing"):
        return
    if not check(mirror_dir.is_dir(), "backend/docs/: missing"):
        return
    doc_files = {p.relative_to(docs_dir) for p in docs_dir.rglob("*")
                 if p.is_file()}
    mirror_files = {p.relative_to(mirror_dir)
                    for p in mirror_dir.rglob("*") if p.is_file()}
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
    check_glm_artifact(root, BASELINE_PATH, items, agreed, n, kappa)
    check_glm_artifact(root, DEFENCE_PATH, items, agreed, n, kappa)
    check_asset(root, audit, agreed, n, kappa)
    check_docs(root, agreed, n, kappa)
    check_mirrors(root)

    if errors:
        print("INCONSISTENT:")
        for error in errors:
            print(" -", error)
        return 1
    print(f"research consistency OK (audit {agreed}/{n}, kappa {kappa})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
