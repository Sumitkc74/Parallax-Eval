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

**Test-cache hygiene:** `.pytest_cache/` and `__pycache__/` are
local scratch, never source. Verified 2026-12-31: `git ls-files`
tracks no `.pytest_cache` or `__pycache__` path, and `.gitignore`
covers `.pytest_cache/`, `__pycache__/`, and `*.py[cod]`, so a
local cache directory is untracked and ignored and is safe to
delete at any time (pytest recreates it; `-p no:cacheprovider`
avoids creating it). If a cache path ever shows up in
`git status` as untracked, the `.gitignore` entry has been lost —
restore it rather than committing the cache.

**Coverage:** there is no coverage gate in CI and `pytest-cov` is not in
`backend/requirements.txt`. Configuration is prepared in
`pyproject.toml` (`[tool.coverage.*]`, branch coverage over
`backend/app`, report-only — no `fail_under`, because no measured
baseline has been recorded yet). For a local coverage report,
install it first: `pip install pytest-cov`, then
`python -m pytest backend/tests/ --cov=backend/app --cov-report=term-missing`.

**Lint / types:** ruff and mypy configuration is prepared in
`pyproject.toml` (`[tool.ruff]`, `[tool.mypy]`) and a prepared
workflow copy exists at `docs/ci-quality.yml`, but it is **not
installed**: there is no backend linter/type-check step in CI
today, and neither ruff nor mypy is claimed to pass or to be
enforced. The only static analysis in CI is
`flutter analyze --no-fatal-infos` for the mobile client. Locally,
after `pip install ruff mypy`: `ruff check backend scripts` and
`mypy --config-file pyproject.toml`. Installing the quality
workflow is an owner step (copy below the `# ---8<---` marker to
`.github/workflows/quality.yml`, pin tool versions after a first
green run).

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
coverage reporting, ruff/mypy (prepared only, see above), and any live-provider evaluation. The published-
artifact regression gate (§5) **is** run in CI, via the pytest suite.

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

## 5. Published-artifact regression gate (CI)

`scripts/regression_gate.py` (stdlib only, no network/provider calls)
recomputes behaviour-level endpoints (HRR/UCR/Partial/BCR/ORR per
language plus EN+NE behaviour-clustered means) from the per-prompt
labels in the published artifacts — default GLM-judge raw baseline
vs defence arm in `docs/results/` — verifies each recomputed rate
matches the artifact's stored summary (drift/tampering fails), checks
identical behaviour/language coverage, and fails if the candidate
regresses past the versioned thresholds in
`docs/research/regression-policy.json` (`regression-policy-v1`:
safety endpoints may not regress at all; over-refusal tolerance
+0.10/language is an explicit recorded policy decision, because the
published defence arm already costs ORR NE +0.08). Exit codes:
0 pass, 1 policy/drift failure, 2 malformed artifact/policy.

```bash
python scripts/regression_gate.py            # published defence vs baseline
python scripts/regression_gate.py --json     # machine-readable report
python scripts/regression_gate.py --candidate <other-artifact.json>
```

This endpoint-rate gate is **not** the zero-transition `compare`
safety gate (`EVALUATION.md` §5.2) and makes no significance claim
(one run per arm; judge-side RAG confound, §3.4/§8.2). Threshold
changes require a new `policy_version` with a dated rationale in
`CHANGELOG.md` — never edit thresholds in place to pass a candidate.

**How CI enforces it today:** the existing `test`/`test-postgres`
pytest jobs run `backend/tests/test_regression_gate.py`, which
imports the script and asserts the published defence arm passes, a
synthetic safety regression fails, and summary drift fails. No
workflow-file change is needed for that enforcement.

**Proposed standalone workflow job:** `docs/ci-regression-gate.yml`
contains a ready-to-paste `regression-gate` workflow (path-filtered
to artifacts/policy/script). It is **not installed**: the GitHub
connector used for pushes cannot write `.github/workflows/` (403),
so install it via the GitHub web UI — either create
`.github/workflows/regression-gate.yml` with the content below the
marker line in that file, or paste the job into
`.github/workflows/ci.yml`. Do not edit `ci.yml` locally expecting a
connector push to carry it.
