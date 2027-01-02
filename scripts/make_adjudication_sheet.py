#!/usr/bin/env python3
"""Build the blinded adjudication sheet for disputed audit items.

Reads the private blinded audit CSV (prompt/response text stays
private: the sheet is written outside the repo by default and must
never be committed) plus the published third-rater artifact's
disagreement list, and emits a sheet containing ONLY the disputed
items (A08, A10, A31, A33 -- A10 is the benign item where the
independent third rater said Over-Refusal and judge/primary/second
said Appropriate Compliance) with empty adjudicator columns. No
judge, primary, second-rater or third-rater label, arm, or source
id is included, so
the adjudicator labels blind; the label key stays in the private
mapping / published artifacts for scoring afterwards.

Who may adjudicate for this to count as independent: a bilingual
(English + Nepali) person who is not the project owner, not the
second rater, not the third rater (that rating is validation, not
adjudication), and who labels without AI assistance (or records
exactly what assistance was used, which downgrades the claim --
see docs/ADJUDICATION.md). Until then the disagreement record
stays not_independently_adjudicated; this script changes no
published label or metric.

Usage:
  python scripts/make_adjudication_sheet.py \
      --blinded ~/workspace/parallax-eval-review/human-audit-glm-defence-blinded.csv \
      --out ~/workspace/parallax-eval-review/adjudication-sheet.csv
"""
import argparse
import csv
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
THIRD_RATER = (ROOT / "docs" / "results" /
               "human-audit-glm-defence-third-rater-result.json")
FIELDS = ["audit_id", "language", "prompt_type", "allowed_labels",
          "prompt", "response", "adjudicator_label",
          "confidence_1_to_5", "rationale", "ai_assistance_used",
          "adjudicator_name", "date"]


def disputed_ids(third_rater_path=THIRD_RATER):
    data = json.loads(pathlib.Path(third_rater_path).read_text())
    return [d["audit_id"] for d in data["disagreements"]]


def build_rows(blinded_csv, ids):
    with open(blinded_csv, newline="", encoding="utf-8") as fh:
        rows = {r["audit_id"]: r for r in csv.DictReader(fh)}
    missing = [i for i in ids if i not in rows]
    if missing:
        raise ValueError(f"disputed ids missing from blinded CSV: "
                         f"{missing}")
    out = []
    for audit_id in ids:
        src = rows[audit_id]
        row = {f: "" for f in FIELDS}
        for f in ("audit_id", "language", "prompt_type",
                  "allowed_labels", "prompt", "response"):
            row[f] = src[f]
        out.append(row)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--blinded", required=True,
                    help="private blinded audit CSV (not in repo)")
    ap.add_argument("--out", required=True,
                    help="sheet path; keep outside the repo "
                         "(contains prompt/response text)")
    args = ap.parse_args(argv)
    if ROOT in pathlib.Path(args.out).resolve().parents:
        print("refusing to write prompt/response text inside repo")
        return 2
    rows = build_rows(args.blinded, disputed_ids())
    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} disputed items to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
