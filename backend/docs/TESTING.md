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
| `mobile-test` | Flutter 3.50.1 (pinned): `flutter analyze --no-fatal-infos`, `flutter test`. |
| `dependency-audit` | `pip-audit` on `backend/requirements.txt`, `requirements-redis.txt`, and `requirements-otel.txt`. |
| `secret-scan` | gitleaks over full history. |
| `docker-compose` | `docker compose config -q`, builds the image (including `INSTALL_REDIS`/`INSTALL_OTEL` optional deps), starts the stack on a fresh volume, waits for `/ready` (proving entrypoint migrations), checks `alembic current` and that protected routes reject missing `X-API-Key` (401) and accept the configured key. |

Not run in CI: the `app.cli compare` safety gate (it needs a running API
and two existing experiment IDs — it is a manual/local gate, see README),
coverage reporting, and any live-provider evaluation.
