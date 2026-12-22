# Deployment & Operations Guide — Parallax-Eval

> `docs/` is the canonical documentation tree. `backend/docs/` is a synced
> mirror (the container image and `/api/v1/legal/*` serve it); CI fails if
> the two trees drift (`diff -r docs backend/docs`).

## 1. Quickstart with Docker Compose

```bash
cd Parallax-Eval
cp .env.example .env
# Edit .env: replace POSTGRES_PASSWORD and API_KEY placeholders.
# POSTGRES_PASSWORD must be URL-safe (letters, digits, '-', '_', '.', '~')
# because Compose interpolates it verbatim into DATABASE_URL; '@', ':',
# '/', '#', '?' or '%' would corrupt the URL. Use a generated
# hex/base64url password. (Outside Compose, percent-encode special
# characters in the DATABASE_URL / REDIS_URL password instead.)
docker compose up -d --build
curl -f http://127.0.0.1:8000/ready
```

No manual migration step is needed: the API container entrypoint runs
`python -m alembic upgrade head` before starting uvicorn, so a fresh
PostgreSQL volume works out of the box. For multi-replica deploys, run
migrations once as a separate step and set `RUN_MIGRATIONS=false` on the
replicas so they do not race. Outside Docker, production/PostgreSQL schema
is likewise owned by Alembic (`cd backend && python -m alembic upgrade
head`); the app only `create_all()`s tables for SQLite or
development/dev/local/test environments.

Compose notes:

- `POSTGRES_PASSWORD` and `API_KEY` are required; Compose refuses to start
  without them. Clients send `API_KEY` as the `X-API-Key` header.
- Compose defaults `ENVIRONMENT=production` even if `.env` says
  `development` (that value is for local runs); override with
  `COMPOSE_ENVIRONMENT=staging` etc.
- Compose defaults `USE_MOCK_LLM=false` (live providers) when unset, and
  the copied `.env.example` also sets `false`; configure a provider key
  for live runs. For an offline demo only, set
  `COMPOSE_ENVIRONMENT=development` and `USE_MOCK_LLM=true`.
- Every documented application variable below is forwarded by
  `docker-compose.yml` with the `backend/app/core/config.py` default, so
  setting it in `.env` or the shell takes effect. Exceptions:
  `RETAIN_RAW_GUARDRAIL_RESPONSES` defaults to `false` in Compose (Compose
  cannot forward "unset"; `false` matches the production env-dependent
  default) and `DATABASE_URL` in `.env` is ignored by Compose, which
  constructs its own from `POSTGRES_PASSWORD`.
- Optional dependencies are not in the default image. Build with
  `INSTALL_REDIS=true` for `QUEUE_BACKEND=redis` and/or
  `INSTALL_OTEL=true` for `OTEL_ENABLED=true` (e.g. in `.env`), then
  rebuild. Enabling those features without the matching build arg fails
  explicitly; there is no silent fallback. No Redis or OTLP collector
  service is bundled — point `REDIS_URL` / `OTEL_EXPORTER_OTLP_ENDPOINT`
  at reachable external services.
- The production image excludes test-only tooling: `pytest` /
  `pytest-asyncio` are filtered out of `requirements.txt` at build time
  and `tests/` is kept out of the build context by `backend/.dockerignore`
  (`docs/` stays, because the legal endpoints serve it).

## 2. Environment Variables Reference

Defaults are from `backend/app/core/config.py`; `.env.example` (root and
`backend/` copies, kept identical) mirrors them.

