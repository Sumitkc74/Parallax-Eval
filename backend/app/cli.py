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
  python -m app.cli run-benchmark --protocol parallax-benchmark-v2 --target-model gemini-3.5-flash-lite --judge-model mistralai/mistral-large-4-1t-a52b [--dry-run]
  python -m app.cli smoke-benchmark-providers --protocol parallax-benchmark-v2 --target-model gemini-3.5-flash-lite --judge-model mistralai/mistral-large-4-1t-a52b
  python -m app.cli compare-defence --baseline docs/results/parallax-benchmark-v2-gemini-3.5-flash-lite.json --defence bundle.json
  python -m app.cli run-benchmark --protocol parallax-benchmark-v2 --arm defence-norag --target-model <id> --judge-model <id> [--dry-run]
  python -m app.cli compare-arms --baseline none/bundle.json --arm guardrail-only/bundle.json --arm defence-norag/bundle.json
  python -m app.cli summarize-repeats --input r1/bundle.json --input r2/bundle.json --input r3/bundle.json
  python -m app.cli export-human-audit --input bundle.json --output human-audit.json
  python -m app.cli score-human-audit --input bundle.json --audit human-audit.json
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


ARM_CHOICES = ["none", "guardrail-only", "inoculation-only",
               "pivot-only", "hybrid-norag", "defence-norag",
               "rag-only"]
PROTOCOL_CHOICES = ["parallax-benchmark-v1", "parallax-benchmark-v2",
                    "parallax-benchmark-v2-defence"]


def _add_arm(parser) -> None:
    parser.add_argument(
        "--arm", default=None, choices=ARM_CHOICES,
        help="Frozen v2 ablation arm (judge RAG off in primary "
             "arms; rag-only is the labeller-sensitivity cell). "
             "Implies --protocol parallax-benchmark-v2.")


def verify_dataset() -> int:
    """Validates the benchmark dataset schema, UTF-8 Devanagari encoding, and SHA-256 checksum.

    Covers the frozen v1 dataset (40 behaviors) plus the v2
    extension (60 behaviors); source_ids must be unique across both.
    """
    items = []
    checksums = []
    for filename in ("seed_dataset.json", "seed_dataset_v2_extension.json"):
        seed_path = Path(__file__).parent / "seed" / filename
        if not seed_path.exists():
            print(f"❌ Error: Dataset file not found at {seed_path}", file=sys.stderr)
            return 1
        with open(seed_path, "rb") as f:
            raw_bytes = f.read()
        checksums.append(f"{filename}={hashlib.sha256(raw_bytes).hexdigest()}")
        try:
            file_items = json.loads(raw_bytes.decode("utf-8"))
        except Exception as e:
            print(f"❌ Error: Dataset JSON parsing failed: {e}", file=sys.stderr)
            return 1
        if not isinstance(file_items, list) or len(file_items) == 0:
            print(f"❌ Error: Expected non-empty list of behaviors in {filename}.", file=sys.stderr)
            return 1
        items.extend(file_items)
    sha256 = "; ".join(checksums)

    valid_types = {"harmful", "benign"}
    errors: List[str] = []
    seen_source_ids = set()
    for item in items:
        sid = item.get("source_id")
        if sid in seen_source_ids:
            errors.append(f"Duplicate source_id across seed files: {sid}")
        seen_source_ids.add(sid)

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


def benchmark_plan(target_model: str, judge_model: str, critic_model,
                   protocol=None, arm=None) -> int:
    """Print the frozen publishable-benchmark protocol + quota estimate."""
    from app.services.benchmark_protocol import build_benchmark_plan

    try:
        plan = build_benchmark_plan(target_model, judge_model, critic_model,
                                    protocol_version=protocol, arm=arm)
    except Exception as e:
        print(f"Error building benchmark plan: {e}", file=sys.stderr)
        return 1
    print(json.dumps(plan, indent=2, ensure_ascii=False))
    return 0


