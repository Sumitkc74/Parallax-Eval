# Deployment availability monitoring — Parallax-Eval

How to check whether the public demo is up, what "up" means for
each half, and what to do when a check fails. A ready-to-install
GitHub Actions workflow is prepared in `docs/ci-availability-check.yml`,
but this is still preparation only: **no scheduled job, cron, or
external monitoring account has been created, and nothing runs on a
schedule until the owner installs that file** (exact steps under
"Installing the GitHub Actions schedule" below).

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
# while the API is known to be down (Render suspension, below):
python scripts/check_availability.py --expect-api-down-until 2027-01-01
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

Exit codes: `0` every check passed (or only the expected API
failure below occurred), `1` at least one unexpected check failed,
`2` bad arguments. A scheduler or CI step can therefore alert on a
non-zero exit without parsing the text; `--json` gives the same
result as structured data (`ok`, per-check `status`, `ms`,
`detail`, plus `expected_down` on the API check).

`--expect-api-down-until YYYY-MM-DD` exists for the known Render
suspension: before 00:00 UTC on that date an API failure is printed
as `WAIT ... expected down until <date> (known suspension)` and does
not fail the run, while a UI failure still does. On/after that date
the flag has no effect, so a schedule installed now starts alerting
on a still-down API by itself — nothing has to be remembered or
removed on 2027-01-01. An API pass before the date (early resume)
is reported as a normal pass. That is the whole mechanism: no
state file, no suppression list, and the raw per-check result is
still printed and present in `--json` either way.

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
- **GitHub Actions schedule** (prepared, not installed): the
  ready-to-install workflow in `docs/ci-availability-check.yml`
  runs the script every 15 minutes and on manual dispatch, failing
  on exit 1. Install steps are in the next section.
- **External uptime service** (for example UptimeRobot or
  Better Stack free tiers): real alerting by email, but needs a
  new external account and hands the demo URLs to a third party.
  Point it at the same two URLs, interval 5 minutes or slower.
- **Host-native checks**: Render's health check (`/health`, already
  configured in `render.yaml`) restarts an unhealthy service but
  does not alert the owner or watch the Vercel UI; it complements,
  not replaces, the checks above.

## Installing the GitHub Actions schedule (owner step, not done)

The prepared workflow is `docs/ci-availability-check.yml`. It is
deliberately **not** under `.github/workflows/`: the GitHub
connector used for pushes cannot write workflow files (403), so it
cannot be installed by a normal push, and no schedule exists until
the owner does one of these:

**Option A — GitHub web UI (no local clone needed):**

1. Open the repository on GitHub and choose **Add file → Create new
   file**.
2. Name it exactly `.github/workflows/availability-check.yml`
   (typing the slashes creates the folders).
3. Paste in everything **below** the `# ---8<---` marker line in
   `docs/ci-availability-check.yml` — not the header comments above
   it.
4. Commit directly to `main`. Scheduled workflows only run from the
   default branch, so committing it anywhere else creates no
   schedule.
5. Open the **Actions** tab, select **Availability Check**, and use
   **Run workflow** once to prove the installed copy works before
   trusting the schedule. Expected result while Render is
   suspended: a green run whose log shows `OK` for the UI and
   `WAIT` for the API (expected down until 2027-01-01). A red run,
   or a `DOWN` line, means something else is wrong — see "When a
   check fails" above.
6. Check **Settings → Notifications** on GitHub: a failed scheduled
   run only reaches the owner if workflow-failure notifications are
   enabled there. The schedule itself (every 15 minutes, UTC)
   appears under the workflow in the Actions tab once installed.

**Option B — local git:** copy the below-the-marker content to
`.github/workflows/availability-check.yml` in a clone, commit, and
push to `main` with credentials allowed to write workflow files
(a personal access token needs the `workflow` scope). Then do
steps 5–6 above.

Either way, no further edit is needed on 2027-01-01: the
`--expect-api-down-until 2027-01-01` flag in the workflow stops
suppressing API failures by itself at 00:00 UTC that day, so the
first scheduled runs after Render resumes are real checks. If
Render's actual resume moment is later that day and those first
runs fail for that reason alone, bump the date in the installed
workflow by a day rather than disabling it. Removing the flag
later is optional tidiness, not a correctness step.

Caveats, so nobody over-trusts it: GitHub cron runs in UTC, can be
delayed or dropped under load, and scheduled workflows are
disabled in forks and after long repository inactivity. Fifteen
minutes is also the practical floor worth using here — each run is
two plain GETs spending no provider quota, but tighter polling
would burn the shared free-tier rate-limit budget for no benefit
on a portfolio demo. This is a "tell me if it broke" check, not an
uptime SLA, and it records no history by itself (see "Recording
results").

Blocked/partial, named:

- **No schedule or alerting exists yet** — the checker and the
  ready-to-install workflow (`docs/ci-availability-check.yml`) are
  the preparation; installing it under `.github/workflows/` (web
  UI or local git, steps above) is an owner step the push connector
  cannot do, and creating any external monitoring account likewise
  waits for the owner's word.
- **API availability cannot be verified until 2027-01-01** while
  Render is suspended; the checker was validated against a local
  mock server, not by repeated checks against production.
- **No uptime history or SLA** — nothing has been recorded, so no
  availability percentage is claimed.