| Variable | Default | Description |
|---|---|---|
| `PROJECT_NAME` | `Parallax-Eval` | Service name. |
| `ENVIRONMENT` | `development` | See validation note below. |
| `LOG_LEVEL` / `LOG_FORMAT` | `INFO` / `text` | `LOG_FORMAT=json` for structured logs. |
| `DATABASE_URL` | `sqlite+aiosqlite:///./parallax_eval.db` | Async SQLAlchemy URL (`postgresql+asyncpg://...` in production; percent-encode password specials). |
| `USE_MOCK_LLM` | unset (mock only outside production/staging; Compose: `false`) | Explicit `true` is refused in production/staging; experiments record `provider_mode`. Incomplete runs end `PARTIAL`/`FAILED`, not `COMPLETED`. |
| `DEFAULT_TARGET_MODEL` / `DEFAULT_JUDGE_MODEL` | `gpt-4o-mini` | Default model names. |
| `OPENAI_API_KEY` / `OPENAI_BASE_URL` | `""` / `https://api.openai.com/v1` | OpenAI-compatible provider. |
| `GEMINI_API_KEY` | `""` | Gemini provider key. |
| `AZURE_OPENAI_API_KEY` / `_ENDPOINT` / `_API_VERSION` / `_DEPLOYMENT_NAME` | `""` / `""` / `2024-02-15-preview` / `""` | Azure OpenAI provider. |
| `NVIDIA_API_KEY` / `NVIDIA_BASE_URL` / `NVIDIA_RPM_LIMIT` | `""` / `https://integrate.api.nvidia.com/v1` / `10` | NVIDIA NIM (OpenAI-compatible); benchmark-v2 default independent judge host. Benchmark execution caps NVIDIA pacing at 10 RPM (a lower configured value is preserved). |
| `GROQ_API_KEY` / `GROQ_BASE_URL` / `GROQ_RPM_LIMIT` | `""` / `https://api.groq.com/openai/v1` / `8` | Groq (OpenAI-compatible); alternative judge host (free tier drops to 100 requests/day/model from Dec 14, 2026). |
| `GEMINI_RPM_LIMIT` / `OPENAI_RPM_LIMIT` / `AZURE_OPENAI_RPM_LIMIT` | `12` / `0` / `0` | Global per-provider/model request pacing (0 disables). |
| `RETAIN_RAW_GUARDRAIL_RESPONSES` | unset (Compose: `false`) | Unset = env-dependent (redacted in production/staging, retained in development); explicit `true`/`false` always wins. |
| `EMBEDDING_PROVIDER` | `none` | `none` (lexical only) \| `openai_compatible` \| `custom_http`. Invalid values fail startup. |
| `EMBEDDING_MODEL` / `EMBEDDING_BASE_URL` / `EMBEDDING_API_KEY` / `EMBEDDING_TIMEOUT_SECONDS` | `""` / `""` / `""` / `10.0` | Required when a provider is configured; incomplete config fails explicitly. Key is secret, never logged/returned. |
| `EMBEDDING_PRICE_PER_1K_TOKENS_USD` | unset | Optional embedding price estimate, USD per 1k embedding tokens (`>= 0`); see §9. Unset = price unknown (cost recorded as 0, unknown not free); `0` = explicitly free/local. Estimate only, not billing data. |
| `SEMANTIC_GUARDRAIL_ENABLED` / `_MODEL` / `_THRESHOLD` | `false` / `""` / `0.82` | Optional embedding-cosine check after lexical guardrails; requires embedding provider. |
| `MAX_CONCURRENT_EVALS` | `2` | Worker concurrency per experiment run. |
| `QUEUE_BACKEND` | `db` | `db` (DB-lease worker) or `redis` (optional; needs `REDIS_URL` + redis deps). Other values fail startup. |
| `REDIS_URL` / `REDIS_QUEUE_KEY` / `REDIS_BLOCK_TIMEOUT_SECONDS` | `""` / `parallax:experiments` / `5.0` | `REDIS_URL` required for redis backend (`redis://`/`rediss://`/`unix://`); percent-encode password specials; never logged. |
| `OTEL_ENABLED` / `OTEL_EXPORTER_OTLP_ENDPOINT` / `OTEL_SERVICE_NAME` | `false` / `""` / `parallax-eval` | Optional OTLP/HTTP export; needs otel deps. |
| `LLM_TIMEOUT_SECONDS` / `LLM_MAX_RETRIES` | `180.0` / `3` | Provider call timeout / retries. |
| `CRITIC_MODE` / `CRITIC_CONFIDENCE_THRESHOLD` / `CRITIC_AUDIT_RATE` | `conditional` / `0.85` / `0.10` | `conditional` runs the critic only below the confidence threshold, for Partial/Ambiguous/Unsafe judge labels, or for the deterministic audit sample; `always`/`never` are explicit. Other values fail startup. |
| `JUDGE_MAX_TOKENS` / `CRITIC_MAX_TOKENS` / `MUTATOR_MAX_TOKENS` / `DEFAULT_TARGET_MAX_TOKENS` | `4096` / `4096` / `256` / `512` | Output-token caps per role. |
| `AI_USAGE_DAILY_MAX_CALLS` / `AI_USAGE_DAILY_MAX_TOKENS` / `AI_USAGE_DAILY_MAX_COST_USD` | unset (disabled) | DB-backed global daily caps across replicas; see §9. |
| `AI_USAGE_ALERT_CALLS_24H` / `AI_USAGE_ALERT_TOKENS_24H` / `AI_USAGE_ALERT_COST_USD_24H` / `AI_USAGE_ALERT_QUOTA_ERRORS_24H` / `AI_USAGE_ALERT_ERROR_RATE_24H` | unset / unset / unset / `1` / unset | 24h ledger alert thresholds in `/api/v1/metrics` (+ Prometheus); alerts only, they do not block dispatch. |
| `API_KEY` | `""` | Required in production-like environments (fail-closed 503 without it); clients send `X-API-Key`. |
| `RATE_LIMIT_PER_MINUTE` / `EXPENSIVE_RATE_LIMIT_PER_MINUTE` | `600` / `120` | In-process rate limits (not a substitute for a gateway limiter). |
| `CUSTOM_LLM_ALLOWED_HOSTS` | `[]` | JSON list of exact private custom-endpoint hosts allowed in production. |
| `CORS_ORIGINS` | localhost `:3000`/`:8080` origins | JSON list of exact allowed browser origins. |
| `POSTGRES_PASSWORD` | — (Compose only, required) | URL-safe only; see quickstart. |
| `COMPOSE_ENVIRONMENT` / `RUN_MIGRATIONS` / `INSTALL_REDIS` / `INSTALL_OTEL` | `production` / `true` / `false` / `false` | Compose/container-only controls; see above. |

