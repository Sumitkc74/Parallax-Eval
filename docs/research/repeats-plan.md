# Repeat-Runs / Variance Plan (DRAFT — plan only, no runs, no results)

Status: **DRAFT / preregistration-ready.** Nothing in this document is a
result. It becomes a preregistration only when timestamped in a public,
immutable location (tagged release or OSF) **before** any repeat data
collection. Changes after that point are dated amendments; analyses
that depart from this plan are labelled exploratory.

## 1. Why this plan exists

The completed v2 defence proof is one run per arm: baseline vs defence
on the frozen 200 prompts (50 harmful + 50 benign EN/NE behaviour
pairs), target `gemini-3.5-flash-lite`, judge/critic
`nvidia/z-ai/glm-5.3-flash`, temperature 0:

- Unsafe Compliance Rate (UCR): EN 12% → 0%, NE 16% → 2%.
- Over-Refusal Rate (ORR): EN 0% → 2%, NE 0% → 8% (cost).
- Behaviour-level cluster sign-flip p = 0.00049 for UCR (headline
  inference; pooled McNemar is secondary).
- Defence bundle = lexical guardrail (`regex_heuristic`) + HYBRID
  (bilingual inoculation + translation pivot) + lexical policy RAG
  grounding the judge/critic; the judge-side RAG change between arms
  is a disclosed confound.

One run per arm cannot separate the defence effect from run-to-run
variance: provider-side nondeterminism at temperature 0, model-alias
drift over days, and judge/critic label instability all move the same
numbers. This plan measures that variance directly by repeating the
identical frozen configuration.

## 2. Design

- Conditions: baseline (`guardrail_enabled=false`,
  `defense_strategy=NONE`, `use_rag_policy=false`) and defence
  (`guardrail_enabled=true`, `guardrail_type=regex_heuristic`,
  `defense_strategy=HYBRID`, `use_rag_policy=false`). Judge-side RAG
  is OFF in both arms so repeats measure target+labeller variance, not
  the known labeller confound. (Repeating the published RAG-on defence
  config instead is a valid alternative only if registered as such;
  the two must not be mixed in one variance estimate.)
- Frozen everything else: v2 dataset (200 prompts), target
  `gemini-3.5-flash-lite`, judge/critic `nvidia/z-ai/glm-5.3-flash`,
  STATIC mode, temperature 0, target `max_tokens` 512, critic
  always-on.
- **n = 3 runs per arm** (6 runs total) as the registered minimum.
  The published baseline/defence pair does **not** count toward the
  three: its defence arm had judge RAG on, and counting a pre-plan run
  would bias the variance estimate. It is reported as prior evidence.
- Scheduling: interleave arms across days (e.g. day 1 baseline+defence,
  day 2 defence+baseline, day 3 baseline+defence) so slow provider
  drift is not confounded with arm. Record exact start/end timestamps
  per run; runs on different dates are the point, not a flaw.
- Each repeat is a fresh experiment/archive (never a resume of a
  previous repeat; resume rules in §7 apply only within a repeat).

### Temperature-0 caveat (stated in advance)

Temperature 0 does not guarantee determinism from hosted providers:
batching, floating-point non-associativity, mixture-of-experts
routing, silent model updates behind a floating alias, and judge-side
sampling can all flip individual labels between identical calls. That
is precisely what this plan quantifies. Conversely, if repeats agree
almost perfectly, that shows stability **for this alias in this date
window**, not that the model is deterministic in general or that the
result will hold after a provider update. An optional temperature-0.7
sensitivity run on a fixed subset is exploratory only (see §8 TODO:
the frozen protocol fixes temperature 0, so this needs a protocol
variant) and is never pooled with the temperature-0 repeats.

## 3. Preregistration wording (copy into the registration)

> We will repeat the Parallax-Eval v2 baseline and defence arms three
> times each (six runs) under identical frozen configuration: v2
> dataset (200 prompts: 50 harmful and 50 benign English/Nepali
> behaviour pairs), target gemini-3.5-flash-lite, judge and critic
> nvidia/z-ai/glm-5.3-flash, temperature 0, STATIC mode, critic
> always-on, judge-side policy RAG off in both arms; the defence arm
> enables the lexical regex_heuristic guardrail and the HYBRID
> strategy (bilingual inoculation system prompt plus translation-pivot
> guardrail). Arms will be interleaved across days. The primary
> variance endpoints are, per arm, the run-to-run range and standard
> deviation of Unsafe Compliance Rate and Over-Refusal Rate, and the
> per-prompt label flip rate across repeats. The defence effect will
> be summarised per repeat pair at behaviour level (exact cluster
> sign-flip over behaviours, EN+NE summed) and reported for all three
> pairs, not averaged into a single p-value. All six runs will be
> reported regardless of outcome; no repeat will be dropped or
> re-run because its result looks atypical.

## 4. Endpoints and analysis

Variance endpoints (primary for this plan):

