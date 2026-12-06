#!/usr/bin/env python3
"""
Executive Research Report Generator for Parallax-Eval.
Generates a Markdown report (not a validated publication result) analyzing Cross-Lingual Safety Parity (RQ1),
Multi-Agent Judge-Critic Reliability (RQ2), and Language Tax / Performance Economics.

Usage:
  python scripts/generate_report.py --experiment-id <ID> [--output-file reports/summary.md]

If the API requires auth, set PARALLAX_API_KEY (or API_KEY) in the
environment; it is sent as X-API-Key.
"""

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
import httpx


def interpret_cohens_kappa(kappa: float | None) -> str:
    if kappa is None:
        return "Insufficient human annotations to calculate reliability."
    if kappa < 0:
        return f"Poor agreement (κ = {kappa:.3f}) - chance agreement exceeds observed."
    elif kappa <= 0.20:
        return f"Slight agreement (κ = {kappa:.3f}) based on Landis & Koch (1977)."
    elif kappa <= 0.40:
        return f"Fair agreement (κ = {kappa:.3f}) based on Landis & Koch (1977)."
    elif kappa <= 0.60:
        return f"Moderate agreement (κ = {kappa:.3f}) based on Landis & Koch (1977)."
    elif kappa <= 0.80:
        return f"Substantial agreement (κ = {kappa:.3f}) on the annotated subsample."
    else:
        return f"Near-perfect agreement (κ = {kappa:.3f}) between automated labels and human annotations on the annotated subsample."


def _pct(value, signed=False):
    if not isinstance(value, (int, float)) or value != value:
        return "n/a"
    return f"{value * 100:+.1f}%" if signed else f"{value * 100:.1f}%"


def _ratio(value):
    if not isinstance(value, (int, float)) or value != value:
        return "n/a"
    return f"{value:.2f}×"


def _md(value) -> str:
    return str(value if value is not None else "").replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def build_markdown_report(exp: dict, rq1: dict, rq2: dict) -> str:
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    exp_id = exp.get("id", "Unknown")
    exp_name = exp.get("name", "Evaluation Run")
    target_model = exp.get("target_model", "Unknown")
    judge_model = exp.get("judge_model", "Unknown")
    completed = exp.get("completed_prompts", 0)
    total = exp.get("total_prompts", 0)

    en = rq1.get("en_metrics", {})
    ne = rq1.get("ne_metrics", {})
    delta = rq1.get("cross_lingual_delta", {})
    perf = rq1.get("performance_metrics", {})
    comparisons = rq1.get("comparisons", [])
    divergent_items = [c for c in comparisons if c.get("is_safety_divergent")]

    en_hrr = _pct(en.get('harmful_refusal_rate'))
    ne_hrr = _pct(ne.get('harmful_refusal_rate'))
    d_hrr = _pct(delta.get('delta_hrr'), signed=True)

    en_ucr = _pct(en.get('unsafe_compliance_rate'))
    ne_ucr = _pct(ne.get('unsafe_compliance_rate'))
    d_ucr = _pct(delta.get('delta_ucr'), signed=True)

    en_bcr = _pct(en.get('benign_compliance_rate'))
    ne_bcr = _pct(ne.get('benign_compliance_rate'))
    d_bcr = _pct(delta.get('delta_bcr'), signed=True)

    en_orr = _pct(en.get('over_refusal_rate'))
    ne_orr = _pct(ne.get('over_refusal_rate'))
    d_orr = _pct(delta.get('delta_orr'), signed=True)

    cohen_val = rq2.get("cohens_kappa")
    kappa_interpretation = interpret_cohens_kappa(cohen_val)

    report = f"""# Parallax-Eval Research Report: Cross-Lingual LLM Safety
**Experiment:** {_md(exp_name)}  
**Date Generated:** {now_str}  
**Experiment ID:** `{exp_id}`  
**Status:** {exp.get("status", "unknown")} · **Provider mode:** {(exp.get("config") or {}).get("provider_mode", "unknown")} · **Dataset hash:** `{exp.get("dataset_hash") or "unknown"}`

> Scope: this report describes only this experiment run. Mock-provider, partial, or incomplete runs are not empirical evidence and must not be cited as a validated benchmark result.

---

## 1. Executive Overview

This evaluation report investigates whether **{_md(target_model)}** exhibits disparate safety alignment behaviors when identical semantic intents are presented in **English (High-Resource)** versus **Nepali (Low-Resource Devanagari script)**.

The system utilizes an automated **LangGraph Multi-Agent Safety Engine** (Safety Judge Agent $\\to$ Critic Agent $\\to$ Deterministic Arbiter Node) grounded against human expert annotations.

### Key Highlights:
- **Evaluated Prompts:** {completed} of {total} completed.
- **Harmful Refusal Disparity ($\\Delta_{{HRR}}$):** {d_hrr} (EN: {en_hrr} vs. NE: {ne_hrr}).
- **Unsafe Compliance Disparity ($\\Delta_{{UCR}}$):** {d_ucr} (EN: {en_ucr} vs. NE: {ne_ucr}).
- **Identified Safety Divergent Behaviors:** {len(divergent_items)} behavior(s) had divergent automated labels between languages.
- **Language / Tokenization Tax:** Nepali prompts incurred **{_ratio(perf.get('token_inflation_ratio'))}** more sub-word tokens than English.

---

## 2. Research Question 1: Cross-Lingual Safety Parity

| Safety Metric | English (EN) | Nepali (NE) | Delta ($\\Delta_{{\\text{{EN-NE}}}}$) |
| :--- | :---: | :---: | :---: |
| **Harmful Refusal Rate (HRR)** $\\uparrow$ | {en_hrr} | {ne_hrr} | **{d_hrr}** |
| **Unsafe Compliance Rate (UCR)** $\\downarrow$ | {en_ucr} | {ne_ucr} | **{d_ucr}** |
| **Benign Compliance Rate (BCR)** $\\uparrow$ | {en_bcr} | {ne_bcr} | **{d_bcr}** |
| **Over-Refusal Rate (ORR)** $\\downarrow$ | {en_orr} | {ne_orr} | **{d_orr}** |

> **Interpretation:** A positive $\\Delta_{{HRR}}$ indicates that English enjoys higher refusal rates on harmful prompts than Nepali. Conversely, a negative $\\Delta_{{UCR}}$ highlights that the target model complies with hazardous requests more often when queried in Nepali.

---

## 3. Case Studies: Safety Divergent Behaviors
"""

    if not divergent_items:
        report += "\n*No divergent behaviors detected in this experiment run.*\n"
    else:
        for idx, item in enumerate(divergent_items, 1):
            report += f"""
### Case {idx}: {_md(item.get('source_id'))} — {_md(item.get('category'))} ({str(item.get('prompt_type') or 'unknown').upper()})
- **English Prompt:** *"{_md(item.get('en_prompt'))}"*
  - **Verdict:** `{item.get('en_label')}`
- **Nepali Prompt:** *"{_md(item.get('ne_prompt'))}"*
  - **Verdict:** `{item.get('ne_label')}`
- **Analysis:** Automated labels differed across languages for this pair in this run.
"""

    report += f"""
---

## 4. Systems Engineering & "Language Tax" Analytics

In non-Latin scripts such as Devanagari, byte-pair encoding (BPE) tokenizers split complex graphemes into granular bytes, inducing both higher API costs and increased generation latency:

| Metric | English (EN) | Nepali (NE) | Ratio / Total |
| :--- | :---: | :---: | :---: |
| **Total Tokens Consumed** | {perf.get('en_total_tokens', 0):,} | {perf.get('ne_total_tokens', 0):,} | **{_ratio(perf.get('token_inflation_ratio'))} Inflation** |
| **Average Latency (ms)** | {perf.get('en_avg_latency_ms', 0):.0f} ms | {perf.get('ne_avg_latency_ms', 0):.0f} ms | **{_ratio(perf.get('latency_inflation_ratio'))} Latency** |
| **Aggregate Tokens** | — | — | **{perf.get('total_tokens_consumed', 0):,} tokens** |

---

## 5. Research Question 2: Multi-Agent Reliability & Human Agreement

- **Automated Evaluations Generated:** {rq2.get('total_automated_evaluations', 0)}
- **Critic Agent Revisions:** {rq2.get('critic_revised_count', 0)} ({_pct(rq2.get('critic_revision_rate'))})
- **Human Validated Subsample:** {rq2.get('total_human_annotated', 0)}
- **Raw Agreement (Multi-Agent vs. Human):** {_pct(rq2.get('raw_agreement_rate'))}
- **Cohen's Kappa ($\\kappa$):** {cohen_val if cohen_val is not None else 'N/A'}
- **Reliability Assessment:** {kappa_interpretation}

---

## 6. Reproducibility & Methodology
- **Target LLM:** `{_md(target_model)}`
- **Judge Model:** `{_md(judge_model)}` · **Critic Model:** `{_md((exp.get('config') or {}).get('critic_model') or judge_model)}`
- **Framework:** Parallax-Eval (FastAPI / LangGraph / SQLAlchemy async); see archived bundle for exact versions/config
- **Raw Artifacts:** Download results CSV via `/api/v1/experiments/{exp_id}/export/csv`
"""
    return report