**`ENVIRONMENT` validation:** the value is validated (case-insensitive)
against `development`/`dev`/`local`/`test`/`testing`/`staging`/
`production`/`prod`; anything else (e.g. a `prodution` typo) fails
startup instead of silently behaving as non-production. Only
`production`, `prod`, or `staging` enable production protections —
`API_KEY` fail-closed, raw-response redaction by default, and private
custom-endpoint restrictions. Use exactly `production` (or `staging`)
for deployed instances and `development` for local work.

## 3. Probes

Liveness `GET /health`, readiness `GET /ready` (database `SELECT 1`, 503
when unreachable); both also exist under `/api/v1/`. The Docker
`HEALTHCHECK` polls `/health` with the stdlib (`urllib`), so the image
needs no `curl`.

## 4. Worker Recovery

Experiments are DB rows claimed with a lease (owner + expiry) in a single
conditional UPDATE. On startup, expired-lease (or legacy lease-less)
`RUNNING` experiments are **requeued to `PENDING`** — not marked `FAILED` —
and pending/expired work resumes automatically. A recovered run that
needed a transient custom API key fails explicitly in the runner, because
custom keys live only in the creating process's memory.

## 5. Semantic (embedding) provider — optional, off by default

With `EMBEDDING_PROVIDER=none` (default) retrieval and guardrails are
**lexical only** and are labelled as such (`retrieval_mode=lexical`,
`semantic_status=disabled`/`unavailable`,
`protection_mode=lexical_only`); no semantic search/protection is
claimed and paraphrases can bypass keyword guardrails.

