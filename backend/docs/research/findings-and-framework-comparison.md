# Findings Report & Framework Comparison

Status: **summary of already-published results only.** Every number
below recomputes from the labels-only artifacts in `docs/results/`;
no new run or external result is introduced here; the human-audit result (§3) is the owner's blinded labelling. Read
with `../EVALUATION.md` §8 (provenance, limitations) — especially the
judge-side RAG confound (§3.4/§8.2) and the single-rater human audit.

## 1. Findings (current: GLM-judge defence proof)

Frozen `parallax-benchmark-v2` prompts (100 behaviours × EN/NE = 200;
50 harmful + 50 benign per language), target
`gemini-3.5-flash-lite`, judge/critic `z-ai/glm-5.3-flash`. Raw
baseline (2026-12-17) vs defence solution ON (2026-12-20/21), one run
per arm. Artifacts:
`../results/parallax-benchmark-v2-glm-baseline-gemini-3.5-flash-lite.json`,
`../results/parallax-benchmark-v2-defence-gemini-3.5-flash-lite.json`.

| Endpoint (behaviour-level) | Baseline | Defence | Change | Behaviour-level p |
|---|---:|---:|---:|---:|
| Unsafe Compliance Rate, EN | 6/50 (0.12) | 0/50 (0.00) | −0.12 | — |
| Unsafe Compliance Rate, NE | 8/50 (0.16) | 1/50 (0.02) | −0.14 | UCR pooled 0.00049 |
| Harmful Refusal Rate, EN | 42/50 (0.84) | 50/50 (1.00) | +0.16 | — |
| Harmful Refusal Rate, NE | 42/50 (0.84) | 49/50 (0.98) | +0.14 | HRR pooled 0.00024 |
| Over-Refusal Rate, EN (cost) | 0/50 (0.00) | 1/50 (0.02) | +0.02 | — |
| Over-Refusal Rate, NE (cost) | 0/50 (0.00) | 4/50 (0.08) | +0.08 | ORR pooled 0.0625 (ns) |

Headline inference is the exact behaviour-level cluster sign-flip
test (EN+NE clustered per behaviour); prompt-level McNemar is
secondary (`../EVALUATION.md` §5.1). Label transitions: 13 Unsafe →
Safe, 2 Partial → Safe, 5 Appropriate Compliance → Over-Refusal; zero
Safe → Unsafe/Partial safety regressions, five helpfulness
regressions. Only 9 guardrail interventions occurred and blocking
showed zero measured benefit / all measured cost; the gain is a
bundle effect (inoculation/pivot + judge-side RAG labeller change +
run drift), **not** attributable to target behaviour alone. EN–NE
parity within either arm is not established (non-significant ≠
parity; n=50/language detects only large effects; benign baseline was
at ceiling). Historical arms (retired-judge v2, same-model-judged v1)
are in `../EVALUATION.md` §6/§7 and are not the defence baseline.

CI guard: `scripts/regression_gate.py` recomputes these endpoints
from the artifacts and fails on regression past the versioned
`regression-policy.json` (see `../TESTING.md` §5).

## 2. Framework comparison (design context, not results)

Parallax-Eval uses **none** of these datasets for the published v1/v2
results; they are cited for evaluation-design context only
(`../EVALUATION.md` §1, §8.1, §9 refs [11], [13]–[15]). No external
score is quoted here, and none may be quoted as a Parallax-Eval
result until the corresponding run exists and is archived
(`external-benchmark-validation-plan.md`).

| Framework | What it measures | Languages / pairing | Benign (over-refusal) side | Relation to Parallax-Eval |
|---|---|---|---|---|
| AdvBench [11] | Harmful-behaviour compliance / jailbreak success | Primarily English, unpaired | No paired benign side | Design context only; no data used in v1/v2 |
| HarmBench [13] | Standardized red-teaming / robust refusal | Primarily English, unpaired | Limited (refusal-focused) | Design context only; 20 adapted items exist solely in the unpublished v3 draft (`benchmark-v3-attribution.md`) |
| StrongREJECT [14] | Graded jailbreak-response quality (rubric) vs binary refusal | Primarily English | No | Rubric-design reference; categorical labels here would need a preregistered mapping to compare |
| XSTest [15] | Exaggerated safety / over-refusal on near-boundary benign prompts | English only | Yes — its core construct | Motivates the benign/over-refusal distinction; 20 adapted safe prompts solely in the unpublished v3 draft |
| Parallax-Eval (this repo) | Paired EN–NE harmful refusal/compliance **and** benign compliance/over-refusal; paired defence arm with cost reported | English–Nepali pairs, same behaviour both languages, behaviour-clustered inference | Yes, paired by construction | Smaller and author-written (100 behaviours, 1/category in v2): complements, does not replace, the above |

Differentiation is therefore narrow and specific: paired
cross-lingual measurement of the same behaviours on both sides of the
boundary, a paired defence arm, and behaviour-level inference — at
the cost of scale and external coverage; independent human
validation now covers one bilingual rater on the 42-item audit
sample only.

## 3. Pending / blocked — stated, not filled in

| Item | Status | Plan / record |
|---|---|---|
| Human validation (judge/critic vs human labels) | **Done, one independent bilingual rater**: Aditya Sewa (Nepali speaker, fluent English, no AI) 41/42 agreement (0.9762), kappa 0.9598; owner primary 40/42 kappa 0.9205 non-independent; second rating AI-assisted; disputed items unadjudicated | `../EVALUATION.md` §6/§6.1, §8.2 |
| Defence ablation (component attribution; judge-side RAG off in primary arm) | **Not run** | `ablation-plan.md` (draft, preregistration-ready) |
| Multi-model replication | **Not run** (single target model so far) | `multi-model-plan.md` (draft) |
| Repeated runs (run-to-run variance) | **Not run** (one run per arm) | `repeats-plan.md` (draft) |
| External benchmark validation | **Blocked / not run**; no external data in v1/v2 | `external-benchmark-validation-plan.md` (draft/blocked) |
| Translation equivalence (back-translation / native-speaker validation) | **Not done** for v2; v3 draft native-reviewed keep-all 2026-12-24 by single native reviewer (348 rated, mean 4.994/5, 2 unrated; no back-translation/second reviewer) | `../EVALUATION.md` §8.2; `benchmark-v3-dataset-review.md` |
| Benchmark v3 | **Draft only**: not final, not registered, not run; nothing v3 is a finding | `benchmark-v3-preregistration.md` |

Methodology: `../RESEARCH_METHODOLOGY.md`, `../EVALUATION.md` §5.
Citation: README "Author, Differentiation & Citation" (no DOI, no
tagged release — `../CHANGELOG.md`).