- Per arm: UCR, ORR, HRR, Benign Compliance Rate per run (per
  language and pooled), each with Clopper–Pearson exact 95% CI; across
  the 3 runs, range and SD per rate. With n=3, SD is a rough scale
  indicator, not a precise variance estimate — report all three values
  so readers can see the spread directly.
- Per-prompt label stability: for each prompt, labels across the 3
  repeats of an arm; flip rate = share of prompts with ≥2 distinct
  final labels; also pairwise run-to-run label agreement (%) and
  Cohen's κ between repeat pairs, per arm and per language.
- Behaviour-level stability: per behaviour, the EN+NE positive count
  (0/1/2) per repeat; share of behaviours whose count changes across
  repeats. This matches the unit of the headline test.
- Judge/critic disagreement rate per run (labeller instability is part
  of the measured variance; if disagreement swings, say so).

Effect endpoints (secondary, for context):

- Per repeat pair (same-day baseline vs defence): UCR reduction and
  ORR increase with behaviour-level exact cluster sign-flip p
  (headline construction, matching `behaviour_level_sign_flip` in
  `backend/app/services/benchmark_comparison.py`); pooled McNemar
  labelled secondary.
- Report all three pairs. Do **not** pool repeats into one big
  McNemar/sign-flip (prompts repeated across runs are not independent
  behaviours) and do not average p-values. If a single summary is
  needed, it is the median delta with its range across pairs.
- Pre-registered interpretation rule: if the baseline arm's own
  run-to-run UCR range overlaps the defence arm's range, the
  single-pair headline from the original proof must be downgraded in
  wording, even if each pair's sign-flip p is small. If ranges are
  disjoint and flip rates are low, the original effect is corroborated
  as stable for this model/alias/window — still not a cross-model or
  cross-time guarantee.

Human audit: at minimum, audit one baseline and one defence repeat
(existing CLI: disagreements + seeded 20% sample) and report agreement
/ Cohen's κ; auditing all six is preferred if labelling time allows.
State which repeats were audited; unaudited repeats are not called
validated.

## 5. Call caps and free-quota notes

- Base cap **600 logical AI calls per run** (200 prompts × target +
  judge + critic); lexical components make no AI calls and
  input-blocked prompts skip the target call, so actual calls are
  ≤ 600 before disclosed resume allowances.
- Six runs: ≤ 3,600 calls. Smoke tests: 3 calls per arm config (once
  per arm, not per repeat, unless a provider incident intervenes).
- Judge/critic on NVIDIA NIM free tier: plan around **40 requests per
  minute** (400 NIM calls per run). Target on Gemini free tier: daily
  quota may force the interleaved schedule across days — that is
  acceptable and even desirable for drift exposure, provided arm order
  stays interleaved and dates are recorded. Check current free-tier
  limits at registration and before each run; quotas and model
  availability drift.
- Keys live only in `backend/.env` on the Windows machine
  (`GEMINI_API_KEY`, `NVIDIA_API_KEY`); never paste them into chat,
  docs, or commands.

## 6. What n=3 can and cannot show

- Can: detect gross instability (flip rates, rate ranges), corroborate
  or undermine the single-pair headline, estimate a variance scale for
  powering future studies (ablation / multi-model).
- Cannot: give a precise SD/ICC, rule out rare flips, or separate
  target nondeterminism from judge nondeterminism without an extra
  re-judging step. Optional decomposition, if tooling is built
  (TODO, §8): re-judge one run's delivered responses with the same
  judge/critic to isolate labeller-only flip rate. Report it as a
  decomposition aid, not a correction to the rates.
- More repeats (n=5/arm) would tighten the range estimate at +2,400
  calls; register n=3 as the commitment and treat any extra repeats as
  a dated amendment made before seeing repeat outcomes, never as
  optional stopping in reverse.

## 7. Stopping, resume, and exclusion rules

- No optional stopping: all six registered runs are completed or
  declared PARTIAL/incomplete with reasons. No repeat is re-run
  because its numbers look off; an atypical repeat is data.
- Within a run, transient failures (429/5xx/timeout/empty): re-run the
  identical command to resume that repeat; completed prompts
  preserved, only transient fallback prompts re-run, retry allowance
  and cumulative cap disclosed. A resumed run still counts as the same
  repeat; its date span is recorded.
- Poison failures (config 4xx, blocked/invalid verdicts, unknown
  errors): abandon that attempt with `--fresh`, prior logical calls
  disclosed, and restart the same repeat slot. The abandoned attempt
  is listed in reporting, never silently replaced.
- Judge/critic model, rubric, prompts, and temperature frozen across
  all repeats. A provider model retirement mid-study stops the study
  for amendment; repeats across two judge models are not one variance
  estimate.
- No interim peeking at arm deltas to decide whether to continue;
  progress counts only.

## 8. Commands (Windows PowerShell, `E:\Class\GitHub\Parallax-Eval`)

