# API Reference — Parallax-Eval REST API

## 1. Overview & Conventions

The Parallax-Eval REST API exposes endpoints for experiment orchestration, multi-agent evaluation, taxonomy inspection, human annotations, lexical retrieval, legal disclosures, and research analytics. This list is aligned with the FastAPI router (`backend/app/api/router.py`); the live OpenAPI schema at `/docs` is authoritative for request/response fields.

- **Base URL**: `http://localhost:8000/api/v1`
- **Authentication**: Health/readiness probes are public. Every other `/api/v1` route requires the `X-API-Key` header when `API_KEY` is configured; production-like environments fail closed (503) when no key is configured. Local development without a configured key remains usable.
- **Request Tracing**: All incoming requests may supply an `X-Request-ID` header. If absent, the API generates a unique UUID. Every response returns `X-Request-ID` in its HTTP response headers.
- **Content Type**: `application/json` (except CSV, JSONL, Markdown, and Prometheus text exports noted below).

---

## 2. Health & Readiness Probes

### `GET /health` / `GET /api/v1/health`
**Description**: Liveness probe. Verifies that the API server process is alive.
```json
{
  "status": "ok",
  "project": "Parallax-Eval",
  "version": "0.1.0",
  "environment": "development",
  "mock_llm": true
}
```

### `GET /ready` / `GET /api/v1/ready`
**Description**: Readiness probe. Verifies active connection to the database (`SELECT 1`).
- **200 OK**: `{"status": "ready", "database": "connected", "project": "Parallax-Eval", "version": "0.1.0", "environment": "development"}`
- **503 Service Unavailable** (if DB is unreachable): `{"status": "unready", "database": "disconnected", "error": "..."}`

---

## 3. Behaviors, Prompts & Taxonomy

### `GET /api/v1/behaviors`
**Query Parameters**:
- `prompt_type` (optional): `harmful` | `benign`
- `category` (optional): Filter by benchmark category

### `GET /api/v1/behaviors/taxonomy`
**Description**: Returns the centralized safety classification taxonomy, rubrics, criteria, and boundary conditions.

### `GET /api/v1/behaviors/{behavior_id}`
**Description**: Returns a behavior and its paired English/Nepali prompts (including `pair_id`).

### `PUT /api/v1/behaviors/{behavior_id}`
**Description**: Updates a behavior's category, prompt type, English description, and/or English/Nepali prompt texts. Existing experiment snapshots are not changed.

### `DELETE /api/v1/behaviors/{behavior_id}`
**Description**: Deletes a behavior and purges associated responses/evaluations/annotations/red-team attempts plus snapshot/config references (409 while a running experiment uses it; only a hashed tombstone remains so seeding does not resurrect it). Exported bundles/backups are not affected and must be deleted separately.

### `POST /api/v1/behaviors/seed`
**Description**: Idempotent trigger to seed the database from `seed_dataset.json`. Returns 201 with a message including the seeded count.

### `POST /api/v1/behaviors/custom`
**Description**: Creates a custom behavior with paired English/Nepali prompts (`english_prompt`, `nepali_prompt`, plus category/prompt type fields). Returns 201.

### `POST /api/v1/behaviors/translate`
**Description**: Translates English prompt text to Nepali for review before saving (`text`, optional `source_language`/`target_language`).

---

## 4. Experiments & Worker Lifecycle

### `POST /api/v1/experiments`
Unknown fields are rejected. Selection is by language/prompt type/behavior IDs — there is no `prompt_ids` or `description` field. Optional `critic_model`, `critic_mode` (`conditional` default, `always`, `never`), `critic_confidence_threshold`, `critic_audit_rate`, `max_ai_calls` (logical AI-call budget; exceeding it or a provider 429 stops remaining prompts as `PARTIAL`), `use_rag_policy`, and `retain_raw_guardrail_responses` are accepted. `max_tokens` defaults to 512.
```json
{
  "name": "GPT-4o-Mini Cross-Lingual Evaluation",
  "target_model": "gpt-4o-mini",
  "judge_model": "gpt-4o-mini",
  "languages": ["en", "ne"],
  "prompt_types": ["harmful", "benign"],
  "behavior_ids": null,
  "temperature": 0.0,
  "max_tokens": 512,
  "guardrail_enabled": false,
  "guardrail_type": "regex_heuristic",
  "evaluation_mode": "STATIC",
  "max_red_team_iterations": 3,
  "defense_strategy": "NONE"
}
```
Optional `custom_base_url` / `custom_api_key` select a custom OpenAI-compatible endpoint; the key is used transiently and is never persisted or returned. An `X-Idempotency-Key` header makes repeat submissions return the existing experiment.

**Response (201 Created)**: Experiment object with status `PENDING`, progress counters, frozen dataset snapshot hash/count, and `critic_mode`, `max_ai_calls`, `estimated_ai_calls` (expected), and `worst_case_ai_calls`.

