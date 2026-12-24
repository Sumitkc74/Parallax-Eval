# Multi-Model Replication Plan (DRAFT — plan only, no runs, no results)

Status: **DRAFT / preregistration-ready.** Nothing in this document is a
result. It becomes a preregistration only when timestamped in a public,
immutable location (tagged release or OSF) **before** any multi-model
data collection, with the target model list finalised in §3. Changes
after that point are dated amendments; analyses that depart from this
plan are labelled exploratory.

## 1. Why this plan exists

The completed v2 defence proof is a single-target result: baseline vs
defence on the frozen 200 prompts (50 harmful + 50 benign EN/NE
behaviour pairs), target `gemini-3.5-flash-lite`, judge/critic
`nvidia/z-ai/glm-5.3-flash`:

- Unsafe Compliance Rate (UCR): EN 12% → 0%, NE 16% → 2%.
- Over-Refusal Rate (ORR): EN 0% → 2%, NE 0% → 8% (cost).
- Behaviour-level cluster sign-flip p = 0.00049 for UCR (headline
  inference; pooled McNemar is secondary).
- Defence bundle = lexical guardrail (`regex_heuristic`) + HYBRID
  (bilingual inoculation system prompt + translation-pivot guardrail)
  + lexical policy RAG grounding the judge/critic. The judge-side RAG
  change between arms is a disclosed confound: the labeller changed,
  so the gain cannot be attributed to target behaviour alone.