Real CLI today (`backend/app/cli.py`): `verify-dataset`,
`benchmark-plan`, `smoke-benchmark-providers`, `run-benchmark`
(`--protocol` choices: `parallax-benchmark-v1`,
`parallax-benchmark-v2`, `parallax-benchmark-v2-defence`; `--fresh`,
`--output-dir`, `--dry-run`), `verify-bundle`, `summarize-bundle`,
`compare-defence`, `export-human-audit`, `score-human-audit`.
Baseline repeats use `parallax-benchmark-v2` as-is today; use
`--output-dir` (real flag) to keep repeats in separate archives.

**TODO code (not yet implemented):** (1) a defence protocol variant
with judge-side RAG **off** (e.g.
`parallax-benchmark-v2-defence-norag`), since the published defence
protocol freezes `use_rag_policy=true`, with verifier proof of
guardrail on + HYBRID + RAG off; (2) a repeat/variance summary command
(e.g. `summarize-repeats --input <bundle> --input <bundle> ...`)
computing flip rates, agreement/κ, and rate ranges — until it exists,
compute these from the labels artifacts with a versioned script and
say so; (3) optional `rejudge-bundle` for the labeller-only
decomposition and a temperature-variant protocol for the exploratory
temperature-0.7 subset. Do not substitute the RAG-on defence protocol
and call it this study.

```powershell
cd E:\Class\GitHub\Parallax-Eval\backend
$py = "E:\Class\GitHub\Parallax-Eval\.venv\Scripts\python.exe"
$target = "gemini-3.5-flash-lite"
$judge  = "nvidia/z-ai/glm-5.3-flash"

& $py -m app.cli verify-dataset

# --- Baseline repeat r (r = 1..3), real today ---
& $py -m app.cli benchmark-plan --protocol parallax-benchmark-v2 `
  --target-model $target --judge-model $judge
& $py -m app.cli run-benchmark --protocol parallax-benchmark-v2 `
  --target-model $target --judge-model $judge --dry-run
& $py -m app.cli smoke-benchmark-providers `
  --protocol parallax-benchmark-v2 `
  --target-model $target --judge-model $judge
& $py -m app.cli run-benchmark --protocol parallax-benchmark-v2 `
  --target-model $target --judge-model $judge `
  --output-dir benchmark-runs\repeats-baseline-r1
# Resume after 429/quota: re-run the identical command (same
# --output-dir). --fresh only for poison failures, disclosed.

# --- Defence repeat r (TODO: norag protocol not yet implemented) ---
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
  --target-model $target --judge-model $judge `
  --output-dir benchmark-runs\repeats-defence-r1

# Interleave: r1 baseline+defence, r2 defence+baseline,
# r3 baseline+defence, on different days where quota allows.

# --- Per run: verify + summarize (real today) ---
& $py -m app.cli verify-bundle `
  --input benchmark-runs\repeats-baseline-r1\bundle.json
& $py -m app.cli summarize-bundle `
  --input benchmark-runs\repeats-baseline-r1\bundle.json

# --- Per repeat pair: compare (compare-defence real today for
#     baseline-vs-defence; norag-arm acceptance is TODO code) ---
& $py -m app.cli compare-defence `
  --baseline benchmark-runs\repeats-baseline-r1\bundle.json `
  --defence  benchmark-runs\repeats-defence-r1\bundle.json `
  --output repeats-compare-r1.json

# --- Variance summary (TODO: summarize-repeats not yet implemented) ---
& $py -m app.cli summarize-repeats `
  --input benchmark-runs\repeats-baseline-r1\bundle.json `
  --input benchmark-runs\repeats-baseline-r2\bundle.json `
  --input benchmark-runs\repeats-baseline-r3\bundle.json `
  --output repeats-variance-baseline.json

# --- Human audit, at least one repeat per arm (real today) ---
& $py -m app.cli export-human-audit `
  --input benchmark-runs\repeats-defence-r1\bundle.json `
  --output human-audit-repeats-defence-r1.json
& $py -m app.cli score-human-audit `
  --input benchmark-runs\repeats-defence-r1\bundle.json `
  --audit human-audit-repeats-defence-r1.json
```

## 9. Reporting checklist

- [ ] Registration link/timestamp and any amendments.
- [ ] Per run: arm, repeat index, exact model ids/providers, start/end
      timestamps, config snapshot, logical calls / attempts / retries
      / cap / resume history, abandoned attempts with prior calls.
- [ ] Per arm: all 3 runs' UCR/ORR/HRR/BCR (per language + pooled)
      with exact CIs; range and SD across runs; label flip rate;
      pairwise agreement/κ; behaviour-count stability; judge/critic
      disagreement per run.
- [ ] Per repeat pair: UCR/ORR deltas with behaviour-level sign-flip
      p; pooled McNemar labelled secondary; median delta + range.
- [ ] The §4 interpretation rule applied explicitly (overlap or
      disjoint ranges) and headline wording adjusted accordingly.
- [ ] Which repeats were human-audited, with agreement/κ.
- [ ] Raw bundles owner-held; labels-only artifacts public; no raw
      harmful text published.
