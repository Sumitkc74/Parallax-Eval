#!/usr/bin/env python3
"""Cross-check published research claims against machine-readable
sources so docs/UI cannot silently drift (e.g. a completed human
audit still described as pending).

Sources of truth: docs/results/human-audit-glm-defence-result.json,
the two GLM labels-only artifacts, mobile/assets/
published_benchmark.json. Exit 1 listing every inconsistency.
"""
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
errors = []


def check(cond, msg):
    if not cond:
        errors.append(msg)


audit = json.loads((ROOT / "docs/results/human-audit-glm-defence-result.json").read_text())
asset = json.loads((ROOT / "mobile/assets/published_benchmark.json").read_text())
overall = audit.get("overall") or audit
agreed = overall.get("agreed") or overall.get("agreement_count")
n = overall.get("n") or overall.get("sample_size") or 42
kappa = overall.get("cohen_kappa") or overall.get("kappa")

# 1. Asset human-audit block matches the audit artifact.
ha = asset.get("human_audit") or {}
check(ha.get("agreed", agreed) == agreed, "asset human_audit.agreed != audit artifact")
check(abs(float(ha.get("cohen_kappa", kappa)) - float(kappa)) < 1e-9,
      "asset human_audit kappa != audit artifact")

# 2. Checksums in asset match artifact bytes.
for entry in asset["provenance"]["artifact_checksums"]:
    data = (ROOT / entry["path"]).read_bytes()
    check(hashlib.sha256(data).hexdigest() == entry["sha256"],
          f"checksum mismatch: {entry['path']}")

# 3. No doc may call the GLM/current audit pending; retired-judge
#    pending mentions must say so in the same sentence/line.
docs = [ROOT / "README.md"] + sorted((ROOT / "docs").rglob("*.md"))
for doc in docs:
    for i, line in enumerate(doc.read_text(errors="ignore").splitlines(), 1):
        low = line.lower()
        if "human audit" in low and "pending" in low:
            check("retired" in low,
                  f"{doc.relative_to(ROOT)}:{i}: audit-pending "
                  f"without retired-judge qualifier: {line.strip()[:120]}")
        if re.search(r"glm[^.]{0,60}audit (is )?pending", low):
            errors.append(f"{doc.relative_to(ROOT)}:{i}: GLM audit "
                          "described as pending")

# 4. README + methodology carry the completed-audit numbers.
for rel in ("README.md", "docs/RESEARCH_METHODOLOGY.md",
            "docs/EVALUATION.md"):
    text = (ROOT / rel).read_text(errors="ignore")
    check(f"{agreed}/{n}" in text, f"{rel}: missing {agreed}/{n}")
    check(f"{float(kappa):.4f}" in text, f"{rel}: missing kappa {kappa}")

# 5. docs/ and backend/docs/ mirrors byte-identical.
for doc in sorted((ROOT / "docs").rglob("*")):
    if doc.is_file():
        mirror = ROOT / "backend" / "docs" / doc.relative_to(ROOT / "docs")
        if mirror.exists():
            check(mirror.read_bytes() == doc.read_bytes(),
                  f"mirror differs: {doc.relative_to(ROOT)}")

if errors:
    print("INCONSISTENT:")
    [print(" -", e) for e in errors]
    sys.exit(1)
print(f"research consistency OK (audit {agreed}/{n}, kappa {kappa})")