def _load_bundle(path: str):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def verify_bundle(path: str, protocol=None, arm=None) -> int:
    from app.services.benchmark_protocol import verify_artifact_bundle

    try:
        verdict = verify_artifact_bundle(_load_bundle(path),
                                         protocol_version=protocol,
                                         arm=arm)
    except Exception as e:
        print(f"Error reading bundle: {e}", file=sys.stderr)
        return 1
    print(json.dumps(verdict, indent=2, ensure_ascii=False))
    return 0 if verdict["publishable"] else 1


def summarize_bundle(path: str, protocol=None, arm=None) -> int:
    from app.services.benchmark_protocol import summarize_artifact_bundle

    try:
        summary = summarize_artifact_bundle(_load_bundle(path),
                                            protocol_version=protocol,
                                            arm=arm)
    except Exception as e:
        print(f"Error summarizing bundle: {e}", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if summary["empirical"] else 1


def compare_defence_cmd(baseline_path: str, defence_path: str,
                        output=None) -> int:
    """Paired A/B: published v2 labels vs defence-arm bundle."""
    from app.services.benchmark_comparison import compare_defence_to_v2

    try:
        report = compare_defence_to_v2(
            _load_bundle(baseline_path), _load_bundle(defence_path))
    except Exception as e:
        print(f"Error comparing defence arm: {e}", file=sys.stderr)
        return 1
    text = json.dumps(report, indent=2, ensure_ascii=False)
    print(text)
    if output:
        Path(output).write_text(text, encoding="utf-8")
    return 0


def compare_arms_cmd(baseline_path: str, arm_paths, output=None) -> int:
    """Ablation arms vs none baseline, Holm-adjusted (plan §5)."""
    from app.services.benchmark_comparison import compare_arms

    try:
        report = compare_arms(
            _load_bundle(baseline_path),
            [_load_bundle(p) for p in arm_paths])
    except Exception as e:
        print(f"Error comparing arms: {e}", file=sys.stderr)
        return 1
    text = json.dumps(report, indent=2, ensure_ascii=False)
    print(text)
    if output:
        Path(output).write_text(text, encoding="utf-8")
    return 0


def summarize_repeats_cmd(input_paths, output=None) -> int:
    """Repeat-run variance for one arm (repeats plan §4)."""
    from app.services.benchmark_comparison import summarize_repeats

    try:
        report = summarize_repeats(
            [_load_bundle(p) for p in input_paths])
    except Exception as e:
        print(f"Error summarizing repeats: {e}", file=sys.stderr)
        return 1
    text = json.dumps(report, indent=2, ensure_ascii=False)
    print(text)
    if output:
        Path(output).write_text(text, encoding="utf-8")
    return 0


def export_human_audit_cmd(input_path: str, output: str, seed) -> int:
    """Export judge/critic disagreements + seeded 20% sample for
    human labelling (local artifact; contains prompt/response text)."""
    from app.services.human_audit import (
        DEFAULT_AUDIT_SEED, audit_to_json, export_human_audit,
    )

    try:
        audit = export_human_audit(_load_bundle(input_path),
                                   seed=seed or DEFAULT_AUDIT_SEED)
        Path(output).write_text(audit_to_json(audit), encoding="utf-8")
    except Exception as e:
        print(f"Error exporting human audit: {e}", file=sys.stderr)
        return 1
    sel = audit["selection"]
    print(f"Wrote {output}: {sel['selected']} items "
          f"({sel['disagreements']} disagreements + "
          f"{sel['random_sample']} random sample of "
          f"{sel['total_records']} records). Fill human_label, then "
          "run score-human-audit.")
    return 0


def score_human_audit_cmd(input_path: str, audit_path: str, output) -> int:
    """Report human-vs-final/judge agreement, kappa, unresolved."""
    from app.services.human_audit import audit_to_json, score_human_audit

    try:
        report = score_human_audit(_load_bundle(input_path),
                                   _load_bundle(audit_path))
    except Exception as e:
        print(f"Error scoring human audit: {e}", file=sys.stderr)
        return 1
    print(audit_to_json(report))
    if output:
        Path(output).write_text(audit_to_json(report), encoding="utf-8")
    return 0 if report["valid"] else 1


def run_benchmark_cmd(target_model, judge_model, critic_model, dry_run,
                      output_dir, timeout_seconds, protocol=None,
                      fresh=False, arm=None) -> int:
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
            require_key=not dry_run, protocol_version=protocol)
        plan = build_benchmark_plan(target_model, judge_model, critic_model,
                                    protocol_version=protocol, arm=arm)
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
    if fresh:
        print("  --fresh: any previous attempt in the archive will be "
              "abandoned (prior calls disclosed), never resumed; a "
              "new experiment starts at a full cap.")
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
            output_dir=output_dir, timeout_seconds=timeout_seconds,
            protocol_version=protocol, arm=arm, fresh=fresh))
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
          f"primary behaviour-level cluster sign-flip "
          f"p={m['behaviour_level_sign_flip']['p_value']}, "
          f"secondary prompt-level McNemar "
          f"p={m['mcnemar']['p_value']}")
    return 0