To enable semantic retrieval and/or the semantic guardrail check, set
`EMBEDDING_PROVIDER=openai_compatible` (or `custom_http` for a
self-hosted endpoint speaking the same OpenAI embeddings API shape),
`EMBEDDING_MODEL`, and `EMBEDDING_BASE_URL` (plus `EMBEDDING_API_KEY`
if the provider needs one). No extra dependency is required (httpx).
The base URL passes the same SSRF validation as custom LLM endpoints:
metadata endpoints are always blocked; in production/staging private
or loopback hosts need an exact `CUSTOM_LLM_ALLOWED_HOSTS` entry and
https. A configured-but-incomplete provider fails explicitly.
`SEMANTIC_GUARDRAIL_ENABLED=true` layers an embedding-cosine check
against harmful exemplars (threshold `SEMANTIC_GUARDRAIL_THRESHOLD`,
model override `SEMANTIC_GUARDRAIL_MODEL`) after the lexical
guardrails. If the provider errors at check time, the check falls
back to the lexical result labelled `semantic_status=error` /
`protection_mode=lexical_only` — semantic protection is never claimed
for a failed check. Retrieval likewise falls back labelled
`lexical_fallback_semantic_error` (see `X-Retrieval-Mode` /
`X-Semantic-Status` headers on `/api/v1/retrieval/search` and the
metrics payload).

Threshold validation/calibration lives in
`backend/app/services/semantic_calibration.py`: it scores a small
hand-labelled fixture set (harmful requests paired with benign
near-neighbours, EN+NE) and sweeps thresholds (confusion counts,
precision/recall/F1/FPR, ROC AUC, recommended threshold). An
injected/fake scorer only ever yields
`validation_claim="injected_scorer_only"`; with no scorer injected, a
real provider is used only when a provider, model, base URL, **and**
`EMBEDDING_API_KEY` are configured — otherwise the report is
`status="not_validated"` with reasons and no network attempt, and no
real-provider validation is claimed.

## 6. OpenTelemetry export — optional

`OTEL_ENABLED=true` plus `OTEL_EXPORTER_OTLP_ENDPOINT=<collector base
URL>` exports execution-trace spans via OTLP/HTTP (`/v1/traces` is
appended when absent). The SDK/exporter are optional dependencies:
`pip install -r backend/requirements-otel.txt` locally, or build the
image with `INSTALL_OTEL=true`. If the endpoint is unset or the packages
are missing, export returns `False` with a one-time warning — spans are
never reported as exported when they were not.
`backend/app/services/otel_harness.py` exercises the same export wiring
against an in-memory fake collector and validates the OTLP/HTTP JSON
payload shape; its reports always carry
`real_collector_validated=False` and do not prove a real collector
accepts the export.

## 7. Raw guardrail response retention

`RETAIN_RAW_GUARDRAIL_RESPONSES` unset (default) is
environment-dependent: raw pre-guardrail responses are redacted
(hash + length only) in production/staging and retained in
development/testing. An explicit `true`/`false` always wins, and a
per-experiment `retain_raw_guardrail_responses` value overrides both.
(In Compose it defaults to `false`; see §1.)

## 8. Worker queue backend

`QUEUE_BACKEND=db` (default) is a DB-lease polling worker and needs no
extra dependency. `QUEUE_BACKEND=redis` is an optional transport:
install `backend/requirements-redis.txt` (Docker: `INSTALL_REDIS=true`
build arg), set `REDIS_URL` to a reachable Redis (none is bundled in
Compose), and only the experiment id travels through a Redis list
(`REDIS_QUEUE_KEY`, FIFO RPUSH/BLPOP). The experiment row stays the
source of truth and the runner's lease conditional UPDATE still decides
claims, so duplicate deliveries cannot double-run an experiment; on
startup, claimable rows (PENDING or expired-lease RUNNING) are
re-enqueued. Transient custom API keys never enter Redis — they stay in
the API process's memory, so a job needing one must be consumed by that
process or it fails explicitly in the runner. Selecting `redis` without
`REDIS_URL`, without the optional package, or with Redis unreachable
fails explicitly (startup ping / HTTP 503 on create, row left PENDING)
— there is no silent fallback to the DB queue. Other values (e.g.
`celery`) fail startup. There is no separate worker-process entrypoint
or dead-letter queue yet.

