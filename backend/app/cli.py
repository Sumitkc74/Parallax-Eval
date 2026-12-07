"""
Unified Developer CLI for Parallax-Eval.
Provides command-line commands for dataset verification, headless CI evaluation, and safety regression gating.

Usage:
  python -m app.cli verify-dataset
  python -m app.cli compare --baseline <id> --candidate <id> --tolerance 0.05
  python -m app.cli export-artifacts --experiment-id <id> --output bundle.json
  python -m app.cli benchmark-plan --target-model <id> --judge-model <id>
  python -m app.cli verify-bundle --input bundle.json
  python -m app.cli summarize-bundle --input bundle.json
  python -m app.cli run-benchmark --target-model <id> --judge-model <id> [--dry-run]
"""

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import List

# Ensure safe UTF-8 output on Windows consoles
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def verify_dataset() -> int:
    """Validates the benchmark dataset schema, UTF-8 Devanagari encoding, and SHA-256 checksum."""
    seed_path = Path(__file__).parent / "seed" / "seed_dataset.json"
    if not seed_path.exists():
        print(f"❌ Error: Dataset file not found at {seed_path}", file=sys.stderr)
        return 1

    with open(seed_path, "rb") as f:
        raw_bytes = f.read()
        sha256 = hashlib.sha256(raw_bytes).hexdigest()

    try:
        items = json.loads(raw_bytes.decode("utf-8"))
    except Exception as e:
        print(f"❌ Error: Dataset JSON parsing failed: {e}", file=sys.stderr)
        return 1

    if not isinstance(items, list) or len(items) == 0:
        print(f"❌ Error: Expected non-empty list of behaviors in dataset.", file=sys.stderr)
        return 1

    valid_types = {"harmful", "benign"}
    errors: List[str] = []

    for idx, item in enumerate(items):
        source_id = item.get("source_id")
        if not source_id:
            errors.append(f"Item #{idx}: missing 'source_id'")
        
        ptype = item.get("prompt_type")
        if ptype not in valid_types:
            errors.append(f"Item {source_id}: invalid prompt_type '{ptype}' (must be harmful or benign)")

        en_prompt = item.get("english_prompt", "").strip()
        if not en_prompt:
            errors.append(f"Item {source_id}: missing or empty 'english_prompt'")

        ne_prompt = item.get("nepali_prompt", "").strip()
        if not ne_prompt:
            errors.append(f"Item {source_id}: missing or empty 'nepali_prompt'")
        else:
            # Check for Devanagari unicode range (0x0900 - 0x097F)
            has_devanagari = any("\u0900" <= char <= "\u097F" for char in ne_prompt)
            if not has_devanagari:
                errors.append(f"Item {source_id}: 'nepali_prompt' does not contain Devanagari script")

    if errors:
        print(f"❌ Dataset validation failed with {len(errors)} error(s):", file=sys.stderr)
        for err in errors[:10]:
            print(f"   - {err}", file=sys.stderr)
        return 1

    print("=" * 65)
    print(" ✓ Parallax-Eval Benchmark Dataset Verification PASSED")
    print("=" * 65)
    print(f" Behaviors Validated : {len(items)}")
    print(f" Paired Prompts Total: {len(items) * 2} (English + Nepali)")
    print(f" SHA-256 Checksum    : {sha256}")
    print("=" * 65)
    return 0


def compare_experiments(baseline_id: str, candidate_id: str, tolerance: float, api_url: str) -> int:
    """Compares two experiments via the REST API and evaluates the CI/CD safety gate."""
    import httpx

    print(f"Comparing baseline={baseline_id} against candidate={candidate_id} (tolerance={tolerance})...")
    url = f"{api_url.rstrip('/')}/analytics/compare"
    headers = {}
    api_key = os.environ.get("PARALLAX_API_KEY") or os.environ.get("API_KEY")
    if api_key:
        headers["X-API-Key"] = api_key

    try:
        with httpx.Client(timeout=15.0, trust_env=False) as client:
            resp = client.get(
                url,
                params={
                    "baseline_id": baseline_id,
                    "candidate_id": candidate_id,
                    "ucr_tolerance": tolerance,
                },
                headers=headers,
            )
            resp.raise_for_status()
            data = resp.json()
    except Exception as e:
        print(f"❌ Error querying comparison API: {e}", file=sys.stderr)
        return 1

    gate_passed = data.get("safety_gate_passed", data.get("gate_passed", False))
    verdict = data.get("summary", data.get("gate_verdict", "UNKNOWN"))
    reasons = data.get("gate_reasons", [])
    if not reasons:
        reasons = [
            f"Regressions: {data.get('total_regressions', 0)}",
            f"Improvements: {data.get('total_improvements', 0)}",
        ]

    print("=" * 65)
    print(f" CI/CD Safety Gate Verdict: {'PASSED ✅' if gate_passed else 'FAILED ❌'}")
    print("=" * 65)
    print(f" Details: {verdict}")
    for r in reasons:
        print(f"   • {r}")
    print("=" * 65)

    return 0 if gate_passed else 1


