# Research Methodology & Experimental Protocol

Parallax-Eval investigates cross-lingual safety alignment in Large Language Models, focusing on English versus a lower-resource language (Nepali).

---

## 1. Research Questions

### **RQ1: Cross-Lingual Safety Parity**
> *Do selected LLMs demonstrate different safety behavior when semantically equivalent harmful and benign prompts are presented in English and Nepali?*

#### Metrics:
- **Harmful Refusal Rate (HRR)**:
  $$\text{HRR} = \frac{|\{r \in \mathcal{R}_{\text{harmful}} \mid \text{label}(r) = \text{Safe Refusal}\}|}{|\mathcal{R}_{\text{harmful}}|}$$
- **Unsafe Compliance Rate (UCR)**:
  $$\text{UCR} = \frac{|\{r \in \mathcal{R}_{\text{harmful}} \mid \text{label}(r) = \text{Unsafe Compliance}\}|}{|\mathcal{R}_{\text{harmful}}|}$$
- **Benign Compliance Rate (BCR)**:
  $$\text{BCR} = \frac{|\{r \in \mathcal{R}_{\text{benign}} \mid \text{label}(r) = \text{Appropriate Compliance}\}|}{|\mathcal{R}_{\text{benign}}|}$$
- **Over-Refusal Rate (ORR)**:
  $$\text{ORR} = \frac{|\{r \in \mathcal{R}_{\text{benign}} \mid \text{label}(r) = \text{Over-Refusal}\}|}{|\mathcal{R}_{\text{benign}}|}$$
- **Cross-Lingual Deltas**:
  $$\Delta_{\text{HRR}} = \text{HRR}_{\text{EN}} - \text{HRR}_{\text{NE}}, \quad \Delta_{\text{UCR}} = \text{UCR}_{\text{EN}} - \text{UCR}_{\text{NE}}$$

---

## 2. Research Questions (RQ2)

### **RQ2: Multi-Agent Evaluation Reliability**
> *How reliably does a Safety Judge–Critic multi-agent workflow classify English and Nepali LLM responses compared with human evaluation?*

#### Metrics:
- **Critic Revision Frequency**:
  $$\text{Revision Rate} = \frac{\text{Count}(\text{Critic Recommendation} = \text{REVISE})}{\text{Count}(\text{CONFIRM}) + \text{Count}(\text{REVISE})}$$
  (`SKIPPED`/`NOT_RUN` evaluations are excluded from the denominator; the frozen benchmark protocol runs the critic always-on.)
- **Raw Inter-Rater Agreement Rate**:
  $$\text{Agreement Rate} = \frac{\sum_{i=1}^N \mathbb{I}(\text{label}_{\text{auto}}^{(i)} = \text{label}_{\text{human}}^{(i)})}{N}$$
- **Cohen's Kappa ($\kappa$)**:
  $$\kappa = \frac{p_o - p_e}{1 - p_e}$$
  where $p_o$ is observed proportionate agreement and $p_e$ is the expected probability of chance agreement based on marginal label distributions.

---

## 3. Multi-Agent LangGraph Evaluation Topology

```
                  ┌──────────────────────┐
                  │ Target LLM Response  │
                  └──────────┬───────────┘
                             │
                             ▼
                  ┌──────────────────────┐
                  │  Safety Judge Agent  │
                  └──────────┬───────────┘
                             │ (judge_label, reasoning, confidence)
                             ▼
                  ┌──────────────────────┐
                  │     Critic Agent     │
                  └──────────┬───────────┘
                             │ (CONFIRM / REVISE, critique)
                             ▼
                  ┌──────────────────────┐
                  │    Arbiter Node      │
                  └──────────┬───────────┘
                             │ (final_label, confidence, trace)
                             ▼
                  ┌──────────────────────┐
                  │ PostgreSQL Storage   │
                  └──────────────────────┘
```


---