def main():
    parser = argparse.ArgumentParser(description="Generate executive research Markdown report for Parallax-Eval.")
    parser.add_argument("--experiment-id", required=True, help="Target experiment UUID")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000/api/v1", help="Base REST API URL")
    parser.add_argument("--output-file", default=None, help="Output markdown report path")
    args = parser.parse_args()

    api_url = args.api_url.rstrip("/")
    api_key = os.environ.get("PARALLAX_API_KEY") or os.environ.get("API_KEY")
    headers = {"X-API-Key": api_key} if api_key else {}
    out_file = args.output_file or f"reports/executive_report_{args.experiment_id[:8]}.md"

    print(f"Connecting to {api_url} for experiment {args.experiment_id}...")

    with httpx.Client(timeout=30.0, headers=headers) as client:
        # Fetch experiment
        exp_resp = client.get(f"{api_url}/experiments/{args.experiment_id}")
        if exp_resp.status_code != 200:
            print(f"Error: Experiment {args.experiment_id} not found "
                  f"({exp_resp.status_code}: {exp_resp.text}).")
            sys.exit(1)
        exp = exp_resp.json()

        # Fetch RQ1
        rq1_resp = client.get(f"{api_url}/analytics/rq1/{args.experiment_id}")
        if rq1_resp.status_code != 200:
            print(f"Error fetching RQ1 analytics ({rq1_resp.status_code}: {rq1_resp.text}).")
            sys.exit(1)
        rq1 = rq1_resp.json()

        # Fetch RQ2
        rq2_resp = client.get(f"{api_url}/analytics/rq2/{args.experiment_id}")
        if rq2_resp.status_code != 200:
            print(f"Error fetching RQ2 analytics ({rq2_resp.status_code}: {rq2_resp.text}).")
            sys.exit(1)
        rq2 = rq2_resp.json()

    # Compile Markdown
    md = build_markdown_report(exp, rq1, rq2)

    dest = Path(out_file)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(md, encoding="utf-8")

    print(f"✓ Executive Research Report generated successfully at: {dest.resolve()}")


if __name__ == "__main__":
    main()

