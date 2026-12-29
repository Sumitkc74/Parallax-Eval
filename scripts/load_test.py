#!/usr/bin/env python3
"""Local load test for read-only API endpoints (stdlib only).

Usage: python scripts/load_test.py [--base http://127.0.0.1:8000]
       [--requests 200] [--concurrency 10] [--path /health ...]
Never run against the public demo: it would burn free-tier quota
and rate-limit budget. Defaults target localhost only and refuse
non-local hosts unless --allow-remote is passed explicitly.
"""
import argparse
import json
import statistics
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse


def one(url):
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            body = r.read()
            return r.status, (time.perf_counter() - start) * 1000, len(body)
    except Exception as e:  # noqa: BLE001 - report, don't crash run
        return getattr(e, "code", 0), (time.perf_counter() - start) * 1000, 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--requests", type=int, default=200)
    ap.add_argument("--concurrency", type=int, default=10)
    ap.add_argument("--path", action="append",
                    default=["/health", "/api/v1/experiments?limit=5"])
    ap.add_argument("--allow-remote", action="store_true")
    args = ap.parse_args()
    host = urlparse(args.base).hostname or ""
    if host not in ("127.0.0.1", "localhost", "::1") and not args.allow_remote:
        print(f"refusing non-local host {host!r} without --allow-remote")
        return 2
    results = {}
    for path in args.path:
        url = args.base.rstrip("/") + path
        t0 = time.perf_counter()
        with ThreadPoolExecutor(args.concurrency) as ex:
            rows = list(ex.map(one, [url] * args.requests))
        wall = time.perf_counter() - t0
        lat = sorted(r[1] for r in rows)
        ok = sum(1 for r in rows if 200 <= r[0] < 300)
        results[path] = {
            "requests": args.requests, "concurrency": args.concurrency,
            "ok": ok, "errors": args.requests - ok,
            "statuses": sorted({r[0] for r in rows}),
            "rps": round(args.requests / wall, 1),
            "latency_ms": {
                "p50": round(statistics.median(lat), 1),
                "p95": round(lat[int(0.95 * len(lat)) - 1], 1),
                "max": round(lat[-1], 1)},
        }
    print(json.dumps({"base": args.base, "results": results}, indent=2))
    return 0 if all(r["errors"] == 0 for r in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
