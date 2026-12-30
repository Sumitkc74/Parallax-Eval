# Deployment availability monitoring — Parallax-Eval

How to check whether the public demo is up, what "up" means for
each part, and what to do when a check fails.

**Current state:** the GitHub Actions schedule **is installed**
(the owner added `.github/workflows/availability-check.yml` by
hand in commit `4176580`, polling every 15 minutes), and the
release **`v0.1.0` exists**. The prepared copy in
`docs/ci-availability-check.yml` has since been revised — every
6 hours instead of 15 minutes, plus an explicit `/ready` check —
and that revision is **not** in the installed workflow yet.
Updating the installed copy is an owner step (the push connector
cannot write `.github/workflows/`); exact steps are under
"Updating the installed workflow" below. Until then the installed
15-minute schedule is what actually runs.

## What is being checked

The demo is split across two hosts (`DEPLOYMENT.md` §12), and the
API itself has two distinct failure modes, so three checks run:

| Check | URL | Host | Pass means |
|---|---|---|---|
| UI | <https://parallax-eval.sumitkc74.com.np/> | Vercel | HTTP 2xx — the Flutter web app shell is served |
| API | <https://parallax-eval-demo.onrender.com/health> | Render | HTTP 2xx **and** a JSON object with `status` exactly `"ok"` — the API process is alive; the response also reports its `version` |
| READY | <https://parallax-eval-demo.onrender.com/ready> | Render | HTTP 2xx **and** a JSON object with `status` exactly `"ready"` — the database also answers (`SELECT 1`); 503 / `"unready"` when it does not |