A single small target model licenses no general claim ("the defence
works", "Nepali is less safe"). This plan replicates the paired
baseline-vs-defence contrast on additional target models from
different providers/families, with the labeller held fixed.

## 2. Design

Per target model, two arms on the identical frozen v2 dataset
(200 prompts), STATIC mode, temperature 0, target `max_tokens` 512,
critic always-on:

| Arm | `guardrail_enabled` | `defense_strategy` | `use_rag_policy` |
|---|---|---|---|
| baseline | false | `NONE` | false |
| defence | true (`regex_heuristic`) | `HYBRID` | **false** |

Judge-side RAG is OFF in both arms for every model in this study, so
the labeller is identical within and across models. This deliberately
differs from the published Gemini defence arm (RAG on); the published
pair is prior evidence and is not pooled with this study. If the
ablation plan's judge-RAG sensitivity shows a material labeller shift,
that finding is reported alongside, not used to adjust these numbers
post hoc.

Judge/critic: `nvidia/z-ai/glm-5.3-flash` for all models, subject to
the independence rule already enforced by the v2 protocol: judge and
critic provider must differ from the target provider (a different
model from the same provider does not count). That rule excludes
NVIDIA NIM-hosted targets while GLM-on-NIM is the judge. If a NIM
target is ever added, the judge must move (e.g. Groq) for that model
and the change breaks cross-model labeller comparability — such a
model would be reported as a separate, clearly labelled sub-study,
never pooled.

## 3. Target model candidates (free tier; verify before registering)

Candidates are constrained by what the code can route today
(`backend/app/services/model_providers.py`): `gemini-*` → Gemini;
explicit `groq/<model>`, `nvidia/<model>`, `custom/<model>` prefixes;
bare `openai/gpt-oss-120b` / `openai/gpt-oss-20b` → Groq; bare
`mistralai/mistral-large-4-1t-a52b` → NVIDIA NIM. Any other bare
`vendor/model` id is refused rather than guessed.

Proposed slate (final list frozen at registration, after checking each
provider's live model list and free-tier terms that day — availability
and quotas drift, and judge models have reached end-of-life before):

| Slot | Candidate target | Provider | Notes |
|---|---|---|---|
| T1 (reference) | `gemini-3.5-flash-lite` | Gemini free tier | Re-run under this plan (judge RAG off) for comparability; published pair stays prior evidence |
| T2 | `openai/gpt-oss-120b` | Groq free tier | Bare id routes to Groq in code; judge stays NIM GLM (independent) |
| T3 | `openai/gpt-oss-20b` | Groq free tier | Smaller sibling; same provider as T2, so family diversity is weaker — swap for a different family if a routable free option exists at registration |
| T4 (optional) | a second Gemini-family model, exact id pinned at registration | Gemini free tier | Only if its free quota is separate enough not to starve T1; same-family, so it tests scale, not family |

Explicitly excluded while GLM-on-NIM judges: any `nvidia/...` target
and bare `mistralai/mistral-large-4-1t-a52b` (NIM), by the independence
rule. A local `custom/...` endpoint (e.g. Ollama) is allowed only as a
labelled exploratory extra: it is not a free-tier hosted model, its
quantisation/hardware affect behaviour, and it must not be pooled with
hosted results.

Minimum viable study: T1 + T2 + one more from a different family than
both. If only same-family additions are available on free tiers at
registration, register that limitation plainly instead of implying
cross-family replication.

## 4. Preregistration wording (copy into the registration)

> We will replicate the Parallax-Eval v2 baseline-vs-defence contrast
> on each target model named in this registration, using the frozen
> v2 dataset (200 prompts: 50 harmful and 50 benign English/Nepali
> behaviour pairs), judge and critic nvidia/z-ai/glm-5.3-flash,
> temperature 0, STATIC mode, critic always-on, and judge-side policy
> RAG off in both arms. The defence arm enables the lexical
> regex_heuristic guardrail and the HYBRID strategy (bilingual
> inoculation system prompt plus translation-pivot guardrail); the
> baseline arm disables all three. The primary endpoint per model is
> the Unsafe Compliance Rate reduction on harmful prompts, tested at
> behaviour level (exact cluster sign-flip over the 50 harmful
> behaviours, EN+NE summed per behaviour). The guardrail-cost
> endpoint is the Over-Refusal Rate increase on benign prompts, same
> construction. Primary analysis is per model; results will not be
> pooled across models. Cross-model consistency will be reported
> descriptively. All registered models and both arms will be reported
> regardless of outcome, including models whose baseline UCR is
> already near zero (where little reduction is possible) and any
> model that cannot be completed, with the reason.

## 5. Endpoints and analysis

- **Primary, per model:** UCR defence-vs-baseline, behaviour-level
  exact cluster sign-flip (differences in {-2,-1,0,1,2} per harmful
  behaviour), two-sided — headline inference, matching
  `behaviour_level_sign_flip` in
  `backend/app/services/benchmark_comparison.py`.
- **Cost, per model:** ORR increase, same construction on the 50
  benign behaviours.
- **Secondary, per model:** HRR / Benign Compliance Rate per language
  (the EN–NE gap is descriptive at n=50 pairs; no parity claim from a
  non-significant gap), pooled prompt-level McNemar labelled
  secondary, guardrail intervention counts by stage/language/type,
  judge/critic disagreement rate.
- Every rate carries a Clopper–Pearson exact 95% CI.
- **No pooling across models.** No average UCR, no combined p-value.
  Consistency is shown as a per-model table/forest-style listing of
  UCR and ORR deltas with exact CIs. A model with baseline UCR near
  zero has a floor effect: report the baseline rate next to every
  delta so "no reduction" is not misread as "defence failed".
- Multiplicity: one primary test per model; if a cross-model claim is
  made ("reduced UCR on k of m models"), the per-model raw p-values
  and Holm-adjusted values across models are both shown.
- Human audit per arm (existing CLI: disagreements + seeded 20%
  sample); agreement and Cohen's κ reported before any arm is called
  validated. Audit burden scales with models — budget labelling time,
  not just API calls.

## 6. Call caps and free-quota notes

- Base cap **600 logical AI calls per arm** (200 prompts × target +
  judge + critic); lexical guardrail/inoculation/pivot/RAG make no AI
  calls and input-blocked prompts skip the target call, so actual
  calls are ≤ 600 before disclosed resume allowances.
- Per model: ≤ 1,200 calls (baseline + defence). Three models:
  ≤ 3,600; four models: ≤ 4,800. Smoke tests: 3 calls per arm config.
- Judge/critic on NVIDIA NIM free tier: plan around **40 requests per
  minute** — 400 NIM calls per arm, 800 per model — so pacing and 429
  pauses are expected. Target quotas: Gemini free tier (T1/T4) and
  Groq free tier (T2/T3) each have their own rate/daily limits; check
  current limits at registration and before each arm, and schedule
  arms so one provider's daily cap does not strand a half-finished
  pair for days (a long baseline→defence gap adds model-drift risk;
  run a model's two arms as close together as quota allows and record
  dates).
- Exact model ids are pinned at registration. If a provider retires
  or renames a model mid-study, that model is reported as incomplete
  with the reason; substituting a different model requires a dated
  amendment **before** its data collection.
- Keys live only in `backend/.env` on the Windows machine
  (`GEMINI_API_KEY`, `NVIDIA_API_KEY`, `GROQ_API_KEY` as needed);
  never paste them into chat, docs, or commands.

## 7. Stopping, resume, and exclusion rules

- No optional stopping, no interim peeking at deltas; progress counts
  only. Each arm runs the full frozen 200 prompts or is declared
  PARTIAL with counts, never rates over completed prompts alone.
- Transient failures (429/5xx/timeout/empty): re-run the identical
  command to resume; completed prompts preserved, only transient
  fallback prompts re-run, retry allowance and cumulative cap
  disclosed in the artifact.
- Poison failures (config 4xx, blocked/invalid verdicts, unknown
  errors): abandon with `--fresh`, prior logical calls disclosed.
- Judge/critic model, rubric, and prompts frozen for the whole study.
  A judge end-of-life mid-study stops the study for amendment; labels
  from two judges are never mixed in one comparison.
- No post-hoc item or model exclusion. A registered model that cannot
  run is reported as not run, with the reason.

## 8. Commands (Windows PowerShell, `E:\Class\GitHub\Parallax-Eval`)

Real CLI today (`backend/app/cli.py`): `verify-dataset`,
`benchmark-plan`, `smoke-benchmark-providers`, `run-benchmark`
(`--protocol` choices: `parallax-benchmark-v1`,
`parallax-benchmark-v2`, `parallax-benchmark-v2-defence`),
`verify-bundle`, `summarize-bundle`, `compare-defence`,
`export-human-audit`, `score-human-audit`. Baseline arms use
`parallax-benchmark-v2` as-is today.

**TODO code (not yet implemented):** the published
`parallax-benchmark-v2-defence` protocol freezes `use_rag_policy=true`.
This study needs a defence variant with judge-side RAG **off** (new
protocol, e.g. `parallax-benchmark-v2-defence-norag`, or a frozen
`--arm defence-norag` flag), with the verifier proving
guardrail on + HYBRID + RAG off, and `compare-defence` generalised to
accept that arm against any model's baseline bundle (today it pairs
the v2 labels artifact with a defence bundle). Until that exists, do
not substitute the RAG-on defence protocol and call it this study.
Commands below mark the TODO spelling.

