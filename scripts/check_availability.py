#!/usr/bin/env python3
"""Check that the Parallax-Eval demo UI and API are reachable.

Stdlib only. Sends one plain GET to each URL (no API key, no AI
endpoint, nothing that spends provider quota) and prints one plain
line per check.

Defaults check the public demo:
  UI:  https://parallax-eval.sumitkc74.com.np/        (Vercel)
  API: https://parallax-eval-demo.onrender.com/health (Render)

Note: the Render demo API is suspended until 2027-01-01 (the free
plan's 750 monthly hours were used up), so an API failure before
then is expected, not a new outage. See
docs/AVAILABILITY_MONITORING.md.

Usage:
  python scripts/check_availability.py
  python scripts/check_availability.py --timeout 30
  python scripts/check_availability.py --ui-url http://127.0.0.1:8000/ \
      --api-url http://127.0.0.1:8000/health
  python scripts/check_availability.py --json

Exit codes: 0 = every check passed, 1 = at least one check failed,
2 = bad arguments (for example a URL that is not http/https).
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

DEFAULT_UI_URL = "https://parallax-eval.sumitkc74.com.np/"
DEFAULT_API_URL = "https://parallax-eval-demo.onrender.com/health"
USER_AGENT = "parallax-eval-availability-check/1.0"


def check(name, url, timeout):
    """GET url once. Return a dict with ok/status/ms/detail."""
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
    # For the API check, also require its JSON status to say ok
    # (or ready, for /ready), so a wrong or degraded service
    # answering 200 does not pass as healthy.
    if name == "API":
        try:
            payload = json.loads(body.decode("utf-8", "replace"))
        except (ValueError, UnicodeDecodeError):
            payload = None
        if isinstance(payload, dict) and "status" in payload:
            if payload["status"] not in ("ok", "ready"):
                return {"name": name, "url": url, "ok": False,
                        "status": status, "ms": ms,
                        "detail": f"HTTP {status} but health status "
                                  f"is {payload['status']!r}, not 'ok'"}
            version = payload.get("version")
            detail += f", health status {payload['status']}"
            if version:
                detail += f", version {version}"
    return {"name": name, "url": url, "ok": True, "status": status,
            "ms": ms, "detail": detail}


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Check the demo UI and API health URLs once each.")
    ap.add_argument("--ui-url", default=DEFAULT_UI_URL,
                    help=f"UI URL to check (default {DEFAULT_UI_URL})")
    ap.add_argument("--api-url", default=DEFAULT_API_URL,
                    help="API health URL to check "
                         f"(default {DEFAULT_API_URL})")
    ap.add_argument("--timeout", type=float, default=20.0,
                    help="seconds to wait for each check (default 20; "
                         "a sleeping free-tier API can be slow to wake)")
    ap.add_argument("--json", action="store_true",
                    help="print results as JSON instead of plain lines")
    args = ap.parse_args(argv)

    if args.timeout <= 0:
        print("error: --timeout must be greater than 0", file=sys.stderr)
        return 2
    for label, url in (("--ui-url", args.ui_url),
                       ("--api-url", args.api_url)):
        if urlparse(url).scheme not in ("http", "https") \
                or not urlparse(url).netloc:
            print(f"error: {label} {url!r} is not an http(s) URL",
                  file=sys.stderr)
            return 2

    results = [check("UI", args.ui_url, args.timeout),
               check("API", args.api_url, args.timeout)]
    all_ok = all(r["ok"] for r in results)

    if args.json:
        print(json.dumps({"ok": all_ok, "checks": results}, indent=2))
    else:
        for r in results:
            mark = "OK  " if r["ok"] else "DOWN"
            print(f"{mark} {r['name']:<3} {r['url']} "
                  f"({r['detail']}, {r['ms']} ms)")
        print("All checks passed." if all_ok else
              "At least one check failed (see DOWN lines above).")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
