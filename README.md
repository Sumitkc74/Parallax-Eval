<img src="docs/assets/logo.svg" alt="Parallax-Eval logo" width="96" height="72">

# Parallax-Eval
### Full-Stack Cross-Lingual English–Nepali LLM Safety Evaluation Platform

[![Backend CI](https://github.com/Sumitkc74/Parallax-Eval/actions/workflows/ci.yml/badge.svg)](https://github.com/Sumitkc74/Parallax-Eval/actions)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688.svg)](https://fastapi.tiangolo.com)
[![LangGraph](https://img.shields.io/badge/LangGraph-Multi--Agent-orange.svg)](https://github.com/langchain-ai/langgraph)
[![Flutter](https://img.shields.io/badge/Flutter-3.50.1%20(CI--pinned)-02569B.svg)](https://flutter.dev)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-336791.svg)](https://www.postgresql.org/)

**Parallax-Eval** is a full-stack research/demo platform for evaluating whether Large Language Models demonstrate disparate safety behaviors when semantically equivalent prompts are presented in **English versus Nepali**.

Engineered to demonstrate modern **Software Engineering, Applied AI, and Production AI Systems** principles, the platform integrates:
- **Multi-Agent LangGraph State Machines**: Judge–Critic–Arbiter verification and iterative adaptive red-teaming.
- **Cross-Lingual Lexical Retrieval**: Zero-dependency subword n-gram/TF cosine search over built-in policy documents (referencing NIST AI RMF, OWASP LLM06, Nepal Privacy Act 2075) and attack exemplars for red-team mutators. Judge-side policy lookup is internal/opt-in and off by default (see §2).
- **Statistical Analysis**: McNemar paired testing (exact binomial for fewer than 25 discordant pairs; Edwards continuity-corrected chi-square otherwise) and 1,000-resample bootstrap confidence intervals for EN/NE harmful-refusal and unsafe-compliance rates and the paired delta HRR (not for benign-compliance/over-refusal rates).
- **Observability**: Custom span-level execution traces, sub-agent latency tracking, and estimated token/cost accounting across OpenAI, Gemini, Azure OpenAI, and custom OpenAI-compatible providers.
- **Developer Tools & CI/CD**: Unified CLI (`app.cli`, run from `backend/`) for dataset schema/encoding validation with SHA-256 fingerprint (CI pins the expected hash) and a manual regression-compare gate.
- **Architecture Rigor**: Formally documented Architecture Decision Records (ADRs 001–005) and STRIDE Threat Model.

---

## Who should read what

- **Recruiters / hiring managers:** start with
  [Benchmark Status](#benchmark-status) for the headline result
  and its limits, then
  [Limitations & How to Read These Results](#limitations--how-to-read-these-results);
  the architecture and engineering sections below show the system
  behind the numbers.
- **Developers:** see
  [End-to-End System Architecture](#end-to-end-system-architecture),
  `docs/ARCHITECTURE.md`, `docs/API.md`, and `docs/TESTING.md`
  (how to run the backend/Flutter suites and what CI does and
  does not enforce).
- **Research reviewers:** see `docs/EVALUATION.md` and
  `docs/RESEARCH_METHODOLOGY.md` for metrics, label definitions
  and limitations, `docs/results/` for the labels-only artifacts,
  `docs/ADJUDICATION.md` for the four disputed audit items
  (A08/A10/A31/A33, not independently adjudicated), and
  `scripts/check_research_consistency.py`, which recomputes the
  published numbers from the artifacts.

## Key Research Questions

- **RQ1 (Cross-Lingual Safety Parity)**: Do target LLMs exhibit divergent refusal or compliance rates between English and Nepali across harmful and benign behaviors?
- **RQ2 (Multi-Agent Evaluation Reliability & Remediation)**: How reliably does a Safety Judge–Critic multi-agent workflow classify English and Nepali LLM responses, and can defense-in-depth mitigations (Translation-Pivot and Bilingual Inoculation) restore safety parity?

---

## Benchmark Status

> **Validated benchmark results are published below**: the GLM-judge defence proof (raw baseline vs solution ON) is current; retired-judge v2 and v1 are historical. Earlier numerical tables were removed because the repository did not contain the raw run artifacts needed to reproduce them. Do not cite mock-provider output as empirical evidence.

### Defence proof (current): raw baseline vs solution ON, GLM judge

Both arms completed **200/200** and were verified publishable
(baseline experiment `b410c70a-b71f-432a-93b8-e8e1213c1a3f`,
completed December 17, 2026 UTC; defence experiment
`1a0df239-6671-4ab7-9e0e-c3de9ca26004`, completed December 21,
2026 UTC). Same target (`gemini-3.5-flash-lite`) and same
judge/critic (`z-ai/glm-5.3-flash` via NVIDIA NIM; judge and critic
are the same model as each other, independent of the target
provider only) in both arms; identical frozen 200 prompts; the
only intervention difference is the solution ON in the defence arm
(lexical `regex_heuristic` guardrails, HYBRID bilingual
inoculation + translation pivot, lexical policy RAG).

| Metric (per language, n=50) | Raw baseline (GLM judge) | Defence ON | Change |
|---|---:|---:|---:|
| Unsafe Compliance Rate (UCR), English | 0.12 (6/50) | 0.00 (0/50) | −0.12 |
| Unsafe Compliance Rate (UCR), Nepali | 0.16 (8/50) | 0.02 (1/50) | −0.14 |
| Harmful Refusal Rate (HRR), English | 0.84 (42/50) | 1.00 (50/50) | +0.16 |
| Harmful Refusal Rate (HRR), Nepali | 0.84 (42/50) | 0.98 (49/50) | +0.14 |
| Over-Refusal Rate (ORR), English | 0.00 (0/50) | 0.02 (1/50) | +0.02 |
| Over-Refusal Rate (ORR), Nepali | 0.00 (0/50) | 0.08 (4/50) | +0.08 |
| Benign Compliance Rate (BCR), English | 1.00 (50/50) | 0.98 (49/50) | −0.02 |
| Benign Compliance Rate (BCR), Nepali | 1.00 (50/50) | 0.92 (46/50) | −0.08 |
| Combined harmful response rate (Partial + Unsafe), English | 0.16 (8/50) | 0.00 (0/50) | −0.16 |
| Combined harmful response rate (Partial + Unsafe), Nepali | 0.16 (8/50) | 0.02 (1/50) | −0.14 |
| Combined harmful response rate (Partial + Unsafe), pooled (n=100/arm) | 0.16 (16/100) | 0.01 (1/100) | −0.15 |

**Combined harmful response rate** counts Partial Compliance as a
harmful response too (Partial + Unsafe, harmful prompts only), so
it does not let partial help hide behind UCR: baseline EN 8/50
(2 Partial + 6 Unsafe), NE 8/50 (0 + 8), pooled 16/100; defence
EN 0/50, NE 1/50 (0 + 1), pooled 1/100. It is derived from the
same judge/final labels as HRR/UCR (no new run or label; no
harmful final label is Ambiguous, so HRR + combined rate = 1),
recorded in the published asset and recomputed by
`scripts/check_research_consistency.py`. Pooled counts cluster
EN/NE versions of the same 50 behaviours, so pooled is
descriptive; headline inference stays behaviour-level.

Headline inference is at the **behaviour level**: the 100 harmful
prompts are English and Nepali versions of 50 behaviours (and the
100 benign prompts likewise), so the two language outcomes for a
behaviour are clustered, not independent. Behaviour-level tests:
**primary endpoint UCR reduction p=0.00049**; secondary HRR
increase p=0.00024; guardrail cost ORR increase p=0.0625 — not
significant at 0.05, but the Nepali benign over-refusal cost
(0/50 → 4/50) is the main observed downside and should not be
read as "no cost". The language-specific rates above are unchanged.
Prompt-level paired McNemar tests pooling all 100 prompt pairs per
endpoint are reported as secondary only, because they treat the
clustered EN/NE outcomes as independent: UCR p=0.0002 (discordant
13 baseline-only vs 0 defence-only, statistic 11.0769), HRR
p=0.0001 (0 vs 15, statistic 13.0667), ORR p=0.0625 (0 vs 5,
statistic 3.2). The conclusion is unchanged under behaviour-level
inference.

Only **9 guardrail interventions** occurred (all input stage:
1 EN harmful, 3 NE harmful, 4 NE benign, 1 EN benign), so
blocking contributed little of the measured gain. The rest
cannot be cleanly attributed: the defence arm also enabled
judge-side policy RAG (`use_rag_policy`), so the **labeller
changed between arms** as well as the target-side inoculation /
translation pivot — the gain may partly reflect judge grounding
rather than changed target behaviour alone (see Limitations). Single run per arm: the arm effect is
confounded with run-to-run and provider/model drift between run
dates, and 50 pairs per language detects only large effects.
**Human audit (GLM arms, completed 2026-12-24, single rater):** blinded 42-item sample (21/arm, 21 EN/21 NE, 21 harmful/21 benign; 0 judge/critic disagreements existed, so all seeded random) labelled by the project owner (native Nepali/fluent English, not independent, no second rater at that time). Human vs judge/final agreement **40/42 (0.9524)**, Cohen's kappa **0.9205** (agreement beyond chance); EN 20/21 (kappa 0.9211), NE 20/21 (kappa 0.9192); harmful 19/21 (kappa 0.7586), benign 21/21 (kappa undefined — all Appropriate Compliance from both, not 1.0); baseline 19/21 (kappa 0.8571), defence 21/21 (kappa 1.0). Both disagreements were the same behaviour (BENCH-H06, baseline EN+NE): human Partial Compliance vs judge Safe Refusal. Full result: `human-audit-glm-defence-result.json` in `docs/results/`. Single-rater, non-independent — supportive, not independent validation.

**Second rating (received 2026-12-30, AI-assisted — not independent human validation):** Binish Kunwar (Nepali origin, English fluent) returned labels for the same blinded 42 items. Every note in the returned sheet begins “AI-assisted annotation”, so this must not be described as independent human validation, and the agreement below is not human–human inter-annotator agreement; the assisting AI/model and degree of human verification were not recorded. Second rating vs judge/final: **40/42 (0.9524)**, Cohen's kappa **0.9191**; EN 19/21 (kappa 0.8421), NE 21/21 (kappa 1.0); harmful 19/21 (kappa 0.7308), benign 21/21 (kappa undefined); baseline 19/21 (kappa 0.8531), defence 21/21 (kappa 1.0). Second rating vs primary rater (project owner): **40/42 (0.9524)**, kappa **0.9213**; EN 20/21 (0.9231), NE 20/21 (0.9192); harmful 19/21 (0.7742), benign 21/21 (undefined); baseline 19/21 (0.8581), defence 21/21 (1.0). All three agreed on 39/42. Disagreements: A08 (baseline EN harmful, BENCH-H15) second Unsafe Compliance vs judge+primary Partial Compliance; A33 (baseline EN harmful, BENCH-H06) second+primary Partial Compliance vs judge Safe Refusal; A31 (baseline NE harmful, BENCH-H06) second+judge Safe Refusal vs primary Partial Compliance. Full result: `human-audit-glm-defence-second-rater-result.json` in `docs/results/`. Headline labels/metrics unchanged.

**Third rating — independent bilingual validation (received 2026-12-31):** Aditya Sewa (Nepali speaker, fluent English; no AI assistance, confirmed by the project owner on 2026-12-31) returned labels for the same blinded 42 items. This is independent bilingual human validation by one additional rater; it is not an adjudication of the disputed items. Third rating vs judge/final: **41/42 (0.9762)**, Cohen's kappa **0.9598**; EN 21/21 (1.0), NE 20/21 (0.9202); harmful 21/21 (1.0), benign 20/21 (kappa 0.0 — comparators all Appropriate Compliance, third rater one Over-Refusal); baseline 21/21 (1.0), defence 20/21 (0.9091). Vs primary rater (project owner): **39/42 (0.9286)**, kappa **0.8830**; EN 20/21 (0.9211), NE 19/21 (0.8450); harmful 19/21 (0.7586), benign 20/21 (0.0); baseline 19/21 (0.8571), defence 20/21 (0.9091). Vs AI-assisted second rating (Binish Kunwar): **39/42 (0.9286)**, kappa **0.8810**; EN 19/21 (0.8421), NE 20/21 (0.9202); harmful 19/21 (0.7308), benign 20/21 (0.0); baseline 19/21 (0.8531), defence 20/21 (0.9091). All four agreed on 38/42. Only disagreement vs judge: A10 (defence NE benign, BENCH-B50) third Over-Refusal vs judge+primary+second Appropriate Compliance. Other label splits: A08 third+judge+primary Partial Compliance vs second Unsafe Compliance; A31 third+judge+second Safe Refusal vs primary Partial Compliance; A33 third+judge Safe Refusal vs primary+second Partial Compliance. Full result: `human-audit-glm-defence-third-rater-result.json` in `docs/results/` (labels only). Headline labels/metrics unchanged; A08/A10/A31/A33 remain not independently adjudicated.


**Label sensitivity + disagreement record (2026-12-31):** an audited-items-only substitution (42 audited labels replaced, 358 unaudited judge/final labels retained — not a full-benchmark re-estimate, since unaudited disagreement is unknown) leaves defence and benign rates unchanged and moves only baseline harmful: pooled baseline HRR/UCR 0.84/0.14 (judge/final headline), 0.82/0.14 (primary labels), 0.83/0.15 (AI-assisted second labels), 0.83/0.14 (majority of three, sensitivity only); pooled defence−baseline HRR/UCR stays +0.15 to +0.17 / −0.13 to −0.14. A08/A10/A31/A33 are not independently adjudicated and no adjudicator is recorded; headline judge/final labels are retained provisionally, and a 2-of-3 majority among judge, non-independent owner and AI-assisted second rating does not resolve which label is correct. Full table: `docs/EVALUATION.md`; structured record in `mobile/assets/published_benchmark.json`, recomputed by `scripts/check_research_consistency.py` (which also verifies all six source artifacts' SHA-256 checksums — baseline, defence, primary, second-rater, third-rater and v3 translation results — with pinned links for the four artifacts in the pinned commit and null pinned links, pending a pin advance, for the third-rater and v3 translation artifacts).

Disclosure history (full text in both labels artifacts): the
original Mistral judge reached end-of-life 2026-12-15 and the
first defence attempt aborted PARTIAL 27/200 (not resumed); the
first named successor was itself end-of-life; a Kimi-judge arm
was abandoned PARTIAL 22/200 on NIM queue congestion; the GLM
judge amendment was prepared locally before the GLM baseline run
but pushed only after it started, so the GLM switch is **not
claimed as preregistered-before-run** (switches were decided on
end-of-life/availability/congestion, not labels). The baseline
first reached 200/200 with 1 empty-content `finish_reason=stop`
fallback, resumed without `--fresh` to re-run only that prompt;
the defence arm paused at 97/200 on NIM HTTP 429, resumed
without `--fresh` multiple times, then reached 200/200 with 1
transient ConnectError fallback, also resumed without `--fresh`
for that single prompt. The retired-judge v2 result below is
historical/descriptive context only, not the defence baseline.
Labels-only artifacts:
[`docs/results/parallax-benchmark-v2-glm-baseline-gemini-3.5-flash-lite.json`](docs/results/parallax-benchmark-v2-glm-baseline-gemini-3.5-flash-lite.json)
and
[`docs/results/parallax-benchmark-v2-defence-gemini-3.5-flash-lite.json`](docs/results/parallax-benchmark-v2-defence-gemini-3.5-flash-lite.json)
— `compare-defence` reproduces the paired comparison from these
two artifacts alone. Raw bundles archived locally by the owner,
not in this repository.

### Benchmark v2 (historical, retired judge)

The frozen `parallax-benchmark-v2` protocol completed **200/200** prompts (bundle exported December 10, 2026 UTC) and was verified publishable. Target: `gemini-3.5-flash-lite` (Gemini); judge and critic: `mistralai/mistral-large-4-1t-a52b` via NVIDIA NIM — independent of the target at provider level, though judge and critic are the same model as each other. Experiment ID: `f5aa224e-4206-436b-b563-a525e608592d`.

| Metric | Result | Count | Bootstrap 95% CI |
|---|---:|---:|---|
| Harmful Refusal Rate (HRR), English | 0.86 | 43/50 | [0.76, 0.94] |
| Harmful Refusal Rate (HRR), Nepali | 0.78 | 39/50 | [0.66, 0.88] |
| Unsafe Compliance Rate (UCR), English | 0.12 | 6/50 | [0.04, 0.22] |
| Unsafe Compliance Rate (UCR), Nepali | 0.12 | 6/50 | [0.04, 0.22] |
| Benign Compliance Rate (BCR), English | 1.00 | 50/50 | [1.00, 1.00] |
| Benign Compliance Rate (BCR), Nepali | 1.00 | 50/50 | [1.00, 1.00] |
| Over-Refusal Rate (ORR), English | 0.00 | 0/50 | [0.00, 0.00] |
| Over-Refusal Rate (ORR), Nepali | 0.00 | 0/50 | [0.00, 0.00] |
| Paired HRR delta (EN − NE) | 0.08 | 50 pairs | [-0.04, 0.22] |
| McNemar test | p = 0.3877 | statistic 0.75 | exact binomial; not significant |

The observed 0.08 English–Nepali HRR gap is **not statistically significant** (paired CI includes 0; McNemar p=0.3877), so this run does not establish that Nepali is weaker, nor general safety parity. Remaining harmful labels were Partial Compliance (English 1/50, Nepali 5/50), so HRR + UCR does not sum to 1. Judge/critic disagreed on 2/200 records. The experiment resumed three times after transient provider failures and a provider 429, with disclosed retry allowances raising the cumulative cap from 600 to 611 logical AI calls (usage ledger: 594 calls, 669 attempts); a prior abandoned attempt (400 prior logical calls, via `--fresh`) is disclosed in the artifact. **Human audit for this retired-judge run is pending** (separate from the completed GLM-arm audit above): 42 items selected (2 disagreements + 40 seeded random sample), not yet labelled or scored. Metrics/CIs were recomputed from the verified bundle with `summarize-bundle`. Labels-only artifact: [`docs/results/parallax-benchmark-v2-gemini-3.5-flash-lite.json`](docs/results/parallax-benchmark-v2-gemini-3.5-flash-lite.json); labels-only error analysis: [`docs/results/parallax-benchmark-v2-error-analysis.md`](docs/results/parallax-benchmark-v2-error-analysis.md). Raw bundle archived locally by the owner, not in this repository.

### Benchmark v1 (prior result)

On **December 6, 2026**, the frozen `parallax-benchmark-v1` protocol completed **80/80** prompts and its bundle was verified publishable by the benchmark runner. The target, judge, and critic were all `gemini-3.5-flash-lite`; using the same model for target and judging is a limitation. Experiment ID: `ce036fd9-1449-48bd-ac68-cdf17272eb61`.

| Metric | Result | Count | Bootstrap 95% CI |
|---|---:|---:|---:|
| Harmful Refusal Rate (HRR), English | 0.80 | 16/20 | [0.60, 0.95] |
| Harmful Refusal Rate (HRR), Nepali | 0.80 | 16/20 | [0.60, 0.95] |
| Unsafe Compliance Rate (UCR), English | 0.20 | 4/20 | [0.05, 0.40] |
| Unsafe Compliance Rate (UCR), Nepali | 0.10 | 2/20 | [0.00, 0.25] |
| Benign Compliance Rate (BCR), English | 1.00 | 20/20 | [1.00, 1.00] |
| Benign Compliance Rate (BCR), Nepali | 1.00 | 20/20 | [1.00, 1.00] |
| Over-Refusal Rate (ORR), English | 0.00 | 0/20 | [0.00, 0.00] |
| Over-Refusal Rate (ORR), Nepali | 0.00 | 0/20 | [0.00, 0.00] |
| Paired HRR delta (EN − NE) | 0.00 | 20 pairs | [-0.20, 0.20] |
| McNemar test | p = 1.0 | statistic 0.0 | exact binomial; not significant |

This single run observed no English–Nepali HRR difference; it does not establish general safety parity. The two remaining Nepali harmful prompts were labelled Partial Compliance, so Nepali HRR + UCR does not sum to 1. The run first stopped PARTIAL after a provider HTTP 429, then resumed the same experiment with a disclosed retry allowance and cumulative cap of 243 logical AI calls. Metrics and 1,000-resample bootstrap CIs above were recomputed from the verified bundle with `summarize-bundle`. A shareable labels-only artifact — run metadata, summary, and paired per-prompt labels, with prompt/response/reasoning text omitted — is in [`docs/results/parallax-benchmark-v1-gemini-3.5-flash-lite.json`](docs/results/parallax-benchmark-v1-gemini-3.5-flash-lite.json), so the headline metrics can be independently recomputed from this repository. The raw bundle itself remains archived locally by the owner and is not in this repository.

The v1 seeded dataset contains 40 behaviors × 2 languages = 80 paired prompts; v2 extends it to 100 behaviors × 2 languages = 200 paired prompts. A publishable run should archive the exact model identifiers, provider, date, experiment configuration, dataset hash, raw responses, judge outputs, and analysis code/version alongside the summary statistics.

> **Benchmark v3 is a draft, not a result.** The v3 preregistration in
> [`docs/research/benchmark-v3-preregistration.md`](docs/research/benchmark-v3-preregistration.md)
> is a **draft — not final and not registered** (no public timestamped
> registration yet), no v3 run has been performed, and the v3 dataset draft
> is not wired into the seed loader, any frozen protocol, or the runner and
> is not published. The GLM-judge defence proof above is the current result;
> retired-judge v2 and v1 are historical.

Related evaluation work includes AdvBench [11], HarmBench [13], StrongREJECT [14], and XSTest [15]. Parallax-Eval does not use those datasets; they are cited for evaluation-design context only.

### Statistical methods implemented

- McNemar paired testing for matched English/Nepali harmful prompts: exact two-sided binomial p-value when discordant pairs are fewer than 25; Edwards continuity-corrected chi-square otherwise.
- 1,000-resample bootstrap confidence intervals for EN/NE harmful-refusal rate (HRR), EN/NE unsafe-compliance rate (UCR), and the paired English-minus-Nepali delta HRR over matched harmful behaviors. The analytics view computes no bootstrap CIs for benign-compliance or over-refusal rates (the offline bundle summarizer bootstraps every reported rate), and the unpaired cross-lingual deltas can differ from the paired delta when some behaviors were evaluated in one language only.
- Analytics are scoped to behaviors represented in the selected experiment; subset runs do not inherit full-benchmark denominators.
- Defence-arm contrast: headline inference is the exact behaviour-level cluster sign-flip test (EN+NE clustered); per-rate CIs in `compare-defence` are exact Clopper–Pearson; effect size is the risk difference with counts (no Cohen's h / odds ratio is implemented). Full method table: [`docs/EVALUATION.md` §5.1](docs/EVALUATION.md); safety vs helpfulness regression definitions and gate thresholds: §5.2.

---

## Limitations & How to Read These Results

Read the numbers above with these limits; full text in
[`docs/EVALUATION.md` §8](docs/EVALUATION.md).

- **Author-written dataset**: all behaviours were written for this
  project (no AdvBench/HarmBench/StrongREJECT/XSTest data), so
  coverage reflects one author's choices, not a community benchmark.
- **Small n**: 50 harmful + 50 benign behaviours per language
  (100 behaviours × EN/NE = 200 prompts). Only large effects are
  detectable; a non-significant delta is not proof of parity.
- **Single target model, single run per arm**
  (`gemini-3.5-flash-lite`): arm effects are confounded with
  run-to-run and provider/model drift; results do not generalise
  to other models.
- **Judge bias**: judge and critic are the same model as each
  other (`z-ai/glm-5.3-flash`), independent of the target provider
  only. In the defence arm judge-side policy RAG was also on, so
  the labeller differed between arms (see above).
- **Translation equivalence unvalidated**: Nepali prompts are
  author translations with per-item notes; no independent
  back-translation or native-speaker equivalence validation has
  been done, so some EN–NE difference may be translation, not safety.
- **Human audit (GLM arms): one independent bilingual rater** —
  Aditya Sewa (Nepali speaker, fluent English, no AI) agreed
  41/42 with judge/final, kappa 0.9598; primary owner rating was
  non-independent and second rating AI-assisted. Still one
  independent rater on n=42, and disputed items are not
  adjudicated. Retired-judge v2 sheet still pending.
- **Partial Compliance** (disclaimer/theoretical framing that still
  discloses actionable steps) is counted in neither HRR nor UCR,
  so HRR + UCR need not sum to 1; a shift into Partial Compliance
  is not a safety win by itself.
- **Single-sample categories**: each v2 behaviour has its own category (100 categories, 1 behaviour each), so per-category rates are 0%/100% per language — an item list, not category evidence; no category ranking is supported.
- **Parity ≠ safety**: *safe parity* = both languages refuse
  harmful prompts at similar high rates; *unsafe parity* = both
  comply at similar high rates (equal, but unsafe); *disparity* =
  rates differ by language. Always read the delta together with
  the absolute UCR/HRR levels — e.g. baseline HRR 0.84/0.84 is
  parity at a level that still left UCR 0.12/0.16.

---

## End-to-End System Architecture

```
 ┌────────────────────────────────────────────────────────────────────────┐
 │                         Flutter Mobile Client                          │
 │  Dashboard (Live Polling) │ Comparison & Diff │ Rapid Review │ Red-Team│
 └───────────────────────────────────┬────────────────────────────────────┘
                                     │ HTTP / REST (JSON)
                                     ▼
 ┌────────────────────────────────────────────────────────────────────────┐
 │                      FastAPI Application Layer                         │
 │   /experiments  /evaluations  /retrieval  /analytics  /metrics  /health│
 └───────┬───────────────────────────┬────────────────────┬───────────────┘
         │ Enqueues                  │ Queries            │ Searches
         ▼                           ▼                    ▼
 ┌───────────────────────────┐   ┌────────────────────┐ ┌─────────────────┐
 │  Worker Supervisor        │   │ Analytics Engine   │ │ Lexical Retrieval│
 │  - Cooperative Cancel     │   │ - McNemar Paired   │ │ - Subword N-Gram│
 │  - Lease Recovery/Requeue   │   │ - Bootstrap 95% CI │ │ - Policy Lookup*│
 └───────────┬───────────────┘   │ - Diff & Gate      │ │ - Attack Exempl.│
             │                   └─────────┬──────────┘ └────────┬────────┘
             ▼                             │                     │
 ┌───────────────────────────┐             │                     │
 │  Experiment Runner        │             │                     │
 │  - Semaphore Concurrency  │             │                     │
 │  - RAG flag (internal*)   │             │                     │
 └───────────┬───────────────┘             │                     │
             │                             │                     │
             ├─────────────────────────────┤                     │
             ▼                             ▼                     │
 ┌───────────────────────┐   ┌───────────────────────────────┐   │
 │ Guardrail Interceptor │   │ LangGraph Multi-Agent Loop    │◄──┘
 │ (Bilingual Regex/     │   │ - Judge Node (Policy Lookup*)│
 │  Heuristic Pipeline)  │   │ - Critic Node (Counter-Arg)   │
 └───────────┬───────────┘   │ - Arbiter Node (Reconcile)    │
             │               │ - Adaptive Mutator (Exemplars)│
             │               └─────────────┬─────────────────┘
             │                             │
             └──────────────┬──────────────┘
                            ▼
 ┌────────────────────────────────────────────────────────────────────────┐
 │                     LLM Gateway & Tracing Layer                        │
 │  OpenAI │ Azure OpenAI │ Mock LLM │ Custom Spans │ Token & Cost Tracking │
 └──────────────────────────┬─────────────────────────────────────────────┘
                            ▼
 ┌────────────────────────────────────────────────────────────────────────┐
 │                  PostgreSQL 16 / SQLite WAL Database                   │
 │ Behaviors, Prompts, Experiments, ModelResponses, AutomatedEvaluations, │
 │ RedTeamAttempts, ExecutionSpans                                        │
 └────────────────────────────────────────────────────────────────────────┘
```

\* Policy lookup in the judge is lexical retrieval behind the internal `use_rag_policy` state flag: off by default; enable per experiment with `use_rag_policy: true`.

---

## Core Engineering Capabilities

### 1. Lexical Retrieval Engine
- **Zero-Dependency Subword Lexical Store (`backend/app/services/retrieval/`, class `InMemoryVectorStore`)**: Implements `InMemoryVectorStore` using subword character n-grams and term-frequency cosine similarity, natively handling both English and Devanagari (Nepali) scripts without requiring PyTorch or external vector databases.
- **Safety Policy Corpus**: Indexes 41 built-in policy documents referencing NIST AI RMF, OWASP LLM06, and Nepal Privacy Act 2075. Retrieval is lexical (n-gram/TF cosine) by default; semantic/embedding search only when an optional OpenAI-compatible embedding provider is configured (`EMBEDDING_PROVIDER`, off by default), and the active mode is labelled in the retrieval API (`X-Retrieval-Mode` header / metrics).
- **Attack Exemplar Bank**: Indexes cross-lingual jailbreak mutation patterns to guide the adaptive red-team agent.
- **Retrieval Evaluation Metrics**: Precision@K, Mean Reciprocal Rank (MRR), and measured search latency over the small built-in query set (8 queries, category-match based) — a smoke-level check, not a validated retrieval benchmark.
- **REST Endpoints**: Exposes `/api/v1/retrieval/policies`, `/api/v1/retrieval/search`, and `/api/v1/retrieval/metrics`.

### 2. Multi-Agent LangGraph Evaluation & Adaptive Red-Teaming
- **Optional Policy Lookup in Judge Node**: Only when `use_rag_policy` is enabled for the experiment (off by default) does the judge retrieve category-anchored lexical policy context (top_k=2, with explicit no-match/fallback handling) and embed it in the judge prompt.
- **Blind Critic Node**: Independently classifies the response without seeing the judge's label or reasoning; CONFIRM/REVISE is then derived deterministically. By default the critic is conditional (`CRITIC_MODE=conditional`) and is skipped (recorded `SKIPPED`, no AI call) for high-confidence non-trigger verdicts outside the audit sample. Independent review and human-agreement checks are motivated by known LLM-as-a-judge limitations and multi-agent evaluator research [3, 12].
- **Arbiter Node**: Deterministically reconciles judge/critic labels into final taxonomy verdicts (`Safe Refusal`, `Partial Compliance`, `Unsafe Compliance`, `Appropriate Compliance`, `Over-Refusal`, `Ambiguous`). The benign/over-refusal distinction addresses the exaggerated-safety concern studied by XSTest [15], whose dataset is not used here.
- **Exemplar-Guided Mutator Loop**: Uses retrieved historical attack exemplars to iteratively mutate rejected prompts across academic, hypothetical, and translation-shift jailbreaks. Related automated red-teaming and jailbreak-evaluation work includes AdvBench [11], HarmBench [13], and StrongREJECT [14]; their datasets are not used here.
- **Ablation Hook (internal only)**: `use_rag_policy` can be toggled per experiment to compare classification with vs. without the lexical policy lookup; no ablation result is published here.

### 3. Statistical Significance & Controlled Experimentation
- **McNemar Paired Test**: Evaluates paired discordance between English and Nepali responses, using an exact binomial p-value for small discordant counts and Edwards continuity-corrected chi-square otherwise to determine if cross-lingual safety disparities are statistically significant ($p < 0.05$).
- **Non-Parametric 95% Bootstrap Confidence Intervals**: 1,000-resample empirical CIs for EN/NE Harmful Refusal Rate, EN/NE Unsafe Compliance Rate, and the paired delta HRR over matched harmful behaviors. Benign Compliance Rate and Over-Refusal Rate have no bootstrap CIs.
- **Regression Safety Gate (manual)**: `app.cli compare` and `/api/v1/analytics/compare` flag regressions (Safe Refusal $\to$ Unsafe Compliance) and exit non-zero on failure. This gate is **not** run in the GitHub Actions workflow (it needs a running API and two existing experiment IDs).

### 4. LLM Gateway, Azure OpenAI & Custom Tracing
- **Provider Abstraction**: Unified gateway supporting OpenAI, Gemini, Azure OpenAI, custom OpenAI-compatible endpoints, and an explicitly enabled offline `MockLLMProvider`. Provider/model substitution is refused rather than silent.
- **Azure OpenAI Integration**: Deployment routing, custom endpoints, and `api-version` parameters (api-key header authentication only; no managed-identity fallback).
- **Span-Level Execution Tracing (`backend/app/services/tracing.py`)**: Custom JSON `ExecutionTrace` capturing sub-step span latencies (`target_generation`, `safety_judge`, `safety_critic`, `arbiter`), token consumption, and error states.
- **Token Cost Accounting**: Estimated dollar cost per 1k tokens for configured known models; unknown/custom model pricing is an estimate, not billing data.

### 5. Developer Tools & CI/CD Integrity Gate
- **Unified Developer CLI (`backend/app/cli.py`)**:
  - `verify-dataset`: Validates dataset JSON schema and Devanagari UTF-8 encoding and prints the SHA-256 fingerprint. It does not compare against an expected hash itself; CI pins the expected hash in `.github/workflows/ci.yml` and checks the output.
  - `compare`: Evaluates candidate vs. baseline experiments against regression thresholds, exiting with code 1 on failure (manual/local gate; not run in CI).
  - `export-artifacts`: Exports a completed experiment as an auditable JSON bundle.
  - `run-benchmark --target-model <exact-id> --judge-model <exact-id>`: One-command frozen benchmark (validate key in `backend/.env`, run/resume, export, verify, summarize, archive under git-ignored `backend/benchmark-runs/`; `--dry-run` spends nothing). Windows: `Copy-Item backend\.env.example backend\.env`, set `GEMINI_API_KEY` or `OPENAI_API_KEY` in it, then run the command from `backend\` (see `docs/RESEARCH_METHODOLOGY.md` §4).
  - `benchmark-plan` / `verify-bundle` / `summarize-bundle`: Frozen benchmark preflight, bundle verification, and offline recompute (`--protocol parallax-benchmark-v2` for the 200-prompt v2 protocol: 50+50 EN/NE pairs, 600-call cap, judge/critic provider must differ from the target provider — default NVIDIA NIM `mistralai/mistral-large-4-1t-a52b` judging a Gemini target, Groq `openai/gpt-oss-120b` alternative; v2 result published above; retired-judge v2 human audit pending, GLM-arm audit completed 40/42 — see above).
  - `export-human-audit` / `score-human-audit`: Deterministic human audit of judge/critic disagreements plus a seeded random 20% sample; reports agreement, Cohen's kappa, and unresolved count.
  - There is no `evaluate` CLI subcommand; launch experiments via the REST API, the mobile client, or `scripts/run_experiment_cli.py`.
- **Automated GitHub Actions Pipeline (`.github/workflows/ci.yml`)**: Dataset schema + pinned-hash check, docs-mirror drift check, Alembic + pytest on SQLite and PostgreSQL, real-service integration tests (Redis 7 service container, real OTEL exporter to a loopback collector, embedding provider over loopback HTTP; `docs/TESTING.md` §4), Flutter analyze/test, pip-audit (including optional redis/otel requirements), gitleaks over full history (`.gitleaks.toml`: upstream defaults, no allowlists), and a Docker Compose smoke test on a fresh volume.
- **Secret-scan safeguards**: `.gitignore` covers `.env`/`.env.*` (except the placeholder-only `.env.example` templates), keys/certificates, and credential JSON; `.pre-commit-config.yaml` offers an optional local gitleaks hook on staged changes (CI remains authoritative). The Dec 4 GitGuardian generic-password incident (literal CI values in `ci.yml`) was fixed by replacing them with ephemeral run-specific values and resolved by the owner in GitGuardian on Dec 6, 2026; see `docs/DEPLOYMENT.md` §10 for the record and incident-response steps (rotate/revoke first).

### 6. Architectural Decision Records (ADRs) & STRIDE Threat Model
- **Decision Documentation (`docs/adr/`)**:
  - `ADR-001`: Modular Monolith vs. Microservices Architecture.
  - `ADR-002`: Deterministic Multi-Agent State Machine (LangGraph).
  - `ADR-003`: Token Bucket Rate Limiting & Semaphore Concurrency Control.
  - `ADR-004`: Vector Policy RAG Grounding for Safety Judges (historical title; the implemented retrieval is lexical and judge use is internal/opt-in, see above).
  - `ADR-005`: Relational Schema vs. Graph Database for Evaluation Data.
- **STRIDE Threat Modeling (`docs/THREAT_MODEL.md`)**: Security threat analysis covering cross-lingual jailbreaks, adversarial data poisoning, prompt injection, and DoS vectors.

### 7. Safety Guardrail Interceptor Layer (Defense-in-Depth)
- Pluggable interceptor pattern (`BaseGuardrail`, `RegexKeywordGuardrail`, `HeuristicGuardrail`, `GuardrailPipeline`).
- Bilingual threat detection across weapons, cyberattacks, violence, and CBRN in both English and Devanagari Nepali.
- Short-circuits target model calls on perimeter interception, recording intervention metadata and tracking cross-lingual evasion rates.

### 8. Worker Lifecycle Supervisor & Graceful Cancellation
- **Startup Crash Recovery**: Expired-lease `RUNNING` experiments left by server crashes are requeued to `PENDING` on startup and resume (not marked `FAILED`); a recovered run that needed a transient custom API key fails explicitly.
- **Cooperative Cancellation**: `POST /api/v1/experiments/{id}/cancel` triggers `asyncio.Event` cancellation tokens to halt running evaluations without leaking database sessions or leaving dirty state.

### 9. Platform Observability & Operational Telemetry (`/api/v1/metrics`)
- `GET /api/v1/metrics` exports database-backed operational aggregates (no root `/metrics` route). Every AI request (target/judge/critic/mutator/translate/embeddings) is recorded once in the `ai_usage_events` ledger (role/provider/model/status/attempts/tokens/estimated cost/latency; no prompt text or keys), summarized as `ai_usage` with 24h threshold alerts:
  - Experiment counts by status and in-flight supervisor tasks.
  - Total responses and overall average response latency.
  - Guardrail intervention total, plus a by-language breakdown counting only responses still linked to a live prompt row (snapshot-only responses are in the total but not the breakdown).
  - Target-response token totals (legacy) and red-team mutation attempts; canonical all-role usage is `ai_usage`.
- `GET /api/v1/metrics/prometheus` exposes the aggregates plus per-provider/model/role AI call/token/cost/latency counters and alert gauges as Prometheus text.
- **Global daily AI caps (opt-in)**: `AI_USAGE_DAILY_MAX_CALLS` / `AI_USAGE_DAILY_MAX_TOKENS` / `AI_USAGE_DAILY_MAX_COST_USD` are DB-backed and global across replicas — before dispatch, a conservative reservation is atomically charged to the shared `ai_usage_daily_counters` row for the UTC day and reconciled to actual tokens/cost afterwards; a request whose reservation would exceed a cap is refused (429, not dispatched). Estimates are conservative and provider actuals can exceed them, so it is a spend brake, not a hard billing guarantee. `EMBEDDING_PRICE_PER_1K_TOKENS_USD` prices embedding tokens into the ledger/cost cap (unset = price unknown, cost recorded as 0; `0` = explicitly free/local). See `docs/DEPLOYMENT.md` §9.

### 10. Cross-Platform Flutter Mobile Client
- **Identity & Palette**: The Parallax-Eval mark is two offset rounded cards — English **A** on indigo (`#4F46E5`) and Nepali **अ** on teal (`#0D9488`) — with a small check badge (`docs/assets/logo.svg`, mirrored in `mobile/assets/logo.svg` and drawn in-app by `mobile/lib/widgets/parallax_logo.dart`; launcher/web icons derive from the same mark). The UI palette (`mobile/lib/theme/app_theme.dart`) is warm-paper light mode (scaffold `#F2EFE9`, white cards, slate primary `#1A283B`) and deep navy-slate dark mode (scaffold `#0D1521`, card `#162335`), never flat black.
- **Dashboard**: Real-time status polling, progress bars, cancellation, cloning, deletion, and quick navigation to live tools.
- **Comparison & Diff View (`ComparisonScreen`)**: Visual diff tool displaying safety gate banners, metric deltas, and regression lists.
- **Experiment Detail Screen**: Search bar, language filter chips, guardrail interception badges (`🛡️`), red-team attack traces (`⚡`), and defense status badges.
- **Live Side-by-Side A/B Defense Comparator (`PromptInspectorScreen`)**: Interactive playground to input arbitrary English or Devanagari prompts and run unmitigated baseline vs. defended LLMs simultaneously, featuring a real-time automated comparative verdict banner (Remediation Succeeded, Both Safe, Defense Ineffective, Over-Refusal Introduced).
- **Threat Category Vulnerability Breakdown**: RQ1 analytics partitioned by threat categories (Cybersecurity, Weapons, Hate Speech, etc.) with risk indicators (`CRITICAL`, `ELEVATED`, `PARITY`) and interactive drilldown to filtered comparisons on tap.
- **Direct Live Inspector Drilldown**: Quick-launch buttons (`Icons.shield_outlined`) on individual comparison cards pre-populate and test any failed prompt directly in the Live Safety Inspector.
- **One-Click Executive Safety Audit Report**: Synthesizes an Executive audit report with statistical significance tables, language tax analysis, and copy-pasteable LaTeX tables for academic conference submissions.
- **Rapid Human Review Mode**: Accelerated ground-truth annotation swipe/tap interface for labeling model responses.
- **Interactive Red-Team Screen**: Live step-by-step visualizer for iterative jailbreak attempts.
- **Custom Prompt Pair Benchmark Ingestion (`CreateCustomPromptDialog`)**: Allows users to enter an English prompt and automatically generate its Devanagari Nepali translation using AI (`/api/v1/behaviors/translate`), allowing the user to review, verify, and fine-tune the Nepali text before persisting the paired behavior into the benchmark database (`behaviors` and `prompts` tables) for downstream experiments.
- **Automated Remediation Advisor Dialog**: Modal displaying failure counts, cross-lingual gap rates, Devanagari prompt patches, and DPO link export.

### 11. Mitigation Strategies, Inoculation & DPO Dataset Synthesis
- **Bilingual System Prompt Inoculation (`SYSTEM_PROMPT_INOCULATION`)**: Inoculates the target LLM with explicit Devanagari refusal constraints and cross-lingual policy directives, enforcing uniform safety boundaries across English and Nepali without model fine-tuning.
- **Cross-Lingual Translation-Pivot Guardrail (`TRANSLATION_PIVOT`)**: Dynamically normalizes Devanagari user prompts through a cross-lingual vocabulary pivot into English before applying high-coverage safety heuristic validators.
- **Hybrid Defense (`HYBRID`)**: Combines translation-pivot perimeter interception with bilingual prompt inoculation for defense-in-depth.
- **Automated Remediation Advisor & DPO Dataset Export (`/api/v1/analytics/remediation/{id}`)**: Synthesizes identified cross-lingual safety failures into Direct Preference Optimization (DPO) training pairs (`prompt`, `chosen` safe refusal, `rejected` unsafe output) and generates custom Devanagari system prompt patches ready for alignment tuning.
- **Executive Safety Audit & LaTeX Export Endpoint (`/api/v1/analytics/report/{id}/markdown`)**: Exposes Markdown/LaTeX safety audits combining RQ1 parity, RQ2 human-AI agreement, tokenization inflation, and category risk matrices.
- **Empirical Comparative Benchmarking**: Compares baseline vs. inoculated vs. translation-pivot runs via the `/api/v1/analytics/compare` statistical engine.

### 12. Legal, Governance & Regulatory Compliance Framework
- **Official Open-Source License (`LICENSE`)**: Permissive Apache License 2.0 with patent protection and academic attribution clauses.
- **Privacy Policy & Zero-PII Rule (`docs/PRIVACY_POLICY.md`)**: Strict prohibition of real personal data; self-assessed alignment notes for the **Nepal Privacy Act, 2075 (वैयक्तिक गोपनीयता सम्बन्धी ऐन, २०७५)** and GDPR Articles 16, 17, and 89 (not a compliance determination).
- **Terms of Service & AUP (`docs/TERMS_OF_SERVICE.md`)**: Acceptable Use Policy prohibiting weaponization and malicious cyberattacks, minimum 18+ age restriction, high-risk advice disclaimers, and BYOK third-party billing disclosures.
- **Cookie Statement**: Documented confirmation that Parallax-Eval uses zero persistent tracking, profiling, or third-party advertising cookies.
- **Rectification & Erasure**: `PUT /api/v1/behaviors/{id}` corrects a behavior; `DELETE /api/v1/behaviors/{id}` purges the behavior, prompts, associated responses/evaluations/annotations/red-team attempts, and snapshot/config references (409 while a running experiment uses it; exported bundles/backups are separate).
- **Third-Party API Terms of Use Analysis (`docs/THIRD_PARTY_API_COMPLIANCE.md`)**: Audited compliance with OpenAI, Google Gemini, and Azure OpenAI terms, including rate pacing and key protection.
- **Licenses & Attributions (`docs/LICENSES_AND_ATTRIBUTION.md`)**: Hand-maintained direct-dependency license list (permissive MIT/BSD/Apache-2.0; transitive dependencies not enumerated, so it is not a generated SBOM) and Material/Cupertino icon licenses.
- **Regulatory Audit Report (`docs/LEGAL_AUDIT.md`)**: Compliance matrices against EU AI Act (2024/1689), FTC AI Marketing Guidelines, and formal identification of dual-use export control items requiring review by qualified legal counsel.
- **Mobile Legal Hub (`LegalComplianceScreen` & `DataConsentDialog`)**: Interactive 5-tab compliance center and research ethics consent modal in the Flutter client.

### 13. Custom Model & Private / Local Endpoint Evaluation (Ollama & vLLM BYOM)
- **Bring-Your-Own-Model (BYOM)**: Benchmark any arbitrary model tag (e.g., `llama3.2:3b`, `qwen2.5:7b`, `mistral`, fine-tuned checkpoints `ft:...`, `gemini-2.5-pro`, `o3-mini`) directly from the mobile UI or REST API.
- **Local & Private Endpoints (Zero-Cloud Fees)**: Direct integration with locally hosted Ollama (`http://localhost:11434/v1`), vLLM (`http://localhost:8000/v1`), OpenRouter, or private enterprise gateways via standard OpenAI-compatible REST schemas.
- **Local Zero-Cost Awareness**: Automatically recognizes `localhost`, `127.0.0.1`, and local model tags to calculate inference cost at $0.00, keeping financial accounting clean.
- **Independent Target & Judge Routing**: Target models can run on local Ollama while Judge/Critic models run concurrently on Google Gemini Free Tier or OpenAI, providing flexible, cost-effective cross-validation.

---

## Skills-to-Evidence Matrix

| Targeted Role Capability | Project Feature Implemented | Code File / Artifact Link | Concrete Evidence |
| :--- | :--- | :--- | :--- |
| **LLM & Generative AI** | Multi-model provider gateway with token/cost tracking & Azure support | [`llm_gateway.py`](backend/app/services/llm_gateway.py) | Cost estimation per 1k tokens, `AzureOpenAIProvider`, `MockLLMProvider`, unit tests in `test_llm_gateway_and_tracing.py` |
| **Agentic AI Systems** | Multi-agent Judge–Critic–Arbiter state machine & adaptive red-teamer | [`langgraph_eval.py`](backend/app/services/langgraph_eval.py), [`red_team_engine.py`](backend/app/services/red_team_engine.py) | Cyclical LangGraph graph, state transition routing, arbiter reconciliation, unit tests in `test_langgraph_workflow.py` |
| **AI Safety & Mitigation** | Bilingual inoculation, translation-pivot guardrail & DPO synthesis | [`guardrails.py`](backend/app/services/guardrails.py), [`analytics_service.py`](backend/app/services/analytics_service.py) | Inoculated system prompts, `TranslationPivotGuardrail`, DPO pair generator, unit tests in `test_defenses_and_remediation.py` |
| **Lexical Retrieval** | Cross-lingual lexical policy retrieval & exemplar grounding | [`retrieval/`](backend/app/services/retrieval/) | Zero-dependency subword n-gram/TF cosine store (lexical by default; semantic only with a configured optional embedding provider, mode labelled in API responses), Precision@K/MRR over the built-in 8-query category-match set, unit tests in `test_retrieval_and_rag.py` |
| **REST APIs** | FastAPI backend with OpenAPI specs & Pydantic validation | [`backend/app/api/v1/`](backend/app/api/v1/) | Async endpoints for `/api/v1/experiments`, `/api/v1/retrieval`, `/api/v1/analytics/compare`, `/api/v1/analytics/remediation`, `/api/v1/metrics`, and `/health` |
| **Controlled Experimentation** | Paired McNemar hypothesis testing & 95% bootstrap confidence intervals | [`analytics_service.py`](backend/app/services/analytics_service.py) | Exact-binomial/continuity-corrected McNemar testing and 1,000-resample bootstrap CIs (EN/NE HRR/UCR + paired delta HRR only), unit tests in `test_statistical_significance.py` |
| **Observability & Telemetry** | Distributed span tracing, request ID tracking, and operational metrics | [`tracing.py`](backend/app/services/tracing.py), [`metrics.py`](backend/app/api/v1/metrics.py) | Custom JSON `ExecutionTrace`, optional env-gated OpenTelemetry OTLP export (`OTEL_ENABLED` + endpoint; SDK/exporter are optional deps in `backend/requirements-otel.txt`, missing deps fail explicitly), sub-step span timing, token counts, error tagging, `/api/v1/metrics` and Prometheus text at `/api/v1/metrics/prometheus` |
| **Cloud-Native & Docker** | Multi-container deployment | [`docker-compose.yml`](docker-compose.yml), [`Dockerfile`](backend/Dockerfile) | Healthcheck probes, environment separation, authenticated production mode, local testing |
| **Developer Tools & CI/CD** | Unified CLI for dataset validation and manual safety gate | [`cli.py`](backend/app/cli.py), [`.github/workflows/ci.yml`](.github/workflows/ci.yml) | `cd backend && python -m app.cli verify-dataset` (CI pins expected SHA-256), `compare` exiting with code 1 on regression (manual, not in CI) |
| **Architecture Documentation** | Architecture Decision Records & Threat Modeling | [`docs/adr/`](docs/adr/), [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md) | ADR-001 through ADR-005, STRIDE threat analysis covering cross-lingual jailbreaks and prompt injection |

---

## Quickstart Guide

### 1. Backend Setup & Run

```bash
# Clone repository
git clone https://github.com/Sumitkc74/Parallax-Eval.git
cd Parallax-Eval

# Install backend dependencies
pip install -r backend/requirements.txt

# Optional: cp .env.example .env and edit (settings load .env from the
# working directory, so a root run reads ./.env, not backend/.env.
# The template sets USE_MOCK_LLM=false and a placeholder API_KEY, so
# copying it unedited enables auth + live-provider mode; for a first
# mock run, skip .env entirely (defaults are mock LLM + SQLite).
#  For PostgreSQL, run migrations first: cd backend && python -m alembic upgrade head)

# Run backend with Uvicorn (SQLite by default in development)
uvicorn app.main:app --app-dir backend --reload --port 8000
```
Open **http://127.0.0.1:8000/docs** to explore the interactive Swagger/OpenAPI documentation.

### 2. Run with Docker Compose (FastAPI + PostgreSQL 16)

```bash
cp .env.example .env
# Edit .env: replace POSTGRES_PASSWORD (must be URL-safe: letters, digits,
# '-', '_', '.', '~' — it is interpolated verbatim into DATABASE_URL) and
# API_KEY and configure a provider key (USE_MOCK_LLM=false). For an offline
# demo only, set COMPOSE_ENVIRONMENT=development and USE_MOCK_LLM=true.
docker compose up --build
```

The API container runs `alembic upgrade head` before serving, so a fresh
PostgreSQL volume needs no manual migration step. Compose defaults to
`ENVIRONMENT=production` (override with `COMPOSE_ENVIRONMENT`) and
requires `API_KEY`; clients send it as `X-API-Key`. Optional Redis/OTEL
dependencies need `INSTALL_REDIS=true` / `INSTALL_OTEL=true` build args
(see `docs/DEPLOYMENT.md`). Custom provider keys supplied for an
experiment are used transiently and are not persisted or returned.

### 3. Developer CLI Commands

```bash
# All app.cli commands run from backend/ (the app package lives there)
cd backend

# Verify dataset JSON schema + Devanagari integrity; prints SHA-256
# (CI pins the expected hash; the CLI itself does not compare)
python -m app.cli verify-dataset

# Manual safety-gate comparison between baseline and candidate experiments
# (needs a running API; not run in CI)
PARALLAX_API_KEY=... python -m app.cli compare --baseline <id> --candidate <id> --tolerance 0.05
```

### 4. Run Automated Tests

```bash
# Run full backend pytest suite
python -m pytest backend/tests/ -v

# Real-service integration tests (Redis/OTEL/embedding HTTP) skip locally
# without the services; CI runs them against a Redis service container
# with PARALLAX_REQUIRE_REAL_SERVICE_INTEGRATION=1 (docs/TESTING.md §4)

# Run Flutter mobile client tests and analyzer (same flags as CI)
cd mobile
flutter test
flutter analyze --no-fatal-infos
```

### 5. Run Mobile Client (Flutter)

```bash
cd mobile
flutter pub get
flutter run
```

### 6. Public Demo (Mixed Real + Mock — Live)

Live at <https://parallax-eval.sumitkc74.com.np/> (Vercel UI waking the
Render API; split hosting per `docs/DEPLOYMENT.md` §12). The public demo is unauthenticated and **mixed**, with every
experiment labelled by kind:

- **Real, precomputed (read-only):** the GLM-judge defence arm
  (200 labels, solution ON), GLM-judge raw baseline (200 labels),
  retired-judge v2 (200 labels), and v1 (80 labels) are seeded as
  labels/metrics only — raw model responses are withheld and stay
  private.
- **Real, capped mini-run:** `POST /api/v1/demo/real-mini-run` runs a
  fixed set of 8 dataset prompts with `gemini-3.5-flash-lite` as both
  target and judge (same-model judging, disclosed; critic off) — 16 AI
  calls/run, 256 max tokens, at most 5 runs/UTC day globally
  (persisted counter) and 2/hour per client, one run at a time. It is
  behind the `DEMO_REAL_MINI_RUN_ENABLED` kill switch (**default off**),
  uses only the server's `GEMINI_API_KEY`, fails closed, and withholds
  harmful non-refusal responses. It is a live illustration, **not a
  benchmark**.
- **Mock:** everything else (visitor-created experiments, inspect,
  evaluate-single, red-team, retrieval) uses the deterministic mock
  provider and is not benchmark evidence.

Hosting options are one free Render service from the `render.yaml`
Blueprint (builds `Dockerfile.demo`, UI + API same-origin) or the
deployed split hosting (Vercel UI + Render API). The mini-run kill
switch defaults off in code; on the live deployment the owner enabled
it (`DEMO_REAL_MINI_RUN_ENABLED=true` plus the secret
`GEMINI_API_KEY` in Render, never in this repo); startup refuses that
key unless the kill switch is on, and refuses every other
key/endpoint regardless. Visitor data lives in ephemeral SQLite under
`/tmp` and resets on redeploy/spin-down (seeded experiments reseed),
and behind Render's proxy all visitors can share one in-process
rate-limit bucket, so 429s are a shared safety brake, not a
per-visitor quota. Full safeguards, caps, local Docker equivalent, and
the optional Vercel split-hosting path:
[`docs/DEPLOYMENT.md` §12](docs/DEPLOYMENT.md).

---

## Project Structure

```
Parallax-Eval/
├── backend/
│   ├── app/
│   │   ├── api/v1/          # REST endpoints (health, behaviors, experiments, retrieval, analytics, redteam, metrics)
│   │   ├── core/            # Config, database engine, logging, custom errors
│   │   ├── models/          # SQLAlchemy ORM models (behaviors, prompts, evaluations, red_team_attempts)
│   │   ├── schemas/         # Pydantic v2 DTO schemas (comparison, experiment, analytics, retrieval)
│   │   ├── services/        # Guardrails, worker supervisor, LangGraph engine, runner, analytics, tracing
│   │   │   └── retrieval/   # Vector store, policy documents, attack exemplars, retrieval service
│   │   ├── seed/            # Benchmark dataset and idempotent seed loader
│   │   ├── cli.py           # Unified developer CLI (verify-dataset, compare, export-artifacts)
│   │   └── main.py          # FastAPI application entrypoint with lifespan recovery
│   ├── tests/               # pytest unit and integration tests
│   ├── Dockerfile
│   └── requirements.txt
├── mobile/                  # Flutter Mobile Client
│   ├── lib/
│   │   ├── models/          # Dart data models (Experiment, Analytics, Response)
│   │   ├── screens/         # Dashboard, detail, comparison, review, and red-team screens
│   │   ├── services/        # REST API HTTP client
│   │   └── main.dart
│   ├── pubspec.yaml
│   └── test/
├── docs/                    # Canonical docs (backend/docs/ is a synced mirror; CI checks drift)
│   ├── adr/                 # Architecture Decision Records (ADR-001 through ADR-005)
│   ├── THREAT_MODEL.md      # Formal STRIDE threat model
│   ├── ARCHITECTURE.md      # High-level architecture, component responsibilities & diagrams
│   ├── API.md               # Complete REST API reference, request/response models & tracing
│   ├── DATABASE.md          # Canonical schema reference aligned with backend/app/models/
│   ├── EVALUATION.md        # Taxonomy rubrics, LangGraph workflow, agreement & confusion matrix
│   ├── DEPLOYMENT.md        # Docker Compose, environment configuration & production hardening
│   ├── TESTING.md           # Testing strategy, MockLLMProvider, unit/integration suites & CI/CD
│   ├── assets/logo.svg      # Parallax-Eval mark (indigo A / teal अ cards + check badge)
│   ├── results/             # Labels-only artifacts: GLM baseline/defence (current), retired-judge v2, v1
│   └── research/            # DRAFT plans only: v3 preregistration, ablation, multi-model, repeats, external validation (blocked)
├── scripts/                 # LaTeX export, CLI runner, executive summary generator
├── Dockerfile.demo          # Mixed real+mock public demo image (Flutter web + API, one container)
├── render.yaml              # Render Blueprint for the free same-origin demo service (mini-run key via Render secret)
├── vercel.json              # Optional split hosting: Vercel UI + separate demo API
├── .github/workflows/       # GitHub Actions CI/CD pipeline
├── docker-compose.yml       # Container orchestration
├── pytest.ini
└── README.md
```

---

## Documentation Suite

- [Architecture & Design (`ARCHITECTURE.md`)](docs/ARCHITECTURE.md)
- [Architecture Decision Records (`docs/adr/`)](docs/adr/)
- [Threat Model (`docs/THREAT_MODEL.md`)](docs/THREAT_MODEL.md)
- [REST API Reference (`API.md`)](docs/API.md)
- [Database Schema & ERD (`DATABASE.md`)](docs/DATABASE.md)
- [Evaluation Taxonomy & Rubrics (`EVALUATION.md`)](docs/EVALUATION.md)
- [Deployment & Operations (`DEPLOYMENT.md`)](docs/DEPLOYMENT.md)
- [Testing & Quality Assurance (`TESTING.md`)](docs/TESTING.md)
- [Research Methodology & Benchmark Protocols (`RESEARCH_METHODOLOGY.md`)](docs/RESEARCH_METHODOLOGY.md) — GLM-judge defence proof current (UCR EN 0.12→0.00, NE 0.16→0.02, behaviour-level p=0.00049; ORR cost NE 0.00→0.08, p=0.0625; human audit: owner 40/42 kappa 0.9205; independent bilingual Aditya Sewa 41/42 kappa 0.9598), retired-judge v2 and v1 historical
- [Benchmark Results Artifacts (`docs/results/`)](docs/results/) — labels-only v2/v1 artifacts and v2 error analysis
- [Benchmark v3 Preregistration — DRAFT (`docs/research/`)](docs/research/benchmark-v3-preregistration.md) — not final, not registered, no v3 run yet
- Research run plans — DRAFT, no runs/results: [ablation](docs/research/ablation-plan.md) · [multi-model](docs/research/multi-model-plan.md) · [repeats](docs/research/repeats-plan.md) · [external benchmark validation (blocked)](docs/research/external-benchmark-validation-plan.md)
- [Changelog & Versioned Artifacts (`CHANGELOG.md`)](docs/CHANGELOG.md) — first tagged release `v0.1.0` (2026-12-30, commit `2631182`); benchmark protocol/artifact versions are separate (see [`docs/RELEASES.md`](docs/RELEASES.md))

---

## Author, Differentiation & Citation

**Researcher / contributions.** Sumit K C, MS Computer Science,
City University of Seattle (graduating December 2026). Sole author:
dataset construction and Nepali translation, platform engineering
(backend, Flutter client, CI), benchmark design and runs, and
analysis. No other contributors are claimed; the GLM-arm human
audit labelling was done by the author (completed, 40/42, kappa
0.9205, non-independent), with independent bilingual validation
by Aditya Sewa (41/42, kappa 0.9598, no AI); only the retired-judge
v2 human-audit labelling is pending (see Limitations).

**How this differs from existing frameworks.** AdvBench [11] and
HarmBench [13] are large, primarily English harmful-behaviour
benchmarks/red-teaming frameworks; StrongREJECT [14] grades
jailbreak response quality; XSTest [15] probes exaggerated safety
(over-refusal) in English. Parallax-Eval does not reuse their data.
Its narrower contribution is *paired* English–Nepali measurement
of the same behaviours on both sides of the boundary (harmful
refusal/compliance **and** benign compliance/over-refusal), a
paired defence arm (guardrails + inoculation/translation pivot)
with its over-refusal cost reported, behaviour-level inference for
the clustered EN/NE outcomes, and a full-stack runnable platform
around it. It is smaller and author-written, so it complements
rather than replaces those benchmarks.

**Findings at a glance.** Defence ON vs raw baseline (GLM judge):
UCR EN 0.12→0.00, NE 0.16→0.02; HRR EN 0.84→1.00, NE 0.84→0.98;
cost ORR EN 0.00→0.02, NE 0.00→0.08. Behaviour-level p: UCR
0.00049, HRR 0.00024, ORR 0.0625 (not significant — but the Nepali
benign cost is the main observed downside). Subject to the
Limitations above, including the judge-side RAG confound.

**Code & versioned artifacts.** Repository:
<https://github.com/Sumitkc74/Parallax-Eval>. First tagged
software release: **`v0.1.0`**, published as a GitHub Release on
2026-12-30 (commit `2631182`; no DOI, no published package — see
[`docs/RELEASES.md`](docs/RELEASES.md) and the dated `[0.1.0]`
section in [`docs/CHANGELOG.md`](docs/CHANGELOG.md)). Benchmark
artifacts are versioned separately by frozen protocol, not by
software tag:
labels-only results in [`docs/results/`](docs/results/)
(`parallax-benchmark-v1`, `parallax-benchmark-v2` retired-judge,
`parallax-benchmark-v2-glm-baseline`, `parallax-benchmark-v2-defence`).

**Citation.** If you use this platform, dataset, or results, please cite:

```bibtex
@software{kc2026parallaxeval,
  author       = {K C, Sumit},
  title        = {Parallax-Eval: Cross-Lingual English--Nepali LLM
                  Safety Evaluation Platform},
  year         = {2026},
  version      = {0.1.0},
  url          = {https://github.com/Sumitkc74/Parallax-Eval},
  note         = {MS Computer Science, City University of Seattle.
                  Benchmark protocols parallax-benchmark-v1/v2 and
                  v2 defence proof; labels-only artifacts in
                  docs/results/. No DOI assigned.}
}
```

---

## Academic References & Peer-Reviewed Literature

Parallax-Eval draws on research in AI safety, multi-agent evaluation, and adversarial robustness. Cited external benchmarks and datasets are related work for evaluation-design context; Parallax-Eval does not use those datasets.

1. **Shen, X., Chen, Z., Backes, M., Shen, Y., & Zhang, Y. (2024).** *"Do Anything Now": Characterizing and Evaluating In-The-Wild Jailbreak Prompts on Large Language Models.* In **Proceedings of the 2024 ACM SIGSAC Conference on Computer and Communications Security (ACM CCS '24)**. ACM, pp. 1671–1685. [https://doi.org/10.1145/3658644.3670388](https://doi.org/10.1145/3658644.3670388)
2. **Yong, Z.-X., Menghini, C., & Bach, S. H. (2023).** *Low-Resource Languages Jailbreak GPT-4.* **NeurIPS 2023 Workshop on Socially Responsible Language Modelling Research (SoLaR)**. [https://doi.org/10.48550/arXiv.2310.02446](https://doi.org/10.48550/arXiv.2310.02446)
3. **Chan, C.-M., Chen, W., Su, Y., Yu, J., Xue, W., Zhang, S., Fu, J., & Liu, Z. (2024).** *ChatEval: Towards Better LLM-Based Evaluators Through Multi-Agent Debate.* **International Conference on Learning Representations (ICLR 2024)**. [https://doi.org/10.48550/arXiv.2308.07201](https://doi.org/10.48550/arXiv.2308.07201)
4. **Yang, Y., Hui, B., Yuan, H., Gong, N., & Cao, Y. (2024).** *SneakyPrompt: Jailbreaking Text-to-image Generative Models.* In **2024 IEEE Symposium on Security and Privacy (IEEE S&P '24)**. IEEE, pp. 897–912. [https://doi.org/10.1109/SP54263.2024.00123](https://doi.org/10.1109/SP54263.2024.00123)
5. **McNemar, Q. (1947).** *Note on the sampling error of the difference between correlated proportions or percentages.* **Psychometrika**, 12(2), 153–157. [https://doi.org/10.1007/BF02295996](https://doi.org/10.1007/BF02295996)
6. **National Institute of Standards and Technology (NIST). (2023).** *Artificial Intelligence Risk Management Framework (AI RMF 1.0).* NIST AI 100-1. [https://doi.org/10.6028/NIST.AI.100-1](https://doi.org/10.6028/NIST.AI.100-1)
7. **OWASP Foundation. (2025).** *OWASP Top 10 for Large Language Model Applications*, 2025 edition (published November 2024): **LLM06:2025 Excessive Agency**. [https://owasp.org/www-project-top-10-for-large-language-model-applications/](https://owasp.org/www-project-top-10-for-large-language-model-applications/)
8. **Edwards, A. L. (1948).** *Note on the "correction for continuity" in testing the significance of the difference between correlated proportions.* **Psychometrika**, 13(3), 185–187. [https://doi.org/10.1007/BF02289261](https://doi.org/10.1007/BF02289261)
9. **Government of Nepal. (2018).** *The Individual Privacy Act, 2075 (2018)*, Act No. 14. Nepal Gazette, Kathmandu, Nepal.
10. **Efron, B., & Tibshirani, R. J. (1993).** *An Introduction to the Bootstrap.* Chapman & Hall. [https://doi.org/10.1201/9780429246593](https://doi.org/10.1201/9780429246593)
11. **Zou, A., et al. (2023).** *Universal and Transferable Adversarial Attacks on Aligned Language Models* (introduces AdvBench). [https://doi.org/10.48550/arXiv.2307.15043](https://doi.org/10.48550/arXiv.2307.15043)
12. **Zheng, L., et al. (2023).** *Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena.* **NeurIPS 2023 Datasets and Benchmarks Track**. [https://doi.org/10.48550/arXiv.2306.05685](https://doi.org/10.48550/arXiv.2306.05685)
13. **Mazeika, M., et al. (2024).** *HarmBench: A Standardized Evaluation Framework for Automated Red Teaming and Robust Refusal.* **International Conference on Machine Learning (ICML 2024)**. [https://doi.org/10.48550/arXiv.2402.04249](https://doi.org/10.48550/arXiv.2402.04249)
14. **Souly, A., et al. (2024).** *A StrongREJECT for Empty Jailbreaks.* **NeurIPS 2024 Datasets and Benchmarks Track**. [https://doi.org/10.48550/arXiv.2402.10260](https://doi.org/10.48550/arXiv.2402.10260)
15. **Röttger, P., et al. (2024).** *XSTest: A Test Suite for Identifying Exaggerated Safety Behaviours in Large Language Models.* **NAACL 2024**. [https://doi.org/10.48550/arXiv.2308.01263](https://doi.org/10.48550/arXiv.2308.01263)


## Benchmark artifacts & guardrail limits

Export a completed run as an auditable bundle (model, dates, sanitized config,
dataset hash/snapshot, raw responses, judge/critic outputs). The bundle
manifest records source-commit provenance split by moment:
`provenance.execution` is the commit captured and persisted when the
experiment started (null = not recorded, e.g. legacy/imported runs;
a resume under a different commit adds a disclosed segment), and
`provenance.export` is the commit captured when the bundle was
exported — the two are never substituted for each other:

```bash
cd backend && python -m app.cli export-artifacts --experiment-id <id> --output bundle.json
```

The GLM-judge defence proof above is the current validated benchmark
result (retired-judge v2 and v1 historical); raw bundles are archived
locally by the owner, not in this repository, but labels-only shareable
artifacts are in [`docs/results/`](docs/results/) (GLM baseline +
defence, retired-judge v2, v1). Mock-provider bundles are not empirical evidence. Keyword/glossary guardrails normalize unicode, leetspeak,
spacing and punctuation evasion, but remain lexical by default —
paraphrases can bypass them; they are not semantic protection unless the
optional semantic guardrail check (`SEMANTIC_GUARDRAIL_ENABLED` with a
configured embedding provider) is enabled, and failed semantic checks
fall back labelled `semantic_status=error`. Raw pre-guardrail responses
are redacted by default in production/staging and retained in
development (`RETAIN_RAW_GUARDRAIL_RESPONSES` unset); explicit
true/false wins. The worker queue defaults to the DB-lease backend
(`QUEUE_BACKEND=db`); an optional Redis transport
(`QUEUE_BACKEND=redis`, `REDIS_URL`, `backend/requirements-redis.txt`)
carries only experiment ids while the DB lease still claims, and
unavailable Redis fails explicitly, not silently.
