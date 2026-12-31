#!/usr/bin/env python3
"""Local load test for read-only API endpoints (stdlib only).

Usage: python scripts/load_test.py [--base http://127.0.0.1:8000]
       [--requests 200] [--concurrency 10] [--path /health ...]
       [--mixed] [--think-ms 0]
Never run against the public demo: it would burn free-tier quota
and rate-limit budget. Defaults target localhost only and refuse
non-local hosts unless --allow-remote is passed explicitly.

--mixed runs the read-heavy mix from docs/LOAD_TEST.md in one
concurrent pool instead of one path at a time: each virtual user
cycles the weighted paths (experiments list 40%, /health 15%,
/ready 15%, behaviors 15%, taxonomy 15% -- all read-only
GETs; the plan's analytics/retrieval/write shares need a seeded
experiment id and are NOT faked here), optionally sleeping
--think-ms between its requests. Per-path and overall p50/p95/p99
are reported. This is a local/staging substitute tool, not a
production capacity measurement.
"""
import argparse
import json
import statistics
import random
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


MIXED_PATHS = (("/api/v1/experiments?limit=5", 40), ("/health", 15),
               ("/ready", 15), ("/api/v1/behaviors?limit=5", 15),
               ("/api/v1/behaviors/taxonomy", 15))


def pct(lat, q):
    if not lat:
        return 0.0
    return round(lat[min(len(lat) - 1, int(q * len(lat)))], 1)


def summarize(rows, wall):
    lat = sorted(r[1] for r in rows)
    ok = sum(1 for r in rows if 200 <= r[0] < 300)
    return {"requests": len(rows), "ok": ok,
            "errors": len(rows) - ok,
            "statuses": sorted({r[0] for r in rows}),
            "rps": round(len(rows) / wall, 1) if wall else 0,
            "latency_ms": {"p50": pct(lat, 0.50),
                           "p95": pct(lat, 0.95),
                           "p99": pct(lat, 0.99),
                           "max": round(lat[-1], 1) if lat else 0}}


def mixed_plan(requests, seed=42):
    """Deterministic weighted path list (unit-tested)."""
    rng = random.Random(seed)
    paths = [p for p, _ in MIXED_PATHS]
    weights = [w for _, w in MIXED_PATHS]
    return rng.choices(paths, weights=weights, k=requests)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--requests", type=int, default=200)
    ap.add_argument("--concurrency", type=int, default=10)
    ap.add_argument("--path", action="append",
                    default=["/health", "/api/v1/experiments?limit=5"])
    ap.add_argument("--allow-remote", action="store_true")
    ap.add_argument("--mixed", action="store_true",
                    help="weighted read-heavy mix in one pool")
    ap.add_argument("--think-ms", type=float, default=0,
                    help="sleep between a worker's requests (mixed)")
    args = ap.parse_args()
    host = urlparse(args.base).hostname or ""
    if host not in ("127.0.0.1", "localhost", "::1") and not args.allow_remote:
        print(f"refusing non-local host {host!r} without --allow-remote")
        return 2
    if args.mixed:
        plan = mixed_plan(args.requests)
        base = args.base.rstrip("/")

        def work(path):
            if args.think_ms:
                time.sleep(args.think_ms / 1000)
            return path, one(base + path)

        t0 = time.perf_counter()
        with ThreadPoolExecutor(args.concurrency) as ex:
            rows = list(ex.map(work, plan))
        wall = time.perf_counter() - t0
        results = {}
        for path, _ in MIXED_PATHS:
            sub = [r for p, r in rows if p == path]
            if sub:
                results[path] = summarize(sub, wall)
        overall = summarize([r for _, r in rows], wall)
        print(json.dumps({"base": args.base, "mode": "mixed",
                          "concurrency": args.concurrency,
                          "think_ms": args.think_ms,
                          "overall": overall,
                          "results": results}, indent=2))
        return 0 if overall["errors"] == 0 else 1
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
                "p99": pct(lat, 0.99),
                "max": round(lat[-1], 1)},
        }
    print(json.dumps({"base": args.base, "results": results}, indent=2))
    return 0 if all(r["errors"] == 0 for r in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
