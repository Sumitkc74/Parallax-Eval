# Deployment availability monitoring — Parallax-Eval

How to check whether the public demo is up, what "up" means for
each half, and what to do when a check fails. This is preparation
only: **no scheduled job, cron, or external monitoring account has
been created.** Wiring one up is an owner decision (options at the
end).

## What is being checked

The demo is split across two hosts (`DEPLOYMENT.md` §12), so it
has two independent failure modes and both are checked:

| Check | URL | Host | Pass means |
|---|---|---|---|
| UI | <https://parallax-eval.sumitkc74.com.np/> | Vercel | HTTP 200 — the Flutter web app shell is served |
| API | <https://parallax-eval-demo.onrender.com/health> | Render | HTTP 200 and JSON `status: "ok"` — the API process is alive; the response also reports its `version` |

`GET /ready` on the API host is the stricter probe (it also checks
the database with `SELECT 1` and returns 503 when the database is
unreachable). Use it when diagnosing, or point `--api-url` at it;
`/health` is the default because it answers even if the database
is the problem, which separates "API down" from "database down".

A UI pass with an API failure means visitors see the app shell but
live data calls fail — the demo is degraded, not fully down. An
API pass with a UI failure means the backend is fine and the
problem is the Vercel deployment or DNS.

## Current expected state (2026-12-29 to 2027-01-01)

**The Render API is suspended until 2027-01-01** because the free
plan's 750 monthly hours were used up. Until it resumes:

- The UI check is expected to **pass** (Vercel is unaffected).
- The API check is expected to **fail** (timeout, connection
  error, or an HTTP error from Render). That failure is the known
  suspension, not a new outage — do not treat it as an incident
  and do not keep re-checking it hoping it changed.
- The first meaningful API check is on/after 2027-01-01, when the
  service resumes automatically. A failure then is worth
  investigating (steps below).

Free-tier hosting also means the API sleeps when idle even in
normal times, so the first request after idle can take tens of
seconds. That is why the checker waits 20 seconds by default: a
slow wake is not downtime. There is no uptime guarantee or SLA on
this deployment, and no availability percentage should be quoted
unless it is computed from recorded check results (below).

## The checker: `scripts/check_availability.py`

Stdlib only, no API key, one plain GET per URL. It never calls an
AI or experiment endpoint, so checking spends no provider quota
and creates no data.

```bash
python scripts/check_availability.py            # check the public demo
python scripts/check_availability.py --timeout 30
python scripts/check_availability.py --json     # machine-readable
# local backend instead:
python scripts/check_availability.py \
  --ui-url http://127.0.0.1:8000/ --api-url http://127.0.0.1:8000/health
```

Output is one plain line per check plus a summary, for example:

```text
OK   UI  https://parallax-eval.sumitkc74.com.np/ (HTTP 200, 412 ms)
DOWN API https://parallax-eval-demo.onrender.com/health (could not reach it (...), 20011 ms)
At least one check failed (see DOWN lines above).
```

Exit codes: `0` every check passed, `1` at least one check
failed, `2` bad arguments. A scheduler or CI step can therefore
alert on a non-zero exit without parsing the text; `--json` gives
the same result as structured data (`ok`, per-check `status`,
`ms`, `detail`).

Do not run it in a tight loop against the public demo: each run is
cheap, but repeated polling burns the shared free-tier rate-limit
budget that real visitors also use (`DEPLOYMENT.md` §12). One
check to answer "is it up?" is enough; if a schedule is ever set
up, every 5–15 minutes is plenty for a portfolio demo.

## When a check fails (outside the known suspension)

1. Re-run once after a minute. A single failure can be a cold
   start, a deploy in progress, or a transient network error;
   two failures minutes apart are a real signal.
2. Read which half failed:
   - **UI down, API up** — check the Vercel deployment status and
     recent deploys; the backend needs no action.
   - **API down, UI up** — check the Render service status first
     (suspended? deploying? crashed?), then its logs. Try
     `--api-url https://parallax-eval-demo.onrender.com/ready`:
     `/health` OK but `/ready` 503 points at the database, not
     the API process.
   - **Both down** — suspect DNS/domain or a wider provider
     outage before suspecting the app.
3. Note the time, which check failed, and the exact output line.
   That record is what makes later availability claims honest;
   without recorded results, say "no monitoring history", not a
   percentage.

## Recording results

If checks are ever run on a schedule, append one line per run
(timestamp UTC, UI result, API result, API version when reported)
to a log the owner controls, and compute any uptime figure only
over the period actually covered, excluding the known
2026-12-29–2027-01-01 suspension only if that exclusion is stated
next to the figure.

## Scheduling options (none created — owner decision)

- **Manual / on demand** (current state): run the script when
  needed, for example after a deploy or on 2027-01-01 when Render
  resumes. Zero cost, no accounts, but no alerting.
- **GitHub Actions schedule**: a workflow that runs the script and
  fails (notifying the owner) on exit 1. Needs a workflow file
  installed by the owner; note scheduled workflows on free plans
  can be delayed and are disabled after long inactivity on forks.
- **External uptime service** (for example UptimeRobot or
  Better Stack free tiers): real alerting by email, but needs a
  new external account and hands the demo URLs to a third party.
  Point it at the same two URLs, interval 5 minutes or slower.
- **Host-native checks**: Render's health check (`/health`, already
  configured in `render.yaml`) restarts an unhealthy service but
  does not alert the owner or watch the Vercel UI; it complements,
  not replaces, the checks above.

Blocked/partial, named:

- **No schedule or alerting exists yet** — this document and the
  checker are the preparation; creating a cron/scheduled job or
  an external account waits for the owner's word.
- **API availability cannot be verified until 2027-01-01** while
  Render is suspended; the checker was validated against a local
  mock server, not by repeated checks against production.
- **No uptime history or SLA** — nothing has been recorded, so no
  availability percentage is claimed.