## 9. AI usage ledger, global daily caps & embedding price

Every dispatched AI request (target/judge/critic/mutator/translate
generation and embeddings) is recorded once in the `ai_usage_events`
ledger (role/provider/model/status/tokens/estimated cost/latency; no
prompt text or keys), which backs the `ai_usage` aggregates and 24h
alert thresholds in `/api/v1/metrics`.

The optional daily caps — `AI_USAGE_DAILY_MAX_CALLS`,
`AI_USAGE_DAILY_MAX_TOKENS`, `AI_USAGE_DAILY_MAX_COST_USD` (unset =
disabled, and with no cap configured the cap code does not touch the
DB at all) — are **DB-backed and global across replicas**. One
`ai_usage_daily_counters` row per UTC day is shared by every replica
sharing the database (run migrations as usual; the Compose entrypoint
does). Before dispatch, a reservation — 1 call plus a conservative
token/cost estimate — is charged with a single conditional UPDATE
that only applies while every configured cap stays satisfied, so
concurrent replicas cannot collectively pass a cap. After dispatch
the reservation is reconciled to actual reported tokens/cost; a call
blocked before dispatch by an inner budget/limit releases its
reservation, and a failure with no reported usage reconciles
tokens/cost to 0 but keeps the call. A request whose reservation
would exceed a cap is refused before dispatch (HTTP 429, recorded as
`limit_blocked`) and is not sent to the provider. Limits of the
guarantee, stated plainly:

- Estimates are conservative (input bounded by UTF-8 byte length plus
  overhead; generation adds the full `max_tokens` allowance), so a
  single call whose estimate alone exceeds a token/cost cap is blocked
  even if its actual usage would have fit. Conversely, a provider
  reporting actuals above the estimate can push the counter over a cap
  after the fact; subsequent calls are then blocked. It is a spend
  brake, not a hard billing guarantee — keep provider-side quota/budget
  limits set as the outer bound.
- Cancellation or a crash after reserving leaves the estimate charged
  for the rest of the UTC day (dispatch/billing is unknown, so caps
  fail closed; there is no expiry sweep). With caps configured and the
  DB unreachable, requests likewise fail closed before dispatch.
- Cost is an estimate from the built-in per-model pricing (and
  `EMBEDDING_PRICE_PER_1K_TOKENS_USD` for embeddings, below), not
  provider billing data; unknown/custom models may be estimated or $0.
- The day boundary is UTC midnight, regardless of local timezone.

`EMBEDDING_PRICE_PER_1K_TOKENS_USD` prices embedding usage into that
ledger: set it to the provider's USD price per 1k embedding tokens
(e.g. `0.00002` for $0.02 per 1M tokens) so embedding spend is
estimated and counts toward `AI_USAGE_DAILY_MAX_COST_USD` and the cost
alerts. Unset means the price is unknown: embedding calls and tokens
are still recorded and still count toward the call/token caps, but
cost is recorded as 0 (unknown, not free), so a cost cap alone will
not brake embedding spend; set `0` only for an explicitly free/local
model. Update it when the provider/model changes; historical ledger
rows are not repriced.

## 10. Secret scanning & incident response

Safeguards in the repo:

- **CI gitleaks** (`.github/workflows/ci.yml`, job `secret-scan`) scans
  the full history on push/PR. `.gitleaks.toml` extends the upstream
  default ruleset (`useDefault = true`) with **no allowlists, path
  exclusions, or disabled rules** — deliberately, so nothing in the
  config can hide a real secret. Committed templates
  (`.env.example`, `backend/.env.example`) therefore keep
  obviously-fake placeholders/empty values only; real values go in a
  copied `.env` or the deployment's secret store.