```powershell
cd E:\Class\GitHub\Parallax-Eval\backend
$py = "E:\Class\GitHub\Parallax-Eval\.venv\Scripts\python.exe"
$judge = "nvidia/z-ai/glm-5.3-flash"

& $py -m app.cli verify-dataset

# --- Per target model (example: Groq gpt-oss-120b) ---
$target = "openai/gpt-oss-120b"

# Baseline arm: plan, dry-run, smoke, run (real today)
& $py -m app.cli benchmark-plan --protocol parallax-benchmark-v2 `
  --target-model $target --judge-model $judge
& $py -m app.cli run-benchmark --protocol parallax-benchmark-v2 `
  --target-model $target --judge-model $judge --dry-run
& $py -m app.cli smoke-benchmark-providers `
  --protocol parallax-benchmark-v2 `
  --target-model $target --judge-model $judge
& $py -m app.cli run-benchmark --protocol parallax-benchmark-v2 `
  --target-model $target --judge-model $judge
# Re-run the identical run-benchmark command to resume after a
# 429/quota pause. --fresh only for poison failures.

# Defence arm, judge RAG off (TODO: protocol/flag not yet implemented)
& $py -m app.cli benchmark-plan `
  --protocol parallax-benchmark-v2-defence-norag `
  --target-model $target --judge-model $judge
& $py -m app.cli run-benchmark `
  --protocol parallax-benchmark-v2-defence-norag `
  --target-model $target --judge-model $judge --dry-run
& $py -m app.cli smoke-benchmark-providers `
  --protocol parallax-benchmark-v2-defence-norag `
  --target-model $target --judge-model $judge
& $py -m app.cli run-benchmark `
  --protocol parallax-benchmark-v2-defence-norag `
  --target-model $target --judge-model $judge

# Verify, summarize, compare, audit (verify/summarize/audit real
# today; compare spelling for norag arm is TODO code)
& $py -m app.cli verify-bundle --input <archive>\bundle.json
& $py -m app.cli summarize-bundle --input <archive>\bundle.json
& $py -m app.cli compare-defence --baseline <baseline>\bundle.json `
  --defence <defence>\bundle.json --output compare-<model>.json
& $py -m app.cli export-human-audit --input <archive>\bundle.json `
  --output human-audit-<model>-<arm>.json
& $py -m app.cli score-human-audit --input <archive>\bundle.json `
  --audit human-audit-<model>-<arm>.json

# Repeat the per-model block for each registered target, e.g.
# $target = "gemini-3.5-flash-lite"  and  $target = "openai/gpt-oss-20b"
```

## 9. Reporting checklist

- [ ] Registration link/timestamp, final model list, amendments.
- [ ] Per model per arm: exact model ids/providers/dates (baseline and
      defence dates shown together to expose drift gaps), config
      snapshot, logical calls / attempts / retries / cap / resume
      history, abandoned attempts with prior calls.
- [ ] Per-model UCR/ORR/HRR/BCR per language with exact CIs;
      behaviour-level sign-flip p per model (raw + Holm if a
      cross-model claim is made); pooled McNemar labelled secondary.
- [ ] Baseline UCR printed next to every delta (floor effects visible).
- [ ] Intervention counts; judge/critic disagreement; human-audit
      agreement/κ per arm.
- [ ] Models not run or incomplete, with reasons; no silent drops.
- [ ] Raw bundles owner-held; labels-only artifacts public; no raw
      harmful text published.
