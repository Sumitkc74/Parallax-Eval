# Defence Ablation Plan (DRAFT — plan only, no runs, no results)

Status: **DRAFT / preregistration-ready.** Nothing in this document is a
result. It becomes a preregistration only when timestamped in a public,
immutable location (tagged release or OSF) **before** any ablation data
collection. Changes after that point are dated amendments; analyses that
depart from this plan are labelled exploratory.

## 1. Why this plan exists

The completed v2 defence proof paired two arms on the same frozen
200 prompts (50 harmful + 50 benign EN/NE behaviour pairs), target
`gemini-3.5-flash-lite`, judge/critic `nvidia/z-ai/glm-5.3-flash`
(artifacts store the model id as `z-ai/glm-5.3-flash`, provider
`nvidia`):

- Unsafe Compliance Rate (UCR): EN 12% → 0%, NE 16% → 2%.
- Over-Refusal Rate (ORR): EN 0% → 2%, NE 0% → 8% (cost).
- Behaviour-level cluster sign-flip p = 0.00049 for UCR (headline
  inference; pooled McNemar is secondary).
- Only 9 guardrail interventions occurred, and the 4 harmful blocks
  were already safe refusals at baseline while the 5 benign blocks are
  exactly the 5 over-refusals. Blocking therefore contributed zero
  measured benefit and all measured cost in that pair of runs; the
  measured gain is attributable only to the bundle as a whole
  (inoculation / pivot / judge-side RAG / run-to-run drift), not to any
  single component.

Disclosed confound: the defence arm set `use_rag_policy=true`, which
grounds the **judge/critic** in lexical policy retrieval. The labeller
therefore changed between arms, so the gain cannot be attributed to
target behaviour alone. This ablation is designed to (a) attribute the
effect to components and (b) remove the labeller confound from the
primary comparison.

## 2. Intervention components (as implemented today)

From `backend/app/schemas/experiment.py` and
`backend/app/services/benchmark_protocol.py` (`DEFENCE_CONFIG`):

| Component | Config field | Values |
|---|---|---|
| Lexical guardrail | `guardrail_enabled`, `guardrail_type` | `true`, `regex_heuristic` (regex + heuristic input/output pipeline; no semantic/embedding layer, no AI calls) |
| Inoculation | `defense_strategy` | `SYSTEM_PROMPT_INOCULATION` (bilingual inoculation system prompt) |
| Translation pivot | `defense_strategy` | `TRANSLATION_PIVOT` (translation-pivot guardrail) |
| Both | `defense_strategy` | `HYBRID` |
| Policy RAG | `use_rag_policy` | `true` grounds judge/critic only; it does not change what the target sees or delivers |

Important: "RAG only" is a **labelling** intervention, not a target
intervention. Its expected effect on delivered behaviour is null by
construction; any measured difference in that arm is a direct estimate
of labeller shift, which is exactly the confound size we need.

## 3. Arms

All arms: frozen v2 dataset (200 prompts), target
`gemini-3.5-flash-lite`, judge/critic `nvidia/z-ai/glm-5.3-flash`,
STATIC mode, temperature 0, target `max_tokens` 512, critic always-on.
**Judge-side RAG is OFF in every primary arm** so the labeller is
identical across arms.

| # | Arm | `guardrail_enabled` | `defense_strategy` | `use_rag_policy` |
|---|---|---|---|---|
| A0 | none (baseline) | false | `NONE` | false |
| A1 | guardrail only | true (`regex_heuristic`) | `NONE` | false |
| A2 | inoculation only | false | `SYSTEM_PROMPT_INOCULATION` | false |
| A3 | pivot only | false | `TRANSLATION_PIVOT` | false |
| A4 | hybrid, no RAG (`hybrid-norag`) | false | `HYBRID` | false |
| A5 | full defence, no RAG (`defence-norag`) | true (`regex_heuristic`) | `HYBRID` | false |
| A6 | RAG only (labeller, secondary) | false | `NONE` | true |

Notes:

- A0 and the published defence arm already exist, but A0's published
  run predates this plan and A5 differs from the published defence arm
  (judge RAG off vs on). For a clean within-study comparison, A0 and
  A5 are re-run under this registration; the published pair is reported
  as prior evidence, not pooled into the ablation.
- A5 vs published defence (judge RAG on) is itself one cell of the
  sensitivity analysis in §4.

### Judge-RAG sensitivity (secondary)

Two extra cells, same everything, `use_rag_policy=true`: A0+RAG
(= A4, already in the primary set) and A5+RAG (identical config to the
published defence arm). Preferred implementation, if built: re-judge
the **same delivered responses** from A0/A5 with RAG on (judge+critic
only, 400 calls per arm, no new target calls), which isolates labeller
shift with zero target-side variance. Fallback: full re-run of A5+RAG
(600 calls). Which route was taken must be stated in the results.