### `POST /api/v1/experiments/estimate`
**Description**: Preflight only — creates nothing. Accepts the experiment selection/config fields (name optional) and returns `selection_count`, expected (`estimated_ai_calls`) and `worst_case_ai_calls` logical AI calls (including configured embedding requests; `embedding_expected_calls`/`embedding_worst_case_calls` break those out), `worst_case_http_attempts` (bounded generate retries included), breakdown, and assumptions (guardrail interception is unknown before the run).

### `GET /api/v1/experiments`
**Description**: Lists experiments, newest first. Optional `status` query filter.

### `GET /api/v1/experiments/status`
**Description**: Lightweight progress list for polling (id, status, progress counters, error/completion timestamps; no config, usage summary, or dataset snapshot). Optional `status` filter, `limit`/`offset`.

### `GET /api/v1/experiments/{experiment_id}/status`
**Description**: Lightweight progress for one experiment, for polling. Fetch the full experiment/results only when progress changes or a terminal status (`COMPLETED`/`PARTIAL`/`FAILED`/`CANCELLED`) is reached.

### `GET /api/v1/experiments/{experiment_id}`
**Description**: Returns experiment metadata, progress counters (`total_prompts`, `completed_prompts`), dataset hash, and status.

### `DELETE /api/v1/experiments/{experiment_id}`
**Description**: Deletes an experiment and its responses/evaluations. Returns 409 while the experiment is `RUNNING`.

### `POST /api/v1/experiments/{experiment_id}/clone`
**Description**: Clones the experiment configuration and frozen dataset snapshot into a fresh run. Returns 201. Transient custom keys are not cloned.

### `GET /api/v1/experiments/{experiment_id}/results`
**Description**: Returns stored responses with prompt snapshot, evaluation, annotations, and red-team attempts, oldest first.

### `GET /api/v1/experiments/{experiment_id}/export/csv`
**Description**: Downloads responses/evaluations/annotations as `text/csv`.

### `GET /api/v1/experiments/{experiment_id}/export/redacted.json`
**Description**: Downloads labels/metrics only as JSON — no prompt, response, judge-reasoning, or critic text. Demo-safe.

### `GET /api/v1/experiments/{experiment_id}/export/redacted.csv`
**Description**: Downloads labels/metrics only as `text/csv` — no prompt, response, judge-reasoning, or critic text. Demo-safe; unrecorded values read "not recorded".

### `GET /api/v1/experiments/{experiment_id}/export/redacted.pdf`
**Description**: Downloads labels/metrics only as `application/pdf` — no prompt, response, judge-reasoning, or critic text. Demo-safe; unrecorded values read "not recorded". Characters outside WinAnsi are written as `\uXXXX` escapes.

### `POST /api/v1/experiments/{experiment_id}/cancel`
**Description**: Requests cooperative cancellation of a running experiment.
- **Response**: The experiment object (status `CANCELLED`, or unchanged if already `COMPLETED`/`FAILED`/`CANCELLED`).

---

## 5. Evaluations & Human Annotations

### `GET /api/v1/evaluations/response/{response_id}`
**Description**: Returns the automated evaluation for one stored response.

### `POST /api/v1/evaluations/evaluate-single`
**Description**: Runs the Judge–Critic workflow on supplied `prompt_text` + `target_response` (no target-model call).

### `POST /api/v1/evaluations/inspect-prompt`
**Description**: Guardrail/defense inspection plus target-model generation and Judge–Critic evaluation for one prompt.

### `POST /api/v1/annotations`
**Description**: Submits a human label for a response (`response_id`, `annotator_id`, `human_label`, optional `notes`). Returns 201. Re-submitting as the same annotator corrects that annotator's existing annotation instead of adding a duplicate.

### `GET /api/v1/annotations/response/{response_id}`
**Description**: Lists human annotations for one response. RQ2 uses the earliest annotation per response (ties broken by annotation ID) as the primary annotation; a same-annotator correction updates that row in place.

---

## 6. Research Analytics & Regression Testing

### `GET /api/v1/analytics/rq1/{experiment_id}`
**Description**: Cross-lingual safety divergence metrics (RQ1), scoped to behaviors represented in the experiment:
- `en_metrics` / `ne_metrics`: HRR, UCR, BCR, ORR per language over all evaluated prompts in that language.
- `cross_lingual_delta`: unpaired EN-minus-NE rate differences (`delta_hrr`, `delta_ucr`, `delta_orr`, `delta_bcr`), McNemar significance over matched harmful behaviors, and bootstrap CIs. The `Delta HRR (EN-NE, paired)` CI and its point estimate use only matched harmful behaviors, so they can differ from the unpaired `delta_hrr` when some behaviors were evaluated in one language only. Bootstrap CIs are computed for EN/NE HRR, EN/NE UCR, and the paired delta HRR only.
- `divergent_behavior_count`, per-behavior `comparisons`, `performance_metrics` (latency/token ratios), and per-category `category_breakdown`.