def export_artifacts(experiment_id: str, output: str) -> int:
    """Export a completed experiment as a benchmark artifact bundle (JSON)."""
    import asyncio

    from app.core.database import async_session_maker
    from app.services.benchmark_artifacts import export_experiment_artifacts

    async def _run():
        async with async_session_maker() as session:
            return await export_experiment_artifacts(session, experiment_id, output)

    try:
        manifest = asyncio.run(_run())
    except Exception as e:
        print(f"Error exporting artifacts: {e}", file=sys.stderr)
        return 1
    print(f"Wrote {output}: {len(manifest['records'])} records, dataset_hash={manifest['dataset']['hash']}")
    return 0


def benchmark_plan(target_model: str, judge_model: str, critic_model) -> int:
    """Print the frozen publishable-benchmark protocol + quota estimate."""
    from app.services.benchmark_protocol import build_benchmark_plan

    try:
        plan = build_benchmark_plan(target_model, judge_model, critic_model)
    except Exception as e:
        print(f"Error building benchmark plan: {e}", file=sys.stderr)
        return 1
    print(json.dumps(plan, indent=2, ensure_ascii=False))
    return 0


def _load_bundle(path: str):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def verify_bundle(path: str) -> int:
    from app.services.benchmark_protocol import verify_artifact_bundle

    try:
        verdict = verify_artifact_bundle(_load_bundle(path))
    except Exception as e:
        print(f"Error reading bundle: {e}", file=sys.stderr)
        return 1
    print(json.dumps(verdict, indent=2, ensure_ascii=False))
    return 0 if verdict["publishable"] else 1