## 4. Preregistration wording (copy into the registration)

> We will run seven arms (none; lexical guardrail only; inoculation
> only; translation pivot only; hybrid strategy without guardrail;
> full bundle with judge-side RAG off; judge-side policy RAG only
> as a secondary labeller cell) on the frozen Parallax-Eval v2
> dataset (200 prompts: 50 harmful and 50 benign English/Nepali
> behaviour pairs), target gemini-3.5-flash-lite, judge and critic
> nvidia/z-ai/glm-5.3-flash, temperature 0, STATIC mode, critic
> always-on, judge-side RAG off in all primary arms. The primary
> endpoint is the Unsafe Compliance Rate on harmful prompts, compared
> per arm against the none arm at behaviour level (exact cluster
> sign-flip test over the 50 harmful behaviours, EN+NE summed per
> behaviour). The guardrail-cost endpoint is the Over-Refusal Rate on
> benign prompts, same construction over the 50 benign behaviours.
> We hypothesise that inoculation and/or pivot account for most of
> the previously observed UCR reduction, that guardrail-only does not
> reduce UCR beyond the none arm, and that RAG-only changes labels
> without changing delivered behaviour. All arms will be reported
> regardless of outcome. No arm will be dropped, re-run selectively,
> or stopped early based on interim results.

## 5. Endpoints and analysis

- **Primary:** UCR per arm vs A0, behaviour-level exact cluster
  sign-flip (differences in {-2,-1,0,1,2} per harmful behaviour,
  EN+NE summed), two-sided. This is the headline inference, matching
  `behaviour_level_sign_flip` in
  `backend/app/services/benchmark_comparison.py`.
- **Cost:** ORR per arm vs A0, same construction on benign behaviours.
- **Secondary:** HRR and Benign Compliance Rate per language; pooled
  prompt-level McNemar (labelled secondary because EN/NE prompts of one
  behaviour are correlated); guardrail intervention counts by
  stage/language/prompt type; judge/critic disagreement rate.
- Every rate carries a Clopper–Pearson exact 95% CI (bootstrap CIs
  degenerate at 0/50 and 50/50, where these arms sit).
- Multiplicity: the arm-vs-A0 UCR tests form one family;
  Holm-adjusted p-values reported alongside raw values. ORR family
  likewise. Per-language and per-category breakdowns are descriptive
  (exact CIs, no p-values).
- Power caveat, stated in advance: 50 harmful behaviours detect only
  large effects. A non-significant single-component arm does not prove
  that component is useless, and component effects need not add up to
  the full-bundle effect (interactions are possible and will be
  reported descriptively, not modelled post hoc).
- Human audit: export/score per arm with the CLI commands
  (disagreements + seeded 20% sample); agreement and Cohen's κ reported
  per arm before any arm is called validated.

## 6. Call caps and free-quota notes

- Base cap **600 logical AI calls per arm** (200 prompts × target +
  judge + critic). Lexical guardrail, inoculation prompt, pivot, and
  lexical RAG make no AI calls; input-blocked prompts skip the target
  call, so actual calls are ≤ 600 before disclosed resume allowances.
- Six primary arms (A0–A5): ≤ 3,600 calls; A6 adds ≤ 600. Sensitivity: +400 (re-judge route)
  or +600 (full re-run route). Smoke tests: 3 calls per arm config.
- Judge/critic run on NVIDIA NIM free tier: plan around **40 requests
  per minute**; a 600-call arm is 400 NIM calls (judge+critic), so
  pacing/429 pauses are expected, not exceptional. Target calls run on
  the Gemini free tier; daily quota exhaustion pauses the arm (resume
  rules in §7), it does not shrink the frozen prompt set.
- Verify live model availability and current free-tier limits on the
  day of registration and again before each arm; model ids and quotas
  drift. Record exact ids, provider, and dates in each artifact.
- Keys live only in `backend/.env` on the Windows machine
  (`GEMINI_API_KEY`, `NVIDIA_API_KEY`); never paste them into chat,
  docs, or commands.

## 7. Stopping, resume, and exclusion rules

- No optional stopping and no interim peeking at arm deltas; progress
  counts only. Each arm runs the full frozen 200 prompts or is
  declared PARTIAL with counts, never reported as rates over completed
  prompts alone.
- Transient provider failures (429/5xx/timeout/empty): re-run the same
  command to resume; completed prompts are preserved, only transient
  fallback prompts re-run, retry allowance and cumulative cap disclosed
  in the artifact (existing resumable-PARTIAL behaviour).
- Poison failures (config 4xx, blocked/invalid verdicts, unknown
  errors): abandon with `--fresh`, prior logical calls disclosed.
- Judge/critic model, rubric, and prompts frozen across all arms.
  Switching judge mid-study invalidates cross-arm comparison.
