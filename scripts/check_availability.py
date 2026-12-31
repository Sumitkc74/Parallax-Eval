#!/usr/bin/env python3
"""Check that the Parallax-Eval demo UI and API are reachable.

Stdlib only. Sends one plain GET to each URL (no API key, no AI
endpoint, nothing that spends provider quota) and prints one plain
line per check. Three checks run by default:

  UI:    https://parallax-eval.sumitkc74.com.np/        (Vercel)
  API:   https://parallax-eval-demo.onrender.com/health (Render)
  READY: https://parallax-eval-demo.onrender.com/ready  (Render)

The UI check is strict too: HTTP 2xx alone never passes. The
HTML must contain the Flutter bootstrap markers
("flutter_bootstrap.js" and "Parallax-Eval", from
mobile/web/index.html), so a generic 200 page, a parked-domain
page, or the wrong service answering on the UI URL fails. This
proves the app shell and its bootstrap script tag are served; it
does not execute JavaScript, so it cannot prove the Flutter app
actually renders in a browser (that needs a headless-browser
smoke test, which this stdlib checker is not).
The API and READY checks are strict: HTTP 2xx alone never passes.
The body must be a valid JSON object whose "status" is exactly
"ok" for /health and exactly "ready" for /ready. Malformed JSON,
a JSON value that is not an object, a missing "status", or any
other status value (for example "unready", or a generic 200 page
from the wrong service) fails the check. /health proves the API
process is alive; /ready additionally proves its database answers,
so they are reported as separate lines: API OK + READY DOWN means
the process is up but the database is not.

Note: the Render demo API is suspended until 2027-01-01 (the free
plan's 750 monthly hours were used up), so API/READY failures
before then are expected, not a new outage. See
docs/AVAILABILITY_MONITORING.md.

Usage:
  python scripts/check_availability.py
  python scripts/check_availability.py --timeout 30
  python scripts/check_availability.py --ui-url http://127.0.0.1:8000/ \
      --api-url http://127.0.0.1:8000/health
  python scripts/check_availability.py --json
  # UI URL that is not the Flutter shell (e.g. local backend root):
  python scripts/check_availability.py --no-ui-markers \
      --ui-url http://127.0.0.1:8000/ \
      --api-url http://127.0.0.1:8000/health
  # Or require different UI markers (repeatable, replaces defaults):
  python scripts/check_availability.py --ui-marker flutter_bootstrap.js
  # While the API is known to be down (Render suspension):
  python scripts/check_availability.py --expect-api-down-until 2027-01-01

--ready-url defaults to the API URL with its last path segment
replaced by "ready" (so .../health -> .../ready). Pass
--ready-url "" to skip the readiness check entirely.

--expect-api-down-until YYYY-MM-DD: before 00:00 UTC on that date
an API failure is reported as WAIT (expected-down) and does not
fail the run, and a READY failure is likewise expected only while
the API check is also failing (the whole Render service is down).
If the API passes but READY fails, that is a real database problem
and fails the run even inside the window. The UI check always
counts. On/after that date the flag has no effect, so a scheduled
run starts alerting again by itself with nothing to remove. A pass
before the date is reported normally.

Exit codes: 0 = every check passed (or only expected Render
failures occurred), 1 = at least one unexpected check failed,
2 = bad arguments (for example a URL that is not http/https).
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from urllib.parse import urlparse, urlunparse

DEFAULT_UI_URL = "https://parallax-eval.sumitkc74.com.np/"
DEFAULT_API_URL = "https://parallax-eval-demo.onrender.com/health"
USER_AGENT = "parallax-eval-availability-check/1.0"
# Both appear in mobile/web/index.html (the <title> and the
# bootstrap <script src>); a built Flutter web shell keeps both.
DEFAULT_UI_MARKERS = ("flutter_bootstrap.js", "Parallax-Eval")


def derive_ready_url(api_url):
    """.../health -> .../ready (last path segment replaced)."""
    parts = urlparse(api_url)
    path = parts.path.rstrip("/")
    if "/" in path:
        path = path.rsplit("/", 1)[0] + "/ready"
    else:
        path = "/ready"
    return urlunparse((parts.scheme, parts.netloc, path, "", "", ""))


def check(name, url, timeout, expected_status=None,
          required_markers=None):
    """GET url once. Return a dict with ok/status/ms/detail.

    With expected_status set, HTTP 2xx is necessary but not
    sufficient: the body must be a JSON object whose "status"
    equals expected_status exactly. With required_markers set,
    the body (decoded as UTF-8, errors replaced) must contain
    every marker, case-insensitively.
    """
    start = time.perf_counter()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.status
            # Read a little so a stalled body still counts as a
            # failure; the full page/body is not needed.
            body = resp.read(65536)
    except urllib.error.HTTPError as e:
        ms = round((time.perf_counter() - start) * 1000)
        return {"name": name, "url": url, "ok": False, "status": e.code,
                "ms": ms, "detail": f"HTTP {e.code} {e.reason}"}
    except Exception as e:  # noqa: BLE001 - report, don't crash
        ms = round((time.perf_counter() - start) * 1000)
        reason = getattr(e, "reason", e)
        return {"name": name, "url": url, "ok": False, "status": 0,
                "ms": ms, "detail": f"could not reach it ({reason})"}
    ms = round((time.perf_counter() - start) * 1000)
    if not 200 <= status < 300:
        return {"name": name, "url": url, "ok": False, "status": status,
                "ms": ms, "detail": f"HTTP {status}"}
    detail = f"HTTP {status}"
    if required_markers:
        text = body.decode("utf-8", errors="replace").lower()
        missing = [m for m in required_markers
                   if m.lower() not in text]
        if missing:
            return {"name": name, "url": url, "ok": False,
                    "status": status, "ms": ms,
                    "detail": f"HTTP {status} but the page is missing "
                              f"Flutter bootstrap marker(s): "
                              f"{', '.join(missing)} — this is not "
                              f"the Parallax-Eval app shell"}
        detail += ", Flutter bootstrap markers present"
    if expected_status is not None:
        try:
            payload = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {"name": name, "url": url, "ok": False,
                    "status": status, "ms": ms,
                    "detail": f"HTTP {status} but body is not valid "
                              f"JSON, so no {expected_status!r} status "
                              f"was reported"}
        if not isinstance(payload, dict):
            return {"name": name, "url": url, "ok": False,
                    "status": status, "ms": ms,
                    "detail": f"HTTP {status} but JSON body is not an "
                              f"object, so no {expected_status!r} "
                              f"status was reported"}
        if "status" not in payload:
            return {"name": name, "url": url, "ok": False,
                    "status": status, "ms": ms,
                    "detail": f"HTTP {status} but JSON has no "
                              f"'status' field, expected "
                              f"{expected_status!r}"}
        if payload["status"] != expected_status:
            return {"name": name, "url": url, "ok": False,
                    "status": status, "ms": ms,
                    "detail": f"HTTP {status} but status is "
                              f"{payload['status']!r}, not "
                              f"{expected_status!r}"}
        detail += f", status {payload['status']}"
        version = payload.get("version")
        if version:
            detail += f", version {version}"
    return {"name": name, "url": url, "ok": True, "status": status,
            "ms": ms, "detail": detail}


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Check the demo UI, API health, and API "
                    "readiness URLs once each.")
    ap.add_argument("--ui-url", default=DEFAULT_UI_URL,
                    help=f"UI URL to check (default {DEFAULT_UI_URL})")
    ap.add_argument("--api-url", default=DEFAULT_API_URL,
                    help="API health URL to check; must return JSON "
                         "with status 'ok' "
                         f"(default {DEFAULT_API_URL})")
    ap.add_argument("--ready-url", default=None,
                    help="API readiness URL to check; must return "
                         "JSON with status 'ready'. Default: derived "
                         "from --api-url (.../health -> .../ready). "
                         "Pass an empty string to skip this check")
    ap.add_argument("--ui-marker", action="append", default=None,
                    metavar="TEXT",
                    help="text the UI HTML must contain "
                         "(case-insensitive, repeatable; replaces "
                         "the default Flutter bootstrap markers: "
                         + ", ".join(DEFAULT_UI_MARKERS) + ")")
    ap.add_argument("--no-ui-markers", action="store_true",
                    help="skip the UI marker check (HTTP 2xx only); "
                         "for a --ui-url that is not the Flutter "
                         "shell, e.g. a local backend root")
    ap.add_argument("--timeout", type=float, default=20.0,
                    help="seconds to wait for each check (default 20; "
                         "a sleeping free-tier API can be slow to wake)")
    ap.add_argument("--json", action="store_true",
                    help="print results as JSON instead of plain lines")
    ap.add_argument("--expect-api-down-until", metavar="YYYY-MM-DD",
                    help="before 00:00 UTC on this date, API failure "
                         "(and READY failure while the API is also "
                         "down) is expected (known suspension) and "
                         "does not fail the run; no effect on/after "
                         "that date")
    args = ap.parse_args(argv)

    expect_until = None
    if args.expect_api_down_until:
        try:
            expect_until = datetime.strptime(
                args.expect_api_down_until, "%Y-%m-%d").replace(
                    tzinfo=timezone.utc)
        except ValueError:
            print("error: --expect-api-down-until "
                  f"{args.expect_api_down_until!r} is not a YYYY-MM-DD date",
                  file=sys.stderr)
            return 2

    if args.no_ui_markers and args.ui_marker:
        print("error: --no-ui-markers and --ui-marker cannot be "
              "combined", file=sys.stderr)
        return 2
    if args.ui_marker is not None and any(
            not m.strip() for m in args.ui_marker):
        print("error: --ui-marker must not be empty", file=sys.stderr)
        return 2
    if args.timeout <= 0:
        print("error: --timeout must be greater than 0", file=sys.stderr)
        return 2
    ready_url = (derive_ready_url(args.api_url)
                 if args.ready_url is None else args.ready_url)
    urls = [("--ui-url", args.ui_url), ("--api-url", args.api_url)]
    if ready_url:
        urls.append(("--ready-url", ready_url))
    for label, url in urls:
        if urlparse(url).scheme not in ("http", "https") \
                or not urlparse(url).netloc:
            print(f"error: {label} {url!r} is not an http(s) URL",
                  file=sys.stderr)
            return 2

    ui_markers = (() if args.no_ui_markers
                  else tuple(args.ui_marker or DEFAULT_UI_MARKERS))
    results = [check("UI", args.ui_url, args.timeout,
                     required_markers=ui_markers),
               check("API", args.api_url, args.timeout,
                     expected_status="ok")]
    if ready_url:
        results.append(check("READY", ready_url, args.timeout,
                             expected_status="ready"))
    # Known-suspension window: Render failures before the date are
    # expected, so they are labelled and excluded from the exit
    # code. READY only counts as expected while the API is also
    # down; API up + READY down is a database problem, not the
    # suspension. Per-check "ok" stays the raw result either way.
    in_window = bool(expect_until
                     and datetime.now(timezone.utc) < expect_until)
    api_down = not results[1]["ok"]
    for r in results:
        if r["name"] == "API":
            r["expected_down"] = in_window and api_down
        elif r["name"] == "READY":
            r["expected_down"] = in_window and api_down and not r["ok"]
        else:
            r["expected_down"] = False
    any_expected = any(r["expected_down"] for r in results)
    all_ok = all(r["ok"] or r["expected_down"] for r in results)

    if args.json:
        print(json.dumps({
            "ok": all_ok,
            "expect_api_down_until": args.expect_api_down_until,
            "checks": results}, indent=2))
    else:
        for r in results:
            if r["ok"]:
                mark = "OK  "
            elif r.get("expected_down"):
                mark = "WAIT"
            else:
                mark = "DOWN"
            note = (f"; expected down until "
                    f"{args.expect_api_down_until} (known suspension)"
                    if r.get("expected_down") else "")
            print(f"{mark} {r['name']:<5} {r['url']} "
                  f"({r['detail']}{note}, {r['ms']} ms)")
        if all_ok and any_expected:
            print("UI passed; Render API down as expected until "
                  f"{args.expect_api_down_until}.")
        elif all_ok:
            print("All checks passed.")
        else:
            print("At least one check failed (see DOWN lines above).")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