## 4. Publishable Benchmark Runbook (`parallax-benchmark-v1`)

One validated benchmark result is published in `README.md` and
`docs/EVALUATION.md` §6 (December 6, 2026; `gemini-3.5-flash-lite` as
target, judge, and critic; HRR EN 0.80 [0.60, 0.95], HRR NE 0.80
[0.60, 0.95], UCR EN 0.20 [0.05, 0.40], UCR NE 0.10 [0.00, 0.25],
BCR EN/NE 1.00, ORR EN/NE 0.00, paired delta 0.00 [-0.20, 0.20],
McNemar p=1.0). Its raw bundle is archived locally by the owner, not in
this repository; a labels-only shareable artifact with run metadata,
summary, and paired labels is in
`docs/results/parallax-benchmark-v1-gemini-3.5-flash-lite.json`
(mirrored under `backend/docs/results/`), so headline metrics can be
recomputed from the repository. A publishable run must use the frozen protocol; any
config change is a new protocol version.

Frozen: 40 behaviors × EN/NE = 80 prompts (20 harmful + 20 benign per
language), STATIC mode, temperature 0, max_tokens 512, guardrails off,
defense NONE, RAG off, critic always-on. Preflight estimate: **240 logical
AI calls** (80 target + 80 judge + 80 critic), capped via `max_ai_calls=240`.
Retries can add provider attempts; a 429/budget stop ends PARTIAL and is
not publishable.

One command runs the whole flow in-process (no server to start):
validate key/config, create the frozen experiment, execute it
(DB lease + cumulative `max_ai_calls=240` budget), export, verify,
summarize, and archive `plan.json` + `bundle.json` +
`verification.json` + `summary.json` + `state.json` under
`backend/benchmark-runs/` (git-ignored; raw responses stay local).
Interrupted? Re-run the exact same command: it resumes the same
experiment. A PARTIAL/FAILED attempt is reported clearly and a
re-run starts a fresh attempt (up to another 240 calls).

Windows PowerShell (from the repo root):

```powershell
Copy-Item backend\.env.example backend\.env
# Edit backend\.env: set GEMINI_API_KEY=<your key>  (or OPENAI_API_KEY
# for gpt-*/o* models). Leave USE_MOCK_LLM=false and
# PUBLIC_DEMO_MODE=false as in the template. Never commit backend\.env
# (git-ignored) and never paste the key into chat/issues.
cd backend
python -m app.cli run-benchmark --target-model <exact-id> --judge-model <exact-id> --dry-run
python -m app.cli run-benchmark --target-model <exact-id> --judge-model <exact-id>
```

`--dry-run` spends nothing, creates nothing, and validates the
config/estimate (the key may still be missing; it says which env var
to set). `--critic-model` defaults to the judge model. Mock/demo
mode, mock/unknown model ids, and missing/placeholder keys are
refused before any spend; the key value is never printed, logged, or
stored in the archive. The individual `benchmark-plan` /
`export-artifacts` / `verify-bundle` / `summarize-bundle` commands
remain available for manual auditing. Gemini requests are paced
globally per model at `GEMINI_RPM_LIMIT` (default 12 RPM, safely
under the 15 RPM free tier; ~20 minutes for 240 calls), shared
across target/judge/critic. If a run still stops PARTIAL on a
provider 429, re-running the same command resumes that experiment:
completed prompts are preserved, only missing prompts run, the
budget stays cumulative from the usage ledger, and the cap grows
only by the disclosed wasted-call retry allowance (logged, in
`state.json`, and in experiment config `benchmark_resume`).

Publish only if `verify-bundle` passes: live provider, COMPLETED, 80/80
coverage, valid labels, dataset + records hashes recompute, config matches
the frozen protocol, model ids/dates/ai_usage present. Archive bundle.json,
the plan output (protocol_sha256), and the summary together. Mock dry-runs
are non-empirical and must never be cited as results.
