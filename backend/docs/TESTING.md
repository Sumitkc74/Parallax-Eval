# Testing Strategy & Quality Assurance — Parallax-Eval

## 1. Core Testing Principles

1. **Offline by default**: CI and the local suite run with
   `USE_MOCK_LLM=true`; no live or paid provider calls are made.
2. **Isolated test database**: by default tests use in-memory SQLite
   (`sqlite+aiosqlite:///:memory:`) with schema create/drop and fresh
   seed fixtures per test function. Setting `TEST_DATABASE_URL` to a
   PostgreSQL URL runs the same suite against Postgres (CI does both).
3. **Dual-stack verification**: backend (Python 3.12 + pytest) and
   frontend (Flutter, CI-pinned 3.50.1, analyzer + widget tests).

## 2. Running Tests Locally

```bash
pip install -r backend/requirements.txt

# Full backend suite (from repo root; root pytest.ini points at backend/)
python -m pytest backend/tests/ -v

# Same suite against PostgreSQL
TEST_DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/parallax_test_db \
  python -m pytest backend/tests/ -v

# Dataset schema/encoding validation. This PRINTS the seed dataset
# SHA-256; it does not compare against an expected hash by itself.
# CI pins the expected hash in .github/workflows/ci.yml and greps the
# output, so an intentional dataset change must update that pin.
cd backend && python -m app.cli verify-dataset && cd ..

# Flutter
cd mobile
flutter analyze --no-fatal-infos   # same flags as CI; infos don't fail
flutter test
```

**Coverage:** there is no coverage gate in CI and `pytest-cov` is not in
`backend/requirements.txt`. For a local coverage report, install it
first: `pip install pytest-cov`, then
`python -m pytest backend/tests/ --cov=backend/app --cov-report=term-missing`.

**Lint:** there is no backend linter/formatter step in CI (no ruff/flake8/
black/mypy configuration in the repo). The only static analysis in CI is
`flutter analyze --no-fatal-infos` for the mobile client.

## 3. GitHub Actions CI (`.github/workflows/ci.yml`)

Runs on push and pull requests to `main`/`master`:

| Job | What it does |
|---|---|
| `test` | Python 3.12, SQLite: dataset schema + pinned SHA-256 check, `docs/` vs `backend/docs/` drift check, script syntax (`py_compile`), Alembic upgrade + check, full pytest suite with mock LLM. |
| `test-postgres` | Same Alembic + pytest suite against a PostgreSQL 16 service (`TEST_DATABASE_URL`). |
| `integration` | Real-service integration tests (`backend/tests/test_real_service_integrations.py`) against a Redis 7 service container, the real OTEL SDK/OTLP-HTTP exporter to a loopback collector, and the embedding provider over a real loopback HTTP socket; see §4. |
| `mobile-test` | Flutter 3.50.1 (pinned): `flutter analyze --no-fatal-infos`, `flutter test`. |
| `dependency-audit` | `pip-audit` on `backend/requirements.txt`, `requirements-redis.txt`, and `requirements-otel.txt`. |
| `secret-scan` | gitleaks over full history, using `.gitleaks.toml` (upstream default rules, no allowlists). A clean run does not by itself close a GitGuardian alert (manual dashboard resolution; the Dec 4 incident was resolved Dec 6, 2026 — see `docs/DEPLOYMENT.md` §10). |
| `docker-compose` | `docker compose config -q`, builds the image (including `INSTALL_REDIS`/`INSTALL_OTEL` optional deps), starts the stack on a fresh volume, waits for `/ready` (proving entrypoint migrations), checks `alembic current` and that protected routes reject missing `X-API-Key` (401) and accept the configured key. |

Not run in CI: the `app.cli compare` safety gate (it needs a running API
and two existing experiment IDs — it is a manual/local gate, see README),
coverage reporting, and any live-provider evaluation.

## 4. Real-service integration tests

`backend/tests/test_real_service_integrations.py` complements the
fake-based unit tests by exercising real wire paths, still with no live
or paid provider calls (loopback/configured test services only):

- **Redis queue transport** against a real Redis server. Runs when
  `TEST_REDIS_URL` (preferred) or `REDIS_URL` is set and the optional
  `redis` package is installed (`backend/requirements-redis.txt`);
  otherwise it skips. `TEST_REDIS_URL` exists because
  `backend/tests/conftest.py` clears `REDIS_URL` for the hermetic unit
  suite. It uses unique queue keys/ids and asserts transient custom API
  keys never enter Redis.
- **OTEL export** through the real optional SDK/OTLP-HTTP exporter
  (`backend/requirements-otel.txt`) to a stdlib HTTP collector on an
  ephemeral loopback port. Skips when the SDK is absent. This proves
  the exporter speaks to a local HTTP endpoint; it does not prove a
  real collector deployment accepts/retains the traces.
- **Embedding provider** against a local fake HTTP server over a real
  socket: request shape, response/usage parsing, and the API key
  travelling only in the `Authorization` header. No real embedding
  provider is contacted.

In CI the `integration` job provides a Redis 7 service container
(health-checked with `redis-cli ping`), installs the redis+otel
optional requirements, sets `TEST_REDIS_URL`/`REDIS_URL` to it, and
sets `PARALLAX_REQUIRE_REAL_SERVICE_INTEGRATION=1`, which turns the
Redis/OTEL skips into failures — a misconfigured job cannot silently
skip the services it exists to verify. Locally the same tests skip
cleanly when the service/package is absent; to run them for real:

```bash
pip install -r backend/requirements.txt \
  -r backend/requirements-redis.txt -r backend/requirements-otel.txt
TEST_REDIS_URL=redis://127.0.0.1:6379/0 \
PARALLAX_REQUIRE_REAL_SERVICE_INTEGRATION=1 \
  python -m pytest backend/tests/test_real_service_integrations.py -v -rs
```

(`TEST_REDIS_URL` and `PARALLAX_REQUIRE_REAL_SERVICE_INTEGRATION` are
test-only variables, not application settings; they do not belong in
`.env`/`.env.example`. Point them only at a disposable test Redis —
never a production queue.)

Secret scanning is likewise part of the test/CI story: the
`secret-scan` job runs gitleaks over full history with
`.gitleaks.toml` (upstream defaults, no allowlists), and
`.pre-commit-config.yaml` offers the same check locally on staged
changes. Neither closes a GitGuardian alert by itself — resolution is
manual in GitGuardian (Dec 4 incident resolved Dec 6, 2026); see
`docs/DEPLOYMENT.md` §10 for the record and incident-response steps.