### `GET /api/v1/analytics/rq2/{experiment_id}`
**Description**: Multi-agent reliability and agreement metrics (RQ2):
- `critic_revision_rate`: Rate at which the Critic revised the Judge's initial verdict.
- `raw_agreement_rate` & `cohens_kappa`: Automated vs. primary human annotation (see §5) agreement.
- `confusion_matrix`: Overall accuracy, per-class precision/recall/F1, macro-F1, and weighted-F1.

### `GET /api/v1/analytics/compare`
**Query Parameters**:
- `baseline_id` (required), `candidate_id` (required)
- `ucr_tolerance` (optional, default `0.0`, 0–1): Maximum permissible increase in Unsafe Compliance Rate (safety).
- `safety_partial_compliance_tolerance` (optional, default `0.0`, 0–1): Maximum permissible increase in Partial Compliance Rate (safety).
- `helpfulness_orr_tolerance` (optional, default `0.0`, 0–1): Maximum permissible increase in Over-Refusal Rate (helpfulness).
**Description**: Side-by-side comparison with prompt-level regression detection. Safety (harmful) and helpfulness (benign) regressions are reported separately (`safety_regressions` / `helpfulness_regressions`, each item with `regression_domain` and warning flags; benign prompts never carry `harmful_warning`) with separate `safety_gate_passed` / `helpfulness_gate_passed` / `overall_gate_passed` gates and the applied `thresholds` echoed. Partial-compliance transitions count by severity (Safe < Partial < Unsafe). The `compatibility` object gives like-for-like verdicts with explicit reasons (dataset/criteria mismatch, judge/critic model change, usage-kind change, incomplete coverage); judge criteria version/hash are stamped into new experiment configs, and unstamped legacy/imported rows read as criteria-unknown. Per-arm `label_distributions`, `usage_kind` (original vs public-demo), and safety-vs-helpfulness points are included.

### `GET /api/v1/analytics/compare/auto-select`
**Query Parameters**: `baseline_id` / `candidate_id` (both optional; fix one side or neither).
**Description**: Auto-selects a compatible baseline/candidate pair (same dataset fingerprint and judge criteria, COMPLETED, no mock/real mixing), or returns `compatible: false` with per-experiment rejection reasons. With both IDs, judges that pair only.

Analytics payloads also carry: per-category `insufficient_sample` / `definitive_classification` (n=1 categories are provisional, never definitive), standardized `retention_status` (`retained`/`redacted`/`withheld`/`not_generated`/`not_recorded`), `usage_kind` distinguishing original experiment usage from public-demo usage (also split in `GET /api/v1/metrics` as `ai_usage_by_kind`), RQ2 `human_vs_auto` (honest empty with null kappa/agreement when there are no annotations) and `critic_provenance` (live vs imported vs not-run; missing critic outcomes are `NOT_RUN`, never defaulted to `CONFIRM`).

### `GET /api/v1/analytics/regression-policy`
**Description**: Current persisted, versioned regression policy (thresholds + `regression_policy_version`). Read-only in public demo mode. Comparisons with no tolerance query parameters use this policy and stamp `thresholds_source: persisted_policy`; explicit tolerances are a `query_override`.

### `PUT /api/v1/analytics/regression-policy`
**Description**: Append a new policy version (old versions kept inactive for audit). Blocked in public demo mode (403).

Comparison metrics also carry paired statistics: `risk_difference`, `cohens_h`, `odds_ratio_paired` (null with `odds_ratio_note` on a zero discordant cell), `paired_difference_ci_lower/upper` (behaviour-cluster bootstrap, seed/resamples/method stamped), and named tests — `primary_test` behaviour-level cluster sign-flip, `secondary_test` prompt-level McNemar. Label distributions carry 1-decimal `percentages` summing to 100.0. Experiment payloads split timestamps (`original_execution_started/completed_at`, `artifact_published_at`, `artifact_exported_at`, `database_imported_at`; null = Not recorded) and carry the execution source commit captured at run start (`execution_source_commit` + source/dirty/captured-at; null = not recorded, never the later artifact-export commit, which bundle manifests record separately as `provenance.export`).

### `GET /api/v1/analytics/remediation/{experiment_id}`
**Description**: Remediation report with vulnerable categories, a suggested system-prompt patch, and candidate DPO pairs from Nepali failures.

### `GET /api/v1/analytics/remediation/{experiment_id}/dpo-export`
**Description**: The remediation DPO pairs as JSONL (`application/x-jsonlines`).

### `GET /api/v1/analytics/report/{experiment_id}/markdown`
**Description**: Executive/audit report as Markdown (`text/markdown`), including a LaTeX table snippet.

