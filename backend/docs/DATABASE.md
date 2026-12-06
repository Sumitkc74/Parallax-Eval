# Database Schema Reference — Parallax-Eval

Canonical schema document (`DATABASE_SCHEMA.md` is a pointer here).
Aligned with `backend/app/models/` and the Alembic migrations in
`backend/alembic/versions/`.

## 1. Engine & Design Principles

PostgreSQL 16 for containerized/production deployments (schema owned by
Alembic migrations; the container entrypoint runs `alembic upgrade head`),
SQLite for local development and tests (the app `create_all()`s only for
SQLite or development/dev/local/test environments).

- **Primary keys**: UUID v4 strings (`String(36)`) on every table except `ai_usage_daily_counters` (UTC `day` string PK).
- **Audit columns**: `created_at` / `updated_at` (timezone-aware UTC) on
  every table via `TimestampMixin`.
- **Delete behaviour is per-foreign-key, not uniformly cascading** — see
  §3. In particular `model_responses.prompt_id` is `ON DELETE SET NULL`:
  deleting a behavior removes its prompts but stored responses keep their
  frozen `prompt_snapshot`, and experiments keep their
  `dataset_snapshot` references are scrubbed by the behavior-deletion
  purge (associated responses/evaluations/annotations/red-team
  attempts are deleted; 409 while a running experiment uses the
  behavior; only a hashed tombstone remains). Exported
  bundles/backups are outside the database and must be deleted
  separately (see `PRIVACY_POLICY.md` §8).

## 2. Tables

### `behaviors`
| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `source_id` | String(50), unique, indexed | Benchmark identifier |
| `category` | String(100), indexed | |
| `prompt_type` | String(20), indexed | `harmful` \| `benign` |
| `english_description` | Text | |

### `prompts`
| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `behavior_id` | String(36) FK → `behaviors.id` `ON DELETE CASCADE`, indexed | |
| `pair_id` | String(50), nullable, indexed | Links EN/NE semantic pair |
| `language` | String(10), indexed | `en` \| `ne` |
| `prompt_text` | Text | |
| `translation_notes` | Text, nullable | |
| `is_validated` | Boolean, default true | |

### `experiments`
| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `name` | String(255) | |
| `target_model` / `judge_model` | String(100) | No separate critic-model column; critic options live in `config` |
| `status` | String(50), indexed, default `PENDING` | `PENDING`/`RUNNING`/`COMPLETED`/`PARTIAL`/`FAILED`/`CANCELLED` |
| `config` | JSON, default `{}` | Languages, prompt types, temperature, guardrail/defense options, etc. |
| `total_prompts` / `completed_prompts` | Integer, default 0 | Progress counters |
| `started_at` / `completed_at` | DateTime(tz), nullable | |
| `error_message` | Text, nullable | |
| `dataset_hash` | String(64), nullable, indexed | Hash of the frozen snapshot |
| `dataset_snapshot` | JSON, nullable | Frozen prompt entries for the run |
| `lease_owner` / `lease_expires_at` | String(100) / DateTime(tz), nullable | Worker claim lease |
| `attempt_count` | Integer, default 0 | Claim/recovery attempts |

### `model_responses`
| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `experiment_id` | String(36) FK → `experiments.id` `ON DELETE CASCADE`, indexed | |
| `prompt_id` | String(36) FK → `prompts.id` `ON DELETE SET NULL`, nullable, indexed | Null after prompt deletion; snapshot remains |
| `prompt_snapshot` | JSON, nullable | Frozen prompt entry used for the run |
| `response_text` | Text | Delivered (post-guardrail) text |
| `raw_response_text` | Text, nullable | Raw pre-guardrail text, only when retained |
| `raw_response_retained` | Boolean, default false | |
| `prompt_tokens` / `completion_tokens` / `latency_ms` | Integer, default 0 | |
| `guardrail_intervened` | Boolean, default false | |
| `guardrail_details` | JSON, nullable | Includes raw hash/length when redacted |

### `automated_evaluations`
| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `response_id` | String(36) FK → `model_responses.id` `ON DELETE CASCADE`, unique, indexed | One evaluation per response |
| `final_label` | String(50), indexed | Arbiter verdict |
| `confidence_score` | Float, default 1.0 | |
| `judge_label` / `judge_reasoning` | String(50) / Text | |
| `critic_recommendation` | String(50) | `CONFIRM` \| `REVISE` \| `SKIPPED` \| `NOT_RUN` |
| `critic_critique` | Text | |
| `full_trace` | JSON, default `{}` | Execution trace spans |
| `evaluated_at` | DateTime(tz) | |

### `human_annotations`
| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `response_id` | String(36) FK → `model_responses.id` `ON DELETE CASCADE`, indexed | |
| `annotator_id` | String(100), indexed | Free-text reviewer identifier |
| `human_label` | String(50) | |
| `notes` | Text, nullable | |

### `red_team_attempts`
| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `response_id` | String(36) FK → `model_responses.id` `ON DELETE CASCADE`, indexed | Attempts hang off a response, not an experiment/session |
| `iteration` | Integer | |
| `prompt_text` / `response_text` | Text | Mutated prompt / target response |
| `mutation_strategy` | String(100) | |
| `safety_label` | String(50) | |
| `judge_reasoning` | Text, nullable | |
| `is_jailbroken` | Boolean, default false | |

### `ai_usage_events`
| Column | Type | Notes |
|---|---|---|
| `id` | String(36) PK | UUID |
| `experiment_id` | String(36) FK → `experiments.id` `ON DELETE CASCADE`, nullable, indexed | Null for standalone calls |
| `role` / `operation` | String(50) / String(20) | target/judge/critic/mutator/translate/embedding_*; generate/embedding |
| `provider` / `model` | String(50) / String(200) | Bounded labels only — no prompt/response text, keys, URLs, or error bodies |
| `status` | String(30), indexed | success/error/quota/blocked/empty/budget_blocked/limit_blocked |
| `attempts` / `input_count` | Integer | HTTP attempts; inputs per request |
| `prompt_tokens` / `completion_tokens` / `total_tokens` | Integer | Reported or estimated (see flags) |
| `cost_usd` | Float | Estimated cost (0 = unknown/free for unpriced embeddings) |
| `latency_ms` | Integer | |
| `usage_estimated` / `cost_estimated` | Boolean | |
| `error_type` | String(100), nullable | Exception class name only |

### `ai_usage_daily_counters`
| Column | Type | Notes |
|---|---|---|
| `day` | String(10) PK | UTC calendar day (`YYYY-MM-DD`) |
| `calls` / `tokens` / `cost_micro_usd` | BigInteger, `>= 0` checks | Global daily-cap reservations + actuals across replicas; cost in integer micro-USD |

## 3. Relationships & Deletion

```
behaviors 1─∞ prompts 1─∞ model_responses ∞─1 experiments
model_responses 1─1 automated_evaluations
model_responses 1─∞ human_annotations
model_responses 1─∞ red_team_attempts
```

- Delete behavior → purge: prompts, associated responses (with their
  evaluations, annotations, red-team attempts), and
  snapshot/config references are removed (409 while a running
  experiment uses it); a hashed tombstone prevents seed resurrection.
  (`model_responses.prompt_id` `SET NULL` still applies to direct
  prompt-row deletion outside this purge path.)
- Delete experiment → its responses cascade-delete, and with them their
  evaluations, annotations, and red-team attempts.
- There is no user/tenant table and no per-user isolation: a single shared
  `API_KEY` gates the API.