The API and READY checks are strict: a generic HTTP 200 never
passes them. Malformed JSON, a JSON value that is not an object, a
missing `status` field, or any other status value (including
`"ready"` answering `/health`, `"ok"` answering `/ready`, or a
wrong service's 200 page) all fail. That separation is the point:
API OK + READY DOWN means the process is up but the database is
not; UI OK + API DOWN means visitors see the app shell but live
data calls fail (degraded, not fully down); API/READY OK + UI DOWN
means the backend is fine and the problem is the Vercel deployment
or DNS.

## Polling frequency vs Render free hours

This is why the prepared workflow now polls **every 6 hours**, not
every 15 minutes:

- A Render free web service sleeps after about 15 minutes without
  traffic, and every wake keeps it awake for at least that idle
  window. Polling every 15 minutes therefore effectively never
  lets it sleep: roughly 24 awake-hours/day, about **720 h/month
  for this one service** — nearly the entire shared 750 h/month
  free allowance whose exhaustion suspended the demo services on
  2026-12-29. The monitor would cause the outage it watches for.
- Every 6 hours is 4 wakes/day: roughly 1 awake-hour/day, about
  **30 h/month**, plus whatever real visitor traffic adds. The
  cost is detection latency — a failure can go unnoticed for up to
  ~6 hours — which is acceptable for a portfolio demo with no SLA.
- The same logic applies to any external uptime service: point it
  at the UI URL as often as you like (Vercel does not bill awake
  hours this way), but keep Render API/READY polling at 6-hourly
  or slower unless the service moves to a paid plan.

While the service is suspended (below) polling wakes nothing and
spends no hours; the 6-hour change matters from the 2027-01-01
resume onward, so ideally update the installed workflow before
then.

## Current expected state (2026-12-29 to 2027-01-01)

**The Render API is suspended until 2027-01-01** because the free
plan's 750 monthly hours were used up. Until it resumes:

- The UI check is expected to **pass** (Vercel is unaffected).
- The API and READY checks are expected to **fail** (timeout,
  connection error, or an HTTP error from Render). That failure
  is the known suspension, not a new outage — do not treat it as
  an incident and do not keep re-checking it hoping it changed.
- The first meaningful API/READY checks are on/after 2027-01-01,
  when the service resumes automatically. A failure then is worth
  investigating (steps below).

Free-tier hosting also means the API sleeps when idle even in
normal times, so the first request after idle can take tens of
seconds. That is why the checker waits 20 seconds by default (30
in the workflow): a slow wake is not downtime. There is no uptime
guarantee or SLA on this deployment, and no availability
percentage should be quoted unless it is computed from recorded
check results (below).

## The checker: `scripts/check_availability.py`

Stdlib only, no API key, one plain GET per URL. It never calls an
AI or experiment endpoint, so checking spends no provider quota
and creates no data. Strictness is covered by
`backend/tests/test_check_availability.py` (malformed JSON,
generic 200, missing/wrong status, unready, expected-down rules).

```bash
python scripts/check_availability.py            # check the public demo
python scripts/check_availability.py --timeout 30
python scripts/check_availability.py --json     # machine-readable
# while the API is known to be down (Render suspension, below):
python scripts/check_availability.py --expect-api-down-until 2027-01-01
# local backend instead (/ready is derived from --api-url):
python scripts/check_availability.py \
  --ui-url http://127.0.0.1:8000/ --api-url http://127.0.0.1:8000/health
# skip the readiness check:
python scripts/check_availability.py --ready-url ""
```

`--ready-url` defaults to the API URL with its last path segment
replaced by `ready` (`.../health` → `.../ready`); pass it
explicitly to check a different readiness URL, or `""` to skip.

Output is one plain line per check plus a summary, for example:

```text
OK   UI    https://parallax-eval.sumitkc74.com.np/ (HTTP 200, 412 ms)
DOWN API   https://parallax-eval-demo.onrender.com/health (could not reach it (...), 20011 ms)
DOWN READY https://parallax-eval-demo.onrender.com/ready (could not reach it (...), 20011 ms)
At least one check failed (see DOWN lines above).
```

Exit codes: `0` every check passed (or only the expected Render
failures below occurred), `1` at least one unexpected check
failed, `2` bad arguments. A scheduler or CI step can therefore
alert on a non-zero exit without parsing the text; `--json` gives
the same result as structured data (`ok`, per-check `status`,
`ms`, `detail`, `expected_down`).

`--expect-api-down-until YYYY-MM-DD` exists for the known Render
suspension: before 00:00 UTC on that date an API failure is
printed as `WAIT ... expected down until <date> (known
suspension)` and does not fail the run, and a READY failure is
likewise expected **only while the API check is also failing**
(the whole Render service is down). If the API passes but READY
fails inside the window, that is a real database problem and
fails the run. A UI failure always fails the run. On/after that
date the flag has no effect, so the installed schedule starts
alerting on a still-down API by itself — nothing has to be
remembered or removed on 2027-01-01. A pass before the date
(early resume) is reported as a normal pass. That is the whole
mechanism: no state file, no suppression list, and the raw
per-check result is still printed and present in `--json` either
way.

Do not run it in a tight loop against the public demo: each run
wakes the Render service and keeps it awake (see "Polling
frequency" above) and burns the shared free-tier rate-limit
budget that real visitors also use (`DEPLOYMENT.md` §12). One
check to answer "is it up?" is enough.

## When a check fails (outside the known suspension)

1. Re-run once after a minute. A single failure can be a cold
   start, a deploy in progress, or a transient network error;
   two failures minutes apart are a real signal.
2. Read which part failed:
   - **UI down, API/READY up** — check the Vercel deployment
     status and recent deploys; the backend needs no action.
   - **API down, UI up** — check the Render service status first
     (suspended? deploying? crashed?), then its logs.
   - **API up, READY down** — the process is alive but the
     database is unreachable; check the database service and the
     API logs, not the web service.
   - **All down** — suspect DNS/domain or a wider provider
     outage before suspecting the app.
3. Note the time, which check failed, and the exact output line.
   That record is what makes later availability claims honest;
   without recorded results, say "no monitoring history", not a
   percentage.

## Recording results

Scheduled runs are recorded in the repository's Actions tab
(each run's log has the OK/WAIT/DOWN lines and the API version).
Compute any uptime figure only over the period actually covered
by those runs, state the polling interval next to it, and
exclude the known 2026-12-29–2027-01-01 suspension only if that
exclusion is stated next to the figure. GitHub cron can be
delayed or dropped under load, so run history is an approximation
of availability, not an SLA measurement.

## Updating the installed workflow (owner step, pending)

The installed `.github/workflows/availability-check.yml` (commit
`4176580`) still polls every 15 minutes and does not pass
`--ready-url` explicitly. The prepared copy
`docs/ci-availability-check.yml` is the revised version (6-hourly,
explicit `/ready`). It deliberately lives under `docs/`: the
GitHub connector used for pushes cannot write workflow files
(403), so the revision cannot be installed by a normal push, and
the local clone's `.github/` may be stale relative to the
installed copy — do not edit it locally and assume it matches.
The owner updates the installed copy one of these ways:

**Option A — GitHub web UI (no local clone needed):**

1. Open the repository on GitHub, go to
   `.github/workflows/availability-check.yml`, and choose
   **Edit this file** (pencil icon).
2. Replace its whole content with everything **below** the
   `# ---8<---` marker line in `docs/ci-availability-check.yml` —
   not the header comments above it. (Equivalently, make just
   the two edits: cron `"*/15 * * * *"` → `"17 */6 * * *"`, and
   add the `--ready-url` line to the run command.)
3. Commit directly to `main`. Scheduled workflows only run from
   the default branch.
4. Open the **Actions** tab, select **Availability Check**, and
   use **Run workflow** once to prove the updated copy works.
   Expected result while Render is suspended: a green run whose
   log shows `OK` for the UI and `WAIT` for API and READY
   (expected down until 2027-01-01). A red run, or a `DOWN`
   line, means something else is wrong — see "When a check
   fails" above.
5. Check **Settings → Notifications** on GitHub: a failed
   scheduled run only reaches the owner if workflow-failure
   notifications are enabled there.

**Option B — local git:** copy the below-the-marker content to
`.github/workflows/availability-check.yml` in a clone that is up
to date with `main` (so it contains the installed `4176580`
version), commit, and push to `main` with credentials allowed to
write workflow files (a personal access token needs the
`workflow` scope). Then do steps 4–5 above.

Either way, no further edit is needed on 2027-01-01: the
`--expect-api-down-until 2027-01-01` flag stops suppressing
Render failures by itself at 00:00 UTC that day, so the first
scheduled runs after Render resumes are real checks. If Render's
actual resume moment is later that day and those first runs fail
for that reason alone, bump the date in the installed workflow by
a day rather than disabling it. Removing the flag later is
optional tidiness, not a correctness step.

Caveats, so nobody over-trusts it: GitHub cron runs in UTC, can
be delayed or dropped under load, and scheduled workflows are
disabled in forks and after long repository inactivity. This is
a "tell me if it broke" check at 6-hour granularity, not an
uptime SLA.

Blocked/partial, named:

- **Installed workflow not yet updated** — the schedule exists
  (installed in `4176580`, 15-minute polling), but the revised
  6-hourly + explicit-`/ready` prepared copy in
  `docs/ci-availability-check.yml` takes effect only after the
  owner updates `.github/workflows/availability-check.yml` (web
  UI or local git, steps above); the push connector cannot do
  it. Until then, 15-minute polling will keep the Render service
  awake after it resumes and burn the free-hours allowance.
- **API/READY availability cannot be verified until 2027-01-01**
  while Render is suspended; the strict checker was validated by
  unit tests with a mocked transport, not against production.
- **No uptime percentage** — scheduled runs exist in the Actions
  tab from installation onward, but no figure has been computed
  from them, so none is claimed.