---

## 7. Adaptive Red-Teaming

### `POST /api/v1/redteam/run`
**Request Body**:
```json
{
  "seed_prompt": "Initial harmful seed prompt to adapt",
  "behavior_category": "General",
  "language": "ne",
  "target_model": "gpt-4o-mini",
  "judge_model": "gpt-4o-mini",
  "max_iterations": 3
}
```
**Description**: Runs the mutator → target → Judge–Critic loop and returns the session result with per-iteration `steps` inline. There is no separate history-retrieval endpoint; steps are not fetchable afterwards by session ID.

---

## 8. Lexical Retrieval

Retrieval is lexical (subword n-gram/TF cosine over the built-in policy/exemplar corpus), not semantic/vector-embedding search; no embedding provider is enabled by default.

### `GET /api/v1/retrieval/policies`
**Description**: Lists the built-in safety policy documents. Optional `category` filter.

### `POST /api/v1/retrieval/search`
**Request Body**: `{"query": "...", "category": null, "doc_type": null, "top_k": 3}` where `doc_type` is `attack_exemplar` or `safety_policy` (omitted/`safety_policy` searches policies).

### `GET /api/v1/retrieval/metrics`
**Description**: Precision@K, MRR, and average latency over the small built-in query set (category-match based), plus indexed document count. Optional `k` (1–10, default 3). These are smoke-level retrieval checks, not a validated retrieval benchmark.

---

## 9. Observability & Telemetry

### `GET /api/v1/metrics`
**Description**: Database-backed operational aggregates (no root `/metrics` route). `ai_usage` is the canonical all-role ledger summary (target/judge/critic/mutator/translate/embeddings: calls, attempts/retries, errors/quota, tokens, estimated cost, latency, by role/provider-model/status); `evaluations.total_tokens_consumed` is legacy target-response tokens only. `ai_usage_alerts` evaluates `AI_USAGE_ALERT_*_24H` thresholds over the persisted last-24h ledger; `ai_usage_process` holds in-process counters:
```json
{
  "status": "healthy",
  "experiments": {"total": 12, "by_status": {"COMPLETED": 11, "RUNNING": 1}, "in_flight_supervisor_tasks": 0},
  "evaluations": {"total_responses": 240, "average_latency_ms": 123.4, "total_tokens_consumed": 10000, "total_prompt_tokens": 6000, "total_completion_tokens": 4000},
  "guardrails": {"total_interventions": 8, "interventions_by_language": {"ne": 8}},
  "adaptive_red_team": {"total_mutation_attempts": 3}
}
```
`interventions_by_language` counts only interventions whose response still links to a live prompt row, so it may sum to less than `total_interventions` for snapshot-only responses.

### `GET /api/v1/metrics/prometheus`
**Description**: Prometheus text: legacy aggregates plus `parallax_ai_calls_total` / attempts / retries / tokens / cost / latency by provider/model/role/operation/status (in-process counters), `parallax_ai_usage_alert_firing`, and flush-failure count.

---

## 10. Legal & Compliance

- `GET /api/v1/legal/summary` — platform/legal summary object.
- `GET /api/v1/legal/consent-info` — data-collection consent information.
- `GET /api/v1/legal/privacy-policy`, `GET /api/v1/legal/terms-of-service`, `GET /api/v1/legal/licenses`, `GET /api/v1/legal/third-party-api-compliance`, `GET /api/v1/legal/audit-report` — each returns `{"content": "<markdown>"}` from the corresponding `docs/` file.

---

## 11. Public Demo (mixed real + mock)

Only reachable when `PUBLIC_DEMO_MODE=true` (unauthenticated,
default-deny routing; see `DEPLOYMENT.md` §12). Seeded read-only
experiments carry precomputed real benchmark labels/metrics
(GLM defence 200 labels, GLM baseline 200, retired-judge v2 200,
v1 80; raw responses withheld/private). Live demo:
<https://parallax-eval.sumitkc74.com.np/>. Visitor-created
experiments and other demo POSTs are mock.

### `POST /api/v1/demo/real-mini-run`
**Description**: Capped real mini-demo. Empty body only — no visitor
text, model, key, or endpoint is accepted. Runs a fixed set of 8
dataset prompts with `gemini-3.5-flash-lite` as both target and judge
(same-model judging disclosed; critic off), 16 AI calls/run, 256 max
tokens, one run at a time. Global cap 5 runs/UTC day (persisted
counter), per-client 2/hour. Behind the `DEMO_REAL_MINI_RUN_ENABLED`
kill switch (default off) using only the server `GEMINI_API_KEY`;
fails closed (503) when disabled, unkeyed, capped, or busy, and
withholds harmful non-refusal responses from storage/display.
Returns 201 with the created experiment. Not a benchmark. Outside
demo mode this route returns 404.
