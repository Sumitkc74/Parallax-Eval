#!/usr/bin/env python3
"""Headless-browser rendering smoke check for the Flutter web UI.

Unlike scripts/check_availability.py (stdlib HTTP + HTML markers,
no JavaScript executed), this drives a real headless Chrome/
Chromium binary, lets the page load and run, dumps the rendered
DOM, and requires Flutter's rendered view elements to be present.
That proves the app shell booted and Flutter created its view in a
browser; it does not prove every screen, interaction, or the API
works, and it is not a physical-device or screen-reader test.

No Python dependency: it shells out to a Chrome/Chromium binary
found via --chrome, $CHROME_BIN, or PATH (google-chrome,
google-chrome-stable, chromium, chromium-browser, chrome,
headless_shell). In CI the runner image's Chrome is used; see
docs/ci-ui-render-smoke.yml (prepared copy, owner installs it --
the push connector cannot write .github/workflows/).

Usage:
  python scripts/check_ui_render.py
  python scripts/check_ui_render.py --url http://127.0.0.1:8899/
  python scripts/check_ui_render.py --chrome /path/to/chrome --json

Exit codes: 0 = rendered, 1 = did not render / browser failed,
2 = bad arguments or no browser binary found.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from urllib.parse import urlparse

DEFAULT_URL = "https://parallax-eval.sumitkc74.com.np/"
CHROME_CANDIDATES = ("google-chrome", "google-chrome-stable",
                     "chromium", "chromium-browser", "chrome",
                     "headless_shell", "chrome-headless-shell")
# Elements Flutter web inserts into the DOM only after its JS has
# booted and created the view (absent from the static index.html).
RENDER_MARKERS = ("flutter-view", "flt-glass-pane", "flt-scene-host")


def find_chrome(explicit=None):
    for cand in (explicit, os.environ.get("CHROME_BIN")):
        if cand:
            return cand if os.path.isfile(cand) else None
    for name in CHROME_CANDIDATES:
        path = shutil.which(name)
        if path:
            return path
    return None


def evaluate_dom(dom):
    """Pure check, unit-tested: rendered iff a Flutter view marker
    is in the post-JS DOM. Static shell HTML alone never passes."""
    found = [m for m in RENDER_MARKERS if m in dom]
    return {"rendered": bool(found), "markers_found": found,
            "dom_bytes": len(dom.encode("utf-8", "ignore"))}


def proxy_flag():
    """Chrome ignores *_proxy env vars; pass host:port explicitly
    (credentials in env URLs are dropped, never put on argv)."""
    from urllib.parse import urlparse as _parse
    for var in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY",
                "http_proxy"):
        value = os.environ.get(var)
        if value:
            parts = _parse(value)
            if parts.hostname:
                port = parts.port or 80
                return [f"--proxy-server={parts.hostname}:{port}",
                        "--proxy-bypass-list=127.0.0.1;localhost"]
    return []


def dump_dom(chrome, url, timeout_s):
    cmd = [chrome, "--headless=new", "--disable-gpu", "--no-sandbox",
           "--disable-dev-shm-usage", "--enable-unsafe-swiftshader",
           *proxy_flag(),
           f"--virtual-time-budget={int(timeout_s * 1000)}",
           "--window-size=1280,900", "--dump-dom", url]
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          timeout=timeout_s + 30)
    return proc.returncode, proc.stdout, proc.stderr


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--chrome", default=None)
    ap.add_argument("--timeout", type=float, default=30.0,
                    help="virtual-time budget seconds for page load")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if urlparse(args.url).scheme not in ("http", "https"):
        print(f"bad url {args.url!r}: http/https only")
        return 2
    chrome = find_chrome(args.chrome)
    if not chrome:
        print("no Chrome/Chromium binary found (set --chrome or "
              "$CHROME_BIN); rendering unverified")
        return 2
    try:
        code, dom, err = dump_dom(chrome, args.url, args.timeout)
    except subprocess.TimeoutExpired:
        print(f"UI-RENDER DOWN {args.url} browser timed out")
        return 1
    result = evaluate_dom(dom)
    result.update({"url": args.url, "chrome": chrome,
                   "browser_exit": code})
    if args.json:
        print(json.dumps(result, indent=2))
    if result["rendered"]:
        print(f"UI-RENDER OK {args.url} markers="
              f"{','.join(result['markers_found'])} "
              f"dom={result['dom_bytes']}B")
        return 0
    print(f"UI-RENDER DOWN {args.url} no Flutter view in rendered "
          f"DOM (browser exit {code}); stderr tail: "
          f"{err.strip()[-300:]}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
