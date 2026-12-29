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