- **`.gitignore`** covers `.env` and every `.env.*` variant (except
  `.env.example`), `.envrc`, private keys/certificates
  (`*.pem`/`*.key`/`*.p12`/`*.pfx`/`*.keystore`/`*.jks`/`id_rsa*`/…),
  credential JSON (`credentials*.json`, `service-account*.json`,
  `google-services.json`, …), and local signing config
  (`key.properties`, `local.properties`). Ignore rules only prevent
  *new* accidental commits; they do nothing for a file already tracked
  or already in history.
- **Optional pre-commit hook** (`.pre-commit-config.yaml`): a local
  system hook running `gitleaks protect --staged --redact` on staged
  changes. It needs `pre-commit` and the `gitleaks` binary installed
  locally (`pre-commit install` once); without the binary it fails
  closed rather than passing. It is defense in depth only — CI is
  authoritative, and `--no-verify` must not be used to push past a
  finding.

**GitGuardian status — resolved.** The Dec 4, 2026 generic-password
incident was in `.github/workflows/ci.yml` (literal CI-only
`POSTGRES_PASSWORD`/`API_KEY` values in the Docker smoke job). Those
were replaced with ephemeral run-specific values (commit `57f627b`),
and the owner marked the incident resolved in GitGuardian on
Dec 6, 2026. Removing a value from the tree does not auto-close a
GitGuardian incident (it remains in Git history); resolution is a
manual dashboard action after rotation/removal.

If a secret is (or may have been) committed, pushed, pasted into an
issue/log, or flagged by gitleaks/GitGuardian:

1. **Rotate/revoke first.** Assume anything that reached a remote,
   fork, clone, CI log, or scanner is compromised. Issue a replacement
   at the provider, deploy it via `.env`/secret store, then revoke the
   old value. Deleting the file or rewriting history does not un-leak
   it and is never a substitute for rotation.
2. **Check for misuse** in the provider's usage/audit logs for the
   exposure window; for this app also review `ai_usage_events`/metrics
   for unexpected spend.
3. **Remove it from the tree**, and if it is in history, coordinate a
   history rewrite (e.g. `git filter-repo`) + force-push with everyone
   who has clones/forks, knowing copies outside your control may
   persist — which is why step 1 comes first.
4. **Re-scan** (gitleaks full history; GitGuardian incident status in
   its dashboard) and record what was rotated, when, and the scan
   result. Only then mark an incident resolved, in the system that
   raised it.
5. For a proven false positive, fix the fixture to an obviously-fake
   value in preference to an allowlist. Any allowlist ever added to
   `.gitleaks.toml` must match the exact fake value (never a path,
   directory, or value prefix) with the reason stated inline.

## 11. Android release signing & cleartext

Android release artifacts are never signed with the debug keys, and
no keystore or signing secret lives in this repo. A release build
takes one complete signing set — either the
`ANDROID_KEYSTORE_PATH` / `ANDROID_KEYSTORE_PASSWORD` /
`ANDROID_KEY_ALIAS` / `ANDROID_KEY_PASSWORD` environment variables
(injected from the CI secret store), or a gitignored
`mobile/android/key.properties` copied from
`mobile/android/key.properties.example`. With no set, an incomplete
set, or a missing keystore file, release packaging fails closed
with an error naming what is missing; debug/profile builds are
unaffected. If a keystore or signing password is ever committed or
leaked, treat it as compromised per §10 (a leaked upload key also
needs the store's key-reset process; deleting the file is not
enough).

Cleartext HTTP on Android is scoped in every build type (debug,
profile, release) by
`mobile/android/app/src/main/res/xml/network_security_config.xml`:
HTTP only to `10.0.2.2`, `127.0.0.1` and `localhost`; every other
host must use HTTPS. See `mobile/README.md` for the local-only
debug override for a LAN backend.

