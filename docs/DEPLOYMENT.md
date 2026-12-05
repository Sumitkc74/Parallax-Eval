# Deployment & Operations Guide — ParallaxLM

## 1. Quickstart with Docker Compose

ParallaxLM includes a `docker-compose.yml` orchestrating PostgreSQL 16 and the FastAPI application server.

```bash
# 1. Clone repository and navigate to root
cd Parallax-Eval

# 2. Copy environment template
export POSTGRES_PASSWORD='replace-with-a-strong-password'
export API_KEY='replace-with-a-strong-api-key'

# 3. Start services in background
docker compose up -d --build

# 4. Verify service readiness
curl -f http://localhost:8000/ready
```

---

## 2. Environment Variables Reference

| Variable | Default Value | Description |
|---|---|---|
| `DATABASE_URL` | `sqlite+aiosqlite:///./parallax_eval.db` | Async SQLAlchemy database URI (`postgresql+asyncpg://...` in production). |
| `ENVIRONMENT` | `development` | Environment mode (`development`, `production`, `testing`). |
| `LOG_LEVEL` | `INFO` | Logging threshold (`DEBUG`, `INFO`, `WARNING`, `ERROR`). |
| `LOG_FORMAT` | `text` | Log format: `text` for readable console, `json` for structured log shippers. |
| `USE_MOCK_LLM` | `true` | When `true`, uses offline mock provider (0 paid tokens). Set to `false` for live LLM providers. |
| `OPENAI_API_KEY` | `""` | API key for OpenAI-compatible providers. |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | Base URL for LLM provider endpoint. |
| `MAX_CONCURRENT_EVALS`| `3` | Worker concurrency limit per experiment run. |
| `LLM_TIMEOUT_SECONDS` | `30.0` | Timeout threshold for outbound model provider calls. |
| `LLM_MAX_RETRIES` | `3` | Max retry attempts with exponential backoff on provider errors. |
| `CORS_ORIGINS` | localhost origins | Exact allowed browser origins. |
| `API_KEY` | `""` | Required in production/staging; clients send `X-API-Key`. |
| `GEMINI_API_KEY` | `""` | Gemini provider key. |
| `CUSTOM_LLM_ALLOWED_HOSTS` | `[]` | Exact private custom-endpoint hosts allowed in production. |
| `RETAIN_RAW_GUARDRAIL_RESPONSES` | unset | Unset = env-dependent (redacted in production/staging, retained in development); explicit `true`/`false` always wins. |
| `EMBEDDING_PROVIDER` | `none` | `none` (lexical only) \| `openai_compatible` \| `custom_http` (both OpenAI embeddings API shape). |
| `EMBEDDING_MODEL` / `EMBEDDING_BASE_URL` | `""` | Required when a provider is configured; incomplete config fails explicitly. |
| `EMBEDDING_API_KEY` | `""` | Secret; sent only as Authorization header to `EMBEDDING_BASE_URL`, never logged/returned. |
| `SEMANTIC_GUARDRAIL_ENABLED` | `false` | Adds embedding-cosine semantic check after lexical guardrails; requires embedding provider. |
| `OTEL_ENABLED` / `OTEL_EXPORTER_OTLP_ENDPOINT` | `false` / `""` | Optional OTLP/HTTP trace export; needs `backend/requirements-otel.txt`. |
| `QUEUE_BACKEND` | `db` | `db` (default DB-lease worker) or `redis` (optional transport, needs `REDIS_URL` + `backend/requirements-redis.txt`); other values fail startup. |
| `REDIS_URL` | `""` | Required when `QUEUE_BACKEND=redis` (`redis://`/`rediss://`/`unix://`); may embed a password, never logged. |
| `REDIS_QUEUE_KEY` / `REDIS_BLOCK_TIMEOUT_SECONDS` | `parallax:experiments` / `5.0` | Redis list key and worker BLPOP timeout. |

---

## 3. Container Orchestration & Probes

### 3.1 Kubernetes Probe Configuration
```yaml
livenessProbe:
  httpGet:
    path: /health
    port: 8000
  initialDelaySeconds: 5
  periodSeconds: 10

readinessProbe:
  httpGet:
    path: /ready
    port: 8000
  initialDelaySeconds: 5
  periodSeconds: 5
```

### 3.2 Docker Compose Healthchecks
```yaml
healthcheck:
  test: ["CMD-SHELL", "python -c 'import urllib.request; urllib.request.urlopen(\"http://localhost:8000/ready\")'"]
  interval: 10s
  timeout: 5s
  retries: 3
```

---

## 4. Production Hardening & Operational Best Practices

1. **Structured JSON Logs**: In production, set `LOG_FORMAT=json`. Every log line includes `timestamp`, `level`, `request_id`, `message`, and `location` for seamless ingestion into Prometheus/Loki or Elastic/Logstash.
2. **Readiness Verification**: The `/ready` probe pings PostgreSQL via `SELECT 1`. If DB connectivity drops, load balancers automatically drain traffic away from the instance.
3. **Graceful Worker Recovery**: The Worker Supervisor automatically sweeps orphaned `RUNNING` tasks on startup and updates them to `FAILED` with failure recovery logs.
4. **Secret Handling**: Server provider keys come from environment variables. Per-experiment custom keys are transient, not persisted, and redacted from experiment responses.



## Semantic (embedding) provider — optional, off by default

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
`EMBEDDING_API_KEY` are configured -- otherwise the report is
`status="not_validated"` with reasons and no network attempt, and no
real-provider validation is claimed.

## OpenTelemetry export — optional

`OTEL_ENABLED=true` plus `OTEL_EXPORTER_OTLP_ENDPOINT=<collector base
URL>` exports execution-trace spans via OTLP/HTTP (`/v1/traces` is
appended when absent). The SDK/exporter are optional dependencies:
`pip install -r backend/requirements-otel.txt`. If the endpoint is
unset or the packages are missing, export returns `False` with a
one-time warning — spans are never reported as exported when they
were not. `backend/app/services/otel_harness.py` exercises the same
export wiring against an in-memory fake collector and validates the
OTLP/HTTP JSON payload shape; its reports always carry
`real_collector_validated=False` and do not prove a real collector
accepts the export.

## Raw guardrail response retention

`RETAIN_RAW_GUARDRAIL_RESPONSES` unset (default) is
environment-dependent: raw pre-guardrail responses are redacted
(hash + length only) in production/staging and retained in
development/testing. An explicit `true`/`false` always wins, and a
per-experiment `retain_raw_guardrail_responses` value overrides both.

## Worker queue backend

`QUEUE_BACKEND=db` (default) is a DB-lease polling worker and needs no
extra dependency. `QUEUE_BACKEND=redis` is an optional transport:
install `backend/requirements-redis.txt`, set `REDIS_URL`, and only the
experiment id travels through a Redis list (`REDIS_QUEUE_KEY`, FIFO
RPUSH/BLPOP). The experiment row stays the source of truth and the
runner's lease conditional UPDATE still decides claims, so duplicate
deliveries cannot double-run an experiment; on startup, claimable rows
(PENDING or expired-lease RUNNING) are re-enqueued. Transient custom
API keys never enter Redis -- they stay in the API process's memory, so
a job needing one must be consumed by that process or it fails
explicitly in the runner. Selecting `redis` without `REDIS_URL`, without
the optional package, or with Redis unreachable fails explicitly
(startup ping / HTTP 503 on create, row left PENDING) -- there is no
silent fallback to the DB queue. Other values (e.g. `celery`) fail
startup. There is no separate worker-process entrypoint or dead-letter
queue yet.