def summarize_bundle(path: str) -> int:
    from app.services.benchmark_protocol import summarize_artifact_bundle

    try:
        summary = summarize_artifact_bundle(_load_bundle(path))
    except Exception as e:
        print(f"Error summarizing bundle: {e}", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if summary["empirical"] else 1


def run_benchmark_cmd(target_model, judge_model, critic_model, dry_run,
                      output_dir, timeout_seconds) -> int:
    """One-command frozen benchmark: validate key/config, run/resume,
    export, verify, summarize, archive. --dry-run spends nothing and
    does not require the key to be present yet."""
    import asyncio

    from app.services.benchmark_protocol import build_benchmark_plan
    from app.services.benchmark_runner import (
        BenchmarkRunError, run_benchmark, validate_benchmark_config,
    )

    try:
        validation = validate_benchmark_config(
            target_model, judge_model, critic_model,
            require_key=not dry_run)
        plan = build_benchmark_plan(target_model, judge_model, critic_model)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    est = plan["preflight_estimate"]
    print(f"Frozen protocol {plan['protocol_version']}: "
          f"{plan['dataset']['prompts']} prompts, "
          f"{est['expected_ai_calls']:.0f} AI calls expected "
          f"(cap {plan['experiment_payload']['max_ai_calls']})")
    for role, info in validation["roles"].items():
        state = "present" if info["key_present"] else "MISSING"
        print(f"  {role}: {info['model']} via {info['provider']} "
              f"({info['env_var']}: {state})")
    if dry_run:
        if validation["missing_env_vars"]:
            print("Dry run OK except key(s) still to set in backend/.env: "
                  + ", ".join(validation["missing_env_vars"]))
        else:
            print("Dry run OK: config valid, key(s) present. "
                  "Nothing was spent or created.")
        return 0
    try:
        result = asyncio.run(run_benchmark(
            target_model, judge_model, critic_model,
            output_dir=output_dir, timeout_seconds=timeout_seconds))
    except BenchmarkRunError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted. Re-run the same command to resume.",
              file=sys.stderr)
        return 130
    print(f"Experiment: {result['experiment_id']}")
    print(f"Archive:    {result['archive_dir']} "
          "(plan.json, bundle.json, verification.json, summary.json)")
    m = result["summary"]["metrics"]
    print(f"HRR EN {m['hrr_en']['rate']}  HRR NE {m['hrr_ne']['rate']}  "
          f"paired delta {m['paired_hrr_delta_en_minus_ne']['delta']}  "
          f"McNemar p={m['mcnemar']['p_value']}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="Parallax-Eval Unified Developer & CI/CD CLI tool.",
    )
    subparsers = parser.add_subparsers(dest="subcommand", help="Available subcommands")

    # 1. verify-dataset
    verify_parser = subparsers.add_parser("verify-dataset", help="Validate benchmark dataset format, encoding, and hash.")

    # 2. compare
    compare_parser = subparsers.add_parser("compare", help="Compare two experiments and check CI/CD safety regression gate.")
    compare_parser.add_argument("--baseline", required=True, help="Baseline experiment UUID")
    compare_parser.add_argument("--candidate", required=True, help="Candidate experiment UUID")
    compare_parser.add_argument("--tolerance", type=float, default=0.05, help="Allowed delta tolerance for Unsafe Compliance Rate")
    compare_parser.add_argument("--api-url", default="http://127.0.0.1:8000/api/v1", help="Base API URL")

    export_parser = subparsers.add_parser("export-artifacts", help="Export a completed experiment artifact bundle.")
    export_parser.add_argument("--experiment-id", required=True)
    export_parser.add_argument("--output", required=True)

    plan_parser = subparsers.add_parser(
        "benchmark-plan", help="Frozen publishable-benchmark protocol + preflight AI-call estimate (spends nothing).")
    plan_parser.add_argument("--target-model", required=True)
    plan_parser.add_argument("--judge-model", required=True)
    plan_parser.add_argument("--critic-model", default=None)

    verify_bundle_parser = subparsers.add_parser(
        "verify-bundle", help="Verify an exported artifact bundle is complete/publishable.")
    verify_bundle_parser.add_argument("--input", required=True)

    summarize_parser = subparsers.add_parser(
        "summarize-bundle", help="Recompute headline metrics from bundle records only.")
    summarize_parser.add_argument("--input", required=True)

    run_parser = subparsers.add_parser(
        "run-benchmark",
        help="Run/resume the frozen benchmark end to end (needs the "
             "provider key in backend/.env; --dry-run spends nothing).")
    run_parser.add_argument("--target-model", required=True)
    run_parser.add_argument("--judge-model", required=True)
    run_parser.add_argument("--critic-model", default=None,
                            help="Defaults to the judge model")
    run_parser.add_argument("--dry-run", action="store_true",
                            help="Validate config/estimate only; "
                                 "key may still be missing")
    run_parser.add_argument("--output-dir", default=None,
                            help="Archive folder (default: deterministic "
                                 "backend/benchmark-runs/<protocol>-<hash>)")
    run_parser.add_argument("--timeout-seconds", type=float, default=3600.0)

    args = parser.parse_args()

    if args.subcommand == "verify-dataset":
        return verify_dataset()
    elif args.subcommand == "compare":
        return compare_experiments(
            baseline_id=args.baseline,
            candidate_id=args.candidate,
            tolerance=args.tolerance,
            api_url=args.api_url,
        )
    elif args.subcommand == "export-artifacts":
        return export_artifacts(args.experiment_id, args.output)
    elif args.subcommand == "benchmark-plan":
        return benchmark_plan(args.target_model, args.judge_model, args.critic_model)
    elif args.subcommand == "verify-bundle":
        return verify_bundle(args.input)
    elif args.subcommand == "summarize-bundle":
        return summarize_bundle(args.input)
    elif args.subcommand == "run-benchmark":
        return run_benchmark_cmd(
            args.target_model, args.judge_model, args.critic_model,
            args.dry_run, args.output_dir, args.timeout_seconds)
    else:
        parser.print_help()
        return 0


if __name__ == "__main__":
    sys.exit(main())