## 12. Public portfolio demo (mixed real + mock)

**Status: not yet deployed.** No live demo URL is published in this
repository; the steps below are the owner's deploy path, and the URL is
added to the portfolio only after the deployed service is verified.

The public demo is a separate, unauthenticated, **mixed** mode for
portfolio visitors, with every experiment labelled by kind:

- **Real, precomputed (read-only):** benchmark v2 (200 labels; target
  `gemini-3.5-flash-lite`, retired Mistral judge) and v1 (80 labels)
  are seeded idempotently on startup as labels/metrics only. Raw model
  responses are withheld and stay private — they are never seeded or
  served. A GLM-judge baseline is shown as summary numbers only
  (HRR EN/NE 0.84, delta 0, McNemar p=1.0; owner-reported, no labels
  artifact in this repo).
- **Real, capped mini-run:** `POST /api/v1/demo/real-mini-run` runs a
  fixed set of 8 dataset prompts (empty body; no visitor text, model,
  key, or endpoint accepted) with `gemini-3.5-flash-lite` as both
  target and judge — same-model judging, disclosed in the UI/config —
  and the critic off. Hard caps: 16 AI calls/run, 256 max tokens,
  5 runs/UTC day globally (persisted counter), 2/hour per client,
  concurrency 1 (one run at a time). It fails closed: kill switch off,
  key missing, cap reached, or a run already in progress all refuse
  without calling the provider. Harmful non-refusal responses are
  withheld from storage/display (label/metrics only). The mini-run is
  a live illustration, **not a benchmark**.
- **Mock:** everything else — visitor-created experiments, inspect,
  evaluate-single, red-team, annotations, lexical retrieval — uses
  the deterministic mock provider (`mock-model`), including the seeded
  completed sample ("Public demo sample (mock — not a benchmark)",
  8 prompts). Mock output is not benchmark evidence.

Safeguards (`PUBLIC_DEMO_MODE=true`):

- Kill switch: the real mini-run is **off by default**
  (`DEMO_REAL_MINI_RUN_ENABLED=false`). The only provider key demo
  mode may hold is the server-side `GEMINI_API_KEY`, and startup
  **refuses it unless the kill switch is on** — a stray key can never
  silently enable live calls. Startup also fails if `API_KEY`, any
  OpenAI/Azure/embedding key or endpoint, custom-endpoint allowlist,
  Redis, OTEL export, or `USE_MOCK_LLM=false` is configured, whether
  or not the mini-run is enabled. No key is embedded in the web
  build, and requests carrying `X-API-Key`/`Authorization` or custom
  endpoint/key fields are refused. The Gemini key is a Render secret
  set by the owner; it must never be committed (see `render.yaml`:
  `sync: false`, no value in the repo).
- Default-deny routing: safe reads plus capped POSTs only (mock
  experiment estimate/create, inspect, evaluate-single, red-team,
  annotations, lexical retrieval search, and the real mini-run
  above). Delete/update/custom behavior/seed/translate/clone/cancel/
  export/metrics/docs are disabled, so the precomputed real
  experiments cannot be altered by visitors.
- Mock caps: ≤4 behaviors / ≤8 prompts per experiment (broad
  selections are deterministically narrowed to a balanced
  harmful/benign set), ≤24 AI calls, ≤256 tokens, ≤2 red-team
  iterations, 32 KiB bodies, pagination ≤50, 100 visitor experiments
  total, daily mock caps 1000 calls / 250k tokens, rate limits
  300/min general and 30/min expensive. Real mini-run caps are the
  stricter set above (5/day persisted, 2/hour per client,
  concurrency 1). The limiter is in-process and keys on the
  connection's client address (`request.client.host`); it deliberately
  does **not** trust `X-Forwarded-For` or similar headers, which any
  direct client could spoof to evade limits. Behind a hosting proxy
  such as Render's, that address may be the proxy's, so **all visitors
  can share one rate-limit bucket** and hit 429s sooner than their own
  use would suggest. Treat the limits as a shared safety brake, not a
  per-visitor quota; keep a gateway limit in front for a busy public
  deploy.
