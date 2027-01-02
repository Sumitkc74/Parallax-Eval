# Deployment availability monitoring — Parallax-Eval

How to check whether the public demo is up, what "up" means for
each part, and what to do when a check fails.

**Current state:** the GitHub Actions availability schedule
**is installed and polls every 6 hours** (explicit `/ready`
check included; the copy in `docs/ci-availability-check.yml`
matches the installed workflow), the headless-browser
**ui-render-smoke workflow is also installed** (commit
`b5fe32c`, run #3 success), and the release **`v0.1.0`
exists**. History: the owner first installed the availability
workflow by hand in commit `4176580` polling every 15 minutes;
the 6-hourly revision has since been installed, so the
15-minute schedule no longer runs.

## What is being checked

The demo is split across two hosts (`DEPLOYMENT.md` §12), and the
API itself has two distinct failure modes, so three checks run:

| Check | URL | Host | Pass means |
|---|---|---|---|
| UI | <https://parallax-eval.sumitkc74.com.np/> | Vercel | HTTP 2xx **and** the HTML contains both Flutter bootstrap markers (`flutter_bootstrap.js` and `Parallax-Eval`, from `mobile/web/index.html`) — the Flutter web app shell is served, not a generic 200 page |
| API | <https://parallax-eval-demo.onrender.com/health> | Render | HTTP 2xx **and** a JSON object with `status` exactly `"ok"` — the API process is alive; the response also reports its `version` |
| READY | <https://parallax-eval-demo.onrender.com/ready> | Render | HTTP 2xx **and** a JSON object with `status` exactly `"ready"` — the database also answers (`SELECT 1`); 503 / `"unready"` when it does not |

All three checks are strict: a generic HTTP 200 never passes
any of them. The UI check additionally requires the Flutter
bootstrap markers above, so a parked-domain page, a wrong
service, or an API JSON body answering on the UI URL all fail
(verified locally 2026-12-31: the backend root, which contains
"Parallax-Eval" but no `flutter_bootstrap.js`, fails the UI
Honest limit: this is an HTML-shell check, not a browser test — it does not execute JavaScript, so
it cannot prove the Flutter app renders, the canvas paints, or
the app can reach the API from a visitor's browser. That gap is
covered separately by the installed ui-render-smoke workflow
(headless browser; see the last section), which proves boot/
render only, not interactions. The API and READY checks are
strict in the same spirit: Malformed JSON, a JSON value that is not an object, a
missing `status` field, or any other status value (including
`"ready"` answering `/health`, `"ok"` answering `/ready`, or a
wrong service's 200 page) all fail. That separation is the point:
API OK + READY DOWN means the process is up but the database is
not; UI OK + API DOWN means visitors see the app shell but live
data calls fail (degraded, not fully down); API/READY OK + UI DOWN
means the backend is fine and the problem is the Vercel deployment
or DNS.

## Polling frequency vs Render free hours

This is why the installed workflow polls **every 6 hours**, not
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
spends no hours; the installed 6-hourly schedule is what runs
from the 2027-01-01 resume onward.

### Options considered (detection latency vs free hours)

Awake-hour estimates assume each API/READY poll wakes the Render
service and it then stays awake for the ~15-minute idle window
(0.25 h) if no visitor traffic arrives; real traffic only adds.
The 750 h/month allowance is shared across the owner's free
services, so this service's share must leave room for the
others. Detection latency is the worst case (failure just after
a poll); average latency is roughly half the interval, plus
GitHub cron delay, which can add minutes and occasionally drop
a run entirely.

| Option | API/READY polls | Est. awake h/month (this service) | Worst-case detection latency | Verdict |
|---|---|---:|---|---|
| Poll every 15 min (original install, replaced) | 96/day | ~720 (effectively never sleeps) | ~15 min | Rejected: alone nearly exhausts the shared 750 h; caused the 2026-12-29 suspension pattern |
| Poll hourly | 24/day | ~180 | ~1 h | Possible, but a large share of a shared allowance for a demo with no SLA |
| **Poll every 6 hours (installed)** | **4/day** | **~30** | **~6 h** | **Chosen**: small share of the allowance; a demo outage found within hours, not minutes |
| Poll daily | 1/day | ~7.5 | ~24 h | Cheapest; a broken demo can sit unnoticed for a day |
| UI-only frequent + API/READY 6-hourly | UI any interval (Vercel), API 4/day | ~30 | UI ~minutes, API ~6 h | Compatible with the chosen option: the UI check costs no Render hours, so an external uptime service may poll the UI often; it cannot see API/DB failure |
| Paid always-on Render plan | any interval | n/a (no sleep, no free-hours budget) | minutes | Removes the tradeoff entirely, at a recurring cost; not pursued for a portfolio demo — owner decision if the demo ever needs an SLA |
| No scheduled check (manual only) | 0 | 0 | unbounded | Rejected: silent breakage until a visitor or the owner happens to look |

The 6-hour choice is a deliberate trade: slower detection in
exchange for not spending the free allowance on the monitor
itself. If the demo's audience or importance grows, revisit
hourly (budget permitting) or the paid plan — do not quietly
tighten the cron back to 15 minutes.

## Current expected state

Render resumed on 2027-01-01 after the 2026-12-29–2027-01-01
free-hours suspension, so API/READY failures are real signals
again (the `--expect-api-down-until 2027-01-01` flag in the
installed workflow no longer suppresses anything). Free-tier
hosting still means the API sleeps when idle, so the first
request after idle can take tens of seconds; that is why the
checker waits 20 seconds by default (30 in the workflow): a
slow wake is not downtime. There is no uptime guarantee or SLA
on this deployment, and no availability percentage should be
quoted unless it is computed from recorded check results
(below).

## The checker: `scripts/check_availability.py`

Stdlib only, no API key, one plain GET per URL. It never calls an
AI or experiment endpoint, so checking spends no provider quota
and creates no data. Strictness is covered by
`backend/tests/test_check_availability.py` (UI generic 200 /
missing either Flutter marker, malformed JSON, missing/wrong
status, unready, expected-down rules; 28 tests, passing
2026-12-31).

```bash
python scripts/check_availability.py            # check the public demo
python scripts/check_availability.py --timeout 30
python scripts/check_availability.py --json     # machine-readable
# while the API is known to be down (Render suspension, below):
python scripts/check_availability.py --expect-api-down-until 2027-01-01
# local backend instead (/ready is derived from --api-url;
# --no-ui-markers because a backend root is not the Flutter shell):
python scripts/check_availability.py --no-ui-markers \
  --ui-url http://127.0.0.1:8000/ --api-url http://127.0.0.1:8000/health
# skip the readiness check:
python scripts/check_availability.py --ready-url ""
# require different UI markers (repeatable, replaces the defaults):
python scripts/check_availability.py --ui-marker flutter_bootstrap.js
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

## Installed workflows (history and how to update)

Both workflows are installed: `.github/workflows/availability-check.yml`
(6-hourly, explicit `/ready`) and
`.github/workflows/ui-render-smoke.yml` (daily headless-browser
render check, installed in commit `b5fe32c`, run #3 success).
The copies in `docs/ci-availability-check.yml` and
`docs/ci-ui-render-smoke.yml` are the reference copies; the push
connector cannot write `.github/workflows/` (403), so any future
workflow change is an owner step: edit the installed file in the
GitHub web UI (or push with credentials carrying the `workflow`
scope), keep the `docs/ci-*.yml` copy in sync in the same change,
then use **Run workflow** once to prove the updated copy works.
Scheduled workflows only run from the default branch, and a
failed scheduled run only reaches the owner if workflow-failure
notifications are enabled in **Settings → Notifications**.

Caveats, so nobody over-trusts it: GitHub cron runs in UTC, can
be delayed or dropped under load, and scheduled workflows are
disabled in forks and after long repository inactivity. This is
a "tell me if it broke" check at 6-hour granularity, not an
uptime SLA.

Blocked/partial, named:

- **No uptime percentage** — scheduled runs exist in the Actions
  tab from installation onward, but no figure has been computed
  from them, so none is claimed.
- **Render smoke proves boot/render only** — not interactions,
  API health, physical devices, or screen readers.

## Headless-browser rendering smoke (installed)

`scripts/check_ui_render.py` drives a real headless
Chrome/Chromium (found via `--chrome`, `$CHROME_BIN`, or PATH),
lets the page run, and requires Flutter's rendered view elements
(`flutter-view`/`flt-glass-pane`/`flt-scene-host`) in the post-JS
DOM — the static shell alone never passes (no static grep,
e.g. for a version string). It checks the Vercel deployment
URL <https://parallax-eval-demo.vercel.app/> (the script
default and the workflow `--url`), not the custom domain.
The daily workflow **is installed** as
`.github/workflows/ui-render-smoke.yml` (commit `b5fe32c`,
run #3 success); `docs/ci-ui-render-smoke.yml` is the reference
copy. Local proof 2026-12-31: passes a JS-rendered fixture page
in headless Chromium and correctly fails the static shell; it
could not be run against the live UI from the dev VM (Chrome
there cannot reach the CanvasKit CDN through the VM's egress
proxy — a VM network limit, not evidence about the live site).
This proves boot/render only, not interactions, API health,
physical devices, or screen readers.
