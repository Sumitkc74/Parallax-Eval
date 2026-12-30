# Load test (local only)

`scripts/load_test.py` (stdlib only) load-tests read-only endpoints
against a **local** backend. It refuses non-local hosts without
`--allow-remote`; never point it at the public demo (free-tier
quota/rate limits).

```bash
cd backend && USE_MOCK_LLM=true DATABASE_URL='sqlite+aiosqlite:////tmp/parallax-load.db' \
  python -m uvicorn app.main:app --host 127.0.0.1 --port 8791
python scripts/load_test.py --base http://127.0.0.1:8791 --requests 200 --concurrency 10
```

## Recorded local run (2026-12-28, shared-CPU dev VM, mock LLM, SQLite)

| Endpoint | Requests | Concurrency | OK | rps | p50 | p95 | max |
|---|---:|---:|---:|---:|---:|---:|---:|
| `/health` | 200 | 10 | 200 | 57.1 | 108.7 ms | 482.5 ms | 1103.4 ms |
| `/api/v1/experiments?limit=5` | 200 | 10 | 200 | 44.2 | 200.5 ms | 463.5 ms | 587.3 ms |

Zero errors. Latencies reflect a throttled shared-CPU VM, not
production capacity; no production-scale claim is made. Re-run on
target hardware before quoting numbers.

## Production-like performance test plan (prepared, not run)

The local run above says nothing about production capacity. This
section is the plan for a production-like test. **It has not been
run**, and it must not be run against the public demo: the demo is
free-tier (Render API + Vercel UI), rate limits are a shared
bucket across all visitors (300/min general, 30/min expensive;
`DEPLOYMENT.md` §12), the capped real mini-run spends a real
provider budget (5 runs/UTC day), and load would deny the demo to
actual visitors. The Render API is also suspended until
2027-01-01 (free-plan 750 monthly hours used up), so there is
currently no production API to test even if it were allowed.

### Target environment (staging clone, not production)

- Same container image and start command as the deployed API
  (`Dockerfile.demo` / `render.yaml`), same environment shape
  (`PUBLIC_DEMO_MODE=true`, mock LLM) — but on hardware the owner
  controls, sized and recorded (CPU, memory, region) so results
  can be compared across runs.
- PostgreSQL, not the demo's ephemeral SQLite, seeded with the
  same precomputed experiments (GLM baseline + defence 200 labels
  each, v2 200, v1 80, mock sample) plus a stated number of
  visitor-created mock experiments, so list/analytics queries run
  against realistic row counts. Record the exact seed counts.
- UI tested separately as static hosting (asset sizes, cache
  headers, first-load time on a throttled connection); UI load
  testing is mostly a CDN question and should not be conflated
  with API capacity.
- Cold start measured separately (first request after idle/scale
  to zero) and reported apart from warm latency; the two numbers
  answer different questions.

### Workloads

Read-heavy mix first, matching how visitors actually use the demo.
Percentages are of requests, with 1–3 s think time between a
virtual user's requests:

| Share | Request | Why |
|---:|---|---|
| 40% | `GET /api/v1/experiments?limit=…` + one experiment detail | Landing/dashboard browsing |
| 25% | Analytics / comparison reads for a seeded experiment | Heaviest read computation |
| 15% | `GET /health` | Liveness under load |
| 10% | Lexical retrieval search (mock, no provider call) | CPU-bound search path |
| 10% | Create + run a small mock experiment (≤8 prompts) | Only write path visitors have |

Explicitly excluded: the real mini-run and any real provider call.
Real-provider latency/cost is a provider property, not this
system's capacity; if it is ever measured, it is a separate,
owner-approved run with its own budget cap and call count stated
in advance, never mixed into load numbers.

### Shape of the run

1. **Baseline**: 1 virtual user, 2 minutes — establishes unloaded
   latency per endpoint.
2. **Ramp**: add users in steps (for example 5 → 10 → 25 → 50),
   holding each step at least 3 minutes, until a stop condition
   (below) is hit. The last step that held is the reported
   capacity, not the step that broke.
3. **Soak**: 30–60 minutes at ~70% of that capacity, watching for
   memory growth, connection leaks, and latency drift.
4. **Spike** (optional): jump straight to the ramp's top step for
   2 minutes to see whether errors recover without a restart.

### Metrics and pass/fail (set before running)

Record per endpoint and overall: requests, error rate split by
status (429 rate-limit responses reported separately — hitting the
shared limiter is a config result, not a crash), p50/p95/p99
latency, throughput (rps), and host CPU/memory plus database
connections and slowest queries. Proposed thresholds to confirm
with the owner **before** the run, so they cannot be fitted to the
result afterwards: error rate (excluding 429) under 1%, p95 under
500 ms for reads and under 2 s for mock-experiment creation at the
target step, no unbounded memory growth during soak. These are
targets for a portfolio demo, not an SLA, and no claim is made
that the system meets them until a run shows it.

### Tooling gap

`scripts/load_test.py` (stdlib) hammers one path at a time with no
think time and no mixed workload, so it can do the baseline and a
rough ramp per endpoint but not the mix above. Options, owner's
choice, none installed by this plan: extend the stdlib script
(mixed paths, think time, per-endpoint percentiles — no new
dependency), or adopt a standard tool (k6 or Locust) as a
dev-only dependency with the scenario script kept in `scripts/`.

### Safety and reporting

- Run only against the staging clone; the script's non-local-host
  refusal stays, and any remote run needs the owner's explicit
  word plus the target named in the report.
- Abort if error rate exceeds 10% for a minute, the host is
  saturated, or anything starts spending provider quota.
- Report in this shape, with the environment stated first
  (image/commit, hardware, database, seed counts, mock vs real):
  a table of step × (users, rps, p50/p95/p99, errors by status),
  the capacity step that held, the first thing that saturated
  (CPU, DB, rate limiter, memory), and cold-start time separately.
  Numbers without that environment line are not quotable.

Blocked/partial, named:

- **Not run** — no staging clone exists yet, and production must
  not be load-tested; thresholds above are proposed, not approved.
- **Mixed-workload tooling does not exist yet** (see tooling gap).
- **Real-provider performance is unmeasured** and stays excluded
  until an owner-approved, budget-capped run is agreed.