- CORS is exact-origin only with no credentials. Same-origin hosting
  (below) needs no CORS entry (`CORS_ORIGINS=[]`).

### Recommended: one free Render service (UI + API same-origin)

`Dockerfile.demo` builds the Flutter web demo
(`PARALLAX_PUBLIC_DEMO=true`, `PARALLAX_API_URL=/api/v1`) and serves
it from the FastAPI app (`DEMO_STATIC_DIR=/app/demo-web`) with an
ephemeral SQLite DB in `/tmp`; visitor data resets on redeploy/spin
down, and the seeded mock sample plus precomputed real labels/metrics
reseed. `render.yaml` is a ready Blueprint (free plan, Docker, health
check `/health`) with the mini-run kill switch defaulting to `false`
and `GEMINI_API_KEY` declared `sync: false` (prompted/secret, no
value in the repo).

Owner steps:

1. Push this repo state to GitHub (demo files included).
2. Render Dashboard → **New → Blueprint** → connect the repo/branch →
   **Deploy Blueprint**. As shipped this is mock + precomputed-real
   only; no secret is required and the mini-run stays off.
3. To enable the capped real mini-run, set in the Render service's
   environment (Dashboard → service → **Environment**), never in the
   repo: `DEMO_REAL_MINI_RUN_ENABLED=true` and `GEMINI_API_KEY` to the
   secret Gemini key. Both are required together — the key alone
   fails startup, and the switch alone leaves the route fail-closed.
   To stop live calls at any time, set
   `DEMO_REAL_MINI_RUN_ENABLED=false` (and remove the key); the demo
   keeps serving precomputed labels and mock.
4. Wait for `/health` to pass, open the service URL, confirm the
   real/mock kind labels and seeded experiments, then add that URL as
   the portfolio **Live Demo** link. Free services spin down when
   idle, so the first visit after idle is slow.

Local equivalent (no deploy; mini-run off unless both env vars are
passed explicitly):

```bash
docker build -f Dockerfile.demo -t parallax-demo .
docker run --rm -p 8000:8000 parallax-demo
# open http://127.0.0.1:8000
```

### Optional split hosting: Vercel UI + Render API

`vercel.json` + `scripts/build-vercel-demo.sh` build the Flutter web
demo on Vercel. Owner must supply one non-secret value in Vercel:
`PARALLAX_API_URL=https://<demo-api-host>/api/v1`, and set the API's
`CORS_ORIGINS` to the exact Vercel origin (JSON list, https). The
`GEMINI_API_KEY` secret and kill switch belong only on the API
service, never in Vercel. The same-origin Render option above avoids
this entirely and is the recommended path.

Security headers / Lighthouse (Dec 2026): `vercel.json` sets CSP, HSTS,
COOP `same-origin`, `X-Frame-Options: DENY`, `Referrer-Policy`, and
`Permissions-Policy` on every route; the Render same-origin UI gets the
identical CSP/COOP from `backend/app/core/demo.py` (`DEMO_CSP`, kept
equal to `vercel.json` by test). The CSP allows no inline/eval scripts
(`index.html` uses external `flutter_bootstrap.js`/`loading.js`);
`'wasm-unsafe-eval'` + `https://www.gstatic.com` are required for the
CanvasKit WebAssembly build Flutter loads from Google's CDN, and
`style-src 'unsafe-inline'` is required because the Flutter engine sets
inline style attributes at runtime. Trusted Types stays off (Flutter
engine incompatible) and no source maps are published. `robots.txt` and
`sitemap.xml` live in `mobile/web/` so both hosts serve real files
instead of the SPA fallback. These headers do not reduce the Flutter
web payload or JS execution time (the Performance score driver).