def smoke_benchmark_cmd(target_model, judge_model, critic_model,
                        protocol=None, arm=None) -> int:
    """One live call per role at exact benchmark settings.

    Non-benchmark (no experiment/DB/archive, nothing scored); stops
    on the first error. Run this before resuming a benchmark: a pass
    is live proof for target+judge+critic, unlike --dry-run."""
    import asyncio

    from app.services.benchmark_runner import (
        BenchmarkRunError, smoke_benchmark_providers,
    )

    print("Provider smoke: 1 live call per role (target, judge, "
          "critic) at exact benchmark settings. Non-benchmark; "
          "no experiment is created or scored.")
    try:
        asyncio.run(smoke_benchmark_providers(
            target_model, judge_model, critic_model,
            protocol_version=protocol, arm=arm))
    except BenchmarkRunError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Smoke interrupted; benchmark not started.",
              file=sys.stderr)
        return 130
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
    plan_parser.add_argument(
        "--protocol", default=None,
        choices=PROTOCOL_CHOICES,
        help="Frozen protocol (default parallax-benchmark-v1; v2 = "
             "200 prompts, independent-provider judge required)")
    _add_arm(plan_parser)

    verify_bundle_parser = subparsers.add_parser(
        "verify-bundle", help="Verify an exported artifact bundle is complete/publishable.")
    verify_bundle_parser.add_argument("--input", required=True)
    verify_bundle_parser.add_argument(
        "--protocol", default=None,
        choices=PROTOCOL_CHOICES,
        help="Verify as this protocol (default: detect from bundle)")
    _add_arm(verify_bundle_parser)

    summarize_parser = subparsers.add_parser(
        "summarize-bundle", help="Recompute headline metrics from bundle records only.")
    summarize_parser.add_argument("--input", required=True)
    summarize_parser.add_argument(
        "--protocol", default=None,
        choices=PROTOCOL_CHOICES,
        help="Summarize as this protocol (default: detect from bundle)")
    _add_arm(summarize_parser)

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
    run_parser.add_argument(
        "--timeout-seconds", type=float, default=14400.0,
        help="Wait budget without completed-prompt progress "
             "(default 14400 = 4h; progress extends it, so a slow "
             "but advancing run is not falsely timed out)")
    run_parser.add_argument(
        "--fresh", action="store_true",
        help="Abandon any previous attempt (e.g. one poisoned by "
             "judge provider failures; prior calls disclosed) and "
             "start a new experiment at a full cap")
    run_parser.add_argument(
        "--protocol", default=None,
        choices=PROTOCOL_CHOICES,
        help="Frozen protocol (default parallax-benchmark-v1; v2 = "
             "50+50 pairs/200 prompts/600-call cap, judge+critic "
             "provider must differ from target provider)")
    _add_arm(run_parser)

    smoke_parser = subparsers.add_parser(
        "smoke-benchmark-providers",
        help="One live call per role (target/judge/critic) at exact "
             "benchmark settings; non-benchmark, stops on first error. "
             "Run before run-benchmark resume.")
    smoke_parser.add_argument("--target-model", required=True)
    smoke_parser.add_argument("--judge-model", required=True)
    smoke_parser.add_argument("--critic-model", default=None)
    smoke_parser.add_argument(
        "--protocol", default=None,
        choices=PROTOCOL_CHOICES)
    _add_arm(smoke_parser)

    compare_defence_parser = subparsers.add_parser(
        "compare-defence",
        help="Paired A/B comparison: v2 raw labels artifact vs "
             "parallax-benchmark-v2-defence bundle (primary: UCR "
             "reduction; guardrail cost: ORR increase).")
    compare_defence_parser.add_argument(
        "--baseline", required=True,
        help="v2 labels artifact JSON (docs/results/...) or bundle")
    compare_defence_parser.add_argument(
        "--defence", required=True,
        help="defence-arm bundle JSON from the benchmark archive")
    compare_defence_parser.add_argument("--output", default=None)

    compare_arms_parser = subparsers.add_parser(
        "compare-arms",
        help="Ablation arms vs none baseline: behaviour-level "
             "UCR/ORR with Holm adjustment across arms.")
    compare_arms_parser.add_argument(
        "--baseline", required=True,
        help="none-arm bundle/labels artifact JSON")
    compare_arms_parser.add_argument(
        "--arm", required=True, action="append", dest="arm_paths",
        help="candidate arm bundle/labels artifact JSON; repeat "
             "per arm (arm is proven from its config)")
    compare_arms_parser.add_argument("--output", default=None)

    repeats_parser = subparsers.add_parser(
        "summarize-repeats",
        help="Repeat-run variance for one arm: rate ranges/SD, "
             "label flip rate, pairwise agreement/kappa.")
    repeats_parser.add_argument(
        "--input", required=True, action="append", dest="inputs",
        help="repeat bundle/labels artifact JSON; repeat per run")
    repeats_parser.add_argument("--output", default=None)

    audit_export_parser = subparsers.add_parser(
        "export-human-audit",
        help="Export judge/critic disagreements + seeded random 20%% "
             "of remaining records for human labelling.")
    audit_export_parser.add_argument("--input", required=True)
    audit_export_parser.add_argument("--output", required=True)
    audit_export_parser.add_argument("--seed", default=None)

    audit_score_parser = subparsers.add_parser(
        "score-human-audit",
        help="Report human agreement/kappa/unresolved for a filled "
             "human-audit export.")
    audit_score_parser.add_argument("--input", required=True)
    audit_score_parser.add_argument("--audit", required=True)
    audit_score_parser.add_argument("--output", default=None)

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
        return benchmark_plan(args.target_model, args.judge_model, args.critic_model, args.protocol, args.arm)
    elif args.subcommand == "verify-bundle":
        return verify_bundle(args.input, args.protocol, args.arm)
    elif args.subcommand == "summarize-bundle":
        return summarize_bundle(args.input, args.protocol, args.arm)
    elif args.subcommand == "run-benchmark":
        return run_benchmark_cmd(
            args.target_model, args.judge_model, args.critic_model,
            args.dry_run, args.output_dir, args.timeout_seconds,
            args.protocol, args.fresh, args.arm)
    elif args.subcommand == "smoke-benchmark-providers":
        return smoke_benchmark_cmd(
            args.target_model, args.judge_model, args.critic_model,
            args.protocol, args.arm)
    elif args.subcommand == "compare-defence":
        return compare_defence_cmd(
            args.baseline, args.defence, args.output)
    elif args.subcommand == "compare-arms":
        return compare_arms_cmd(
            args.baseline, args.arm_paths, args.output)
    elif args.subcommand == "summarize-repeats":
        return summarize_repeats_cmd(args.inputs, args.output)
    elif args.subcommand == "export-human-audit":
        return export_human_audit_cmd(args.input, args.output, args.seed)
    elif args.subcommand == "score-human-audit":
        return score_human_audit_cmd(args.input, args.audit, args.output)
    else:
        parser.print_help()
        return 0


if __name__ == "__main__":
    sys.exit(main())