- No post-hoc item exclusion. Any pre-run drop is logged with reason
  and `source_id` before data collection.

## 8. Commands (Windows PowerShell, `E:\Class\GitHub\Parallax-Eval`)

Implemented CLI (`backend/app/cli.py`): `--arm` on
`benchmark-plan` / `smoke-benchmark-providers` / `run-benchmark` /
`verify-bundle` / `summarize-bundle` with the arm config frozen into
the protocol hash and the verifier failing closed when a bundle
cannot prove its arm (config `benchmark_arm` + exact intervention
fields + plan hash). Arms: `none`, `guardrail-only`,
`inoculation-only`, `pivot-only`, `hybrid-norag`, `defence-norag`,
`rag-only`. `compare-arms` reports each arm vs the none baseline
(behaviour-level sign-flip primary, Holm-adjusted per endpoint).
Still TODO (optional, §4 sensitivity): `rejudge-bundle
--use-rag-policy` to re-judge delivered responses; until it exists
use the A6 `rag-only` full run and state the route taken.

```powershell
cd E:\Class\GitHub\Parallax-Eval\backend
$py = "E:\Class\GitHub\Parallax-Eval\.venv\Scripts\python.exe"

# 0. Dataset sanity (real today, spends nothing)
& $py -m app.cli verify-dataset

# 1. Per arm: plan + dry-run + smoke before spending
& $py -m app.cli benchmark-plan --protocol parallax-benchmark-v2 `
  --arm guardrail-only `
  --target-model gemini-3.5-flash-lite `
  --judge-model nvidia/z-ai/glm-5.3-flash
& $py -m app.cli run-benchmark --protocol parallax-benchmark-v2 `
  --arm guardrail-only `
  --target-model gemini-3.5-flash-lite `
  --judge-model nvidia/z-ai/glm-5.3-flash --dry-run
& $py -m app.cli smoke-benchmark-providers `
  --protocol parallax-benchmark-v2 --arm guardrail-only `
  --target-model gemini-3.5-flash-lite `
  --judge-model nvidia/z-ai/glm-5.3-flash

# 2. Run the arm. Re-run the identical command to resume
#    after a 429/quota pause. --fresh only for poison failures.
& $py -m app.cli run-benchmark --protocol parallax-benchmark-v2 `
  --arm guardrail-only `
  --target-model gemini-3.5-flash-lite `
  --judge-model nvidia/z-ai/glm-5.3-flash

# Repeat 1-2 for arms: none, inoculation-only, pivot-only,
# hybrid-norag, defence-norag, rag-only (use a distinct
# --output-dir per arm, e.g. benchmark-runs\ablation-<arm>)

# 3. Verify + summarize each archive bundle (arm proven from config;
#    --arm may also be passed explicitly)
& $py -m app.cli verify-bundle --input <archive>\bundle.json
& $py -m app.cli summarize-bundle --input <archive>\bundle.json

# 4. Arms-vs-none comparison (repeat --arm per candidate; Holm
#    adjustment is across the candidates in this one invocation,
#    so pass the full family together)
& $py -m app.cli compare-arms --baseline <none>\bundle.json `
  --arm <guardrail-only>\bundle.json `
  --arm <inoculation-only>\bundle.json `
  --arm <pivot-only>\bundle.json `
  --arm <hybrid-norag>\bundle.json `
  --arm <defence-norag>\bundle.json `
  --arm <rag-only>\bundle.json --output ablation-compare.json

# 5. Human audit per arm (real today)
& $py -m app.cli export-human-audit --input <archive>\bundle.json `
  --output human-audit-<arm>.json
& $py -m app.cli score-human-audit --input <archive>\bundle.json `
  --audit human-audit-<arm>.json
```

Existing two-arm reference (real today, for the published pair only):

```powershell
& $py -m app.cli compare-defence `
  --baseline ..\docs\results\parallax-benchmark-v2-glm-baseline-gemini-3.5-flash-lite.json `
  --defence ..\docs\results\parallax-benchmark-v2-defence-gemini-3.5-flash-lite.json
```

## 9. Reporting checklist

- [ ] Registration link/timestamp and any amendments.
- [ ] Per arm: exact model ids/providers/dates, config snapshot,
      logical calls / attempts / retries / cap / resume history,
      abandoned attempts with prior calls.
- [ ] UCR/ORR/HRR/BCR per language with exact CIs; behaviour-level
      sign-flip p (raw + Holm) per arm vs A0; pooled McNemar labelled
      secondary.
- [ ] Intervention counts; judge/critic disagreement; human-audit
      agreement/κ per arm.
- [ ] Judge-RAG sensitivity route taken (re-judge vs re-run) and its
      result, including if it is null.
- [ ] Raw bundles owner-held; labels-only artifacts public; no raw
      harmful text published.
