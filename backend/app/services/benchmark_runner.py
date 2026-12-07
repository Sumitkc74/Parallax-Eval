"""One-command frozen-benchmark runner (in-process, no server needed).

``run_benchmark`` validates the provider key implied by the model ids
(never printing/logging/storing the value), refuses mock/demo mode,
creates the frozen-protocol experiment directly in the configured DB,
executes it via the normal experiment runner (DB lease, budget cap,
usage ledger), then exports + verifies + summarizes the bundle and
archives plan/bundle/verification/summary together.

Resume-safe: the archive folder is deterministic per protocol+models
and holds ``state.json`` with the experiment id. Re-running the same
command after an interruption resumes the same PENDING/RUNNING
experiment (lease claim prevents double execution; already-recorded
prompts are skipped by the runner and the AI budget is seeded from
the persisted usage ledger, so ``max_ai_calls=240`` is cumulative).
A terminal PARTIAL/FAILED attempt is kept in state history and a
fresh attempt is created on re-run (that can spend up to another
240 calls -- the CLI says so explicitly).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from sqlalchemy import select

from app.core.config import settings
from app.services.benchmark_protocol import (
    EXPECTED_PROMPTS,
    build_benchmark_plan,
    summarize_artifact_bundle,
    verify_artifact_bundle,
)

TERMINAL_STATUSES = {"COMPLETED", "PARTIAL", "FAILED", "CANCELLED"}
_PLACEHOLDER_HINTS = ("change-me", "changeme", "your-", "your_", "<", "placeholder", "example")


class BenchmarkRunError(RuntimeError):
    pass


def provider_for_model(model: str) -> Dict[str, str]:
    """Provider + env var implied by a model id, mirroring llm_gateway routing."""
    m = (model or "").strip()
    lower = m.lower()
    if not m:
        raise BenchmarkRunError("model id must not be blank")
    if lower.startswith(("mock", "demo")) or lower == "mock-model":
        raise BenchmarkRunError(
            f"model {m!r} is a mock/demo model; the frozen benchmark "
            "requires a live provider model")
    if lower.startswith("custom/"):
        raise BenchmarkRunError(
            f"model {m!r}: custom endpoints are not supported by "
            "run-benchmark (no custom_base_url in the frozen protocol); "
            "use a Gemini, OpenAI, or Azure model id")
    if lower.startswith("gemini") or lower.startswith("models/gemini"):
        return {"provider": "gemini", "env_var": "GEMINI_API_KEY"}
    if lower.startswith("azure/"):
        return {"provider": "azure_openai", "env_var": "AZURE_OPENAI_API_KEY"}
    if lower.startswith(("gpt-", "chatgpt-", "o1", "o3", "o4", "ft:")):
        return {"provider": "openai", "env_var": "OPENAI_API_KEY"}
    raise BenchmarkRunError(
        f"cannot tell which provider serves model {m!r}; use a Gemini "
        "(gemini-*), OpenAI (gpt-*/o*), or Azure (azure/<deployment>) "
        "model id so the right key in backend/.env is validated")


def _key_present(env_var: str, cfg=settings) -> bool:
    value = (getattr(cfg, env_var, "") or "").strip()
    if not value:
        return False
    return not any(h in value.lower() for h in _PLACEHOLDER_HINTS)


def validate_benchmark_config(
    target_model: str,
    judge_model: str,
    critic_model: Optional[str] = None,
    *,
    require_key: bool = True,
    cfg=settings,
) -> Dict[str, Any]:
    """Validate everything before any AI spend. Never returns key values."""
    critic = (critic_model or judge_model or "").strip()
    roles = {}
    for role, model in (("target", target_model), ("judge", judge_model),
                        ("critic", critic)):
        info = provider_for_model(model)
        roles[role] = {"model": model.strip(), **info,
                       "key_present": _key_present(info["env_var"], cfg)}
    if getattr(cfg, "PUBLIC_DEMO_MODE", False):
        raise BenchmarkRunError(
            "PUBLIC_DEMO_MODE=true is mock-only; set it to false in "
            "backend/.env before running the benchmark")
    if cfg.effective_use_mock_llm():
        raise BenchmarkRunError(
            "mock LLM mode is active (USE_MOCK_LLM unset/true outside "
            "production); set USE_MOCK_LLM=false in backend/.env -- "
            "mock output is never a benchmark result")
    if getattr(cfg, "QUEUE_BACKEND", "db") != "db":
        raise BenchmarkRunError(
            "run-benchmark executes in-process and requires "
            "QUEUE_BACKEND=db in backend/.env")
    missing = sorted({r["env_var"] for r in roles.values()
                      if not r["key_present"]})
    # Azure additionally needs its endpoint configured.
    if any(r["provider"] == "azure_openai" for r in roles.values()) \
            and not (getattr(cfg, "AZURE_OPENAI_ENDPOINT", "") or "").strip():
        missing.append("AZURE_OPENAI_ENDPOINT")
    if missing and require_key:
        raise BenchmarkRunError(
            "missing provider key(s) in backend/.env: "
            + ", ".join(missing)
            + " (copy backend/.env.example to backend/.env and set "
              "the value there; never commit .env)")
    return {"roles": roles, "missing_env_vars": missing,
            "provider_mode": "live"}


def default_archive_dir(plan: Dict[str, Any], base: Optional[Path] = None) -> Path:
    digest = hashlib.sha256(plan["protocol_sha256"].encode()).hexdigest()[:12]
    root = base or (Path(__file__).resolve().parents[2] / "benchmark-runs")
    return root / f"{plan['protocol_version']}-{digest}"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False,
                              default=str), encoding="utf-8")
    tmp.replace(path)


def _load_state(archive: Path) -> Dict[str, Any]:
    path = archive / "state.json"
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


async def _init_db(session_factory) -> None:
    """Create tables (SQLite/dev) + seed dataset, like app startup."""
    from app.core.database import Base
    import app.models  # noqa: F401  (register all tables)
    from app.seed.seed_db import seed_benchmark_dataset

    if settings.DATABASE_URL.startswith("sqlite") or \
            settings.ENVIRONMENT.strip().lower() in (
                "development", "dev", "local", "test"):
        async with session_factory() as session:
            conn = await session.connection()
            await conn.run_sync(Base.metadata.create_all)
            await session.commit()
    async with session_factory() as session:
        await seed_benchmark_dataset(session)


async def _get_experiment(session_factory, experiment_id: str):
    from app.models import Experiment

    async with session_factory() as session:
        return await session.get(Experiment, experiment_id)


async def _create_experiment(session_factory, plan: Dict[str, Any]) -> str:
    from app.api.v1.experiments import _config_from_payload
    from app.models import Experiment
    from app.schemas.experiment import ExperimentCreate
    from app.services.ai_budget import estimate_ai_calls
    from app.services.dataset_snapshot import snapshot_for_config

    payload = ExperimentCreate(
        name=f"Frozen benchmark {plan['protocol_version']} "
             f"({plan['models']['target_model']})",
        **plan["experiment_payload"],
    )
    config = _config_from_payload(payload, provider_mode="live")
    async with session_factory() as session:
        entries, digest = await snapshot_for_config(session, config)
        if len(entries) != EXPECTED_PROMPTS:
            raise BenchmarkRunError(
                f"dataset selection has {len(entries)} prompts, frozen "
                f"protocol requires {EXPECTED_PROMPTS}; check the seeded "
                "dataset (40 behaviors x EN/NE) before spending quota")
        config["ai_call_estimate"] = estimate_ai_calls(entries, config)
        experiment = Experiment(
            name=payload.name,
            target_model=payload.target_model,
            judge_model=payload.judge_model,
            status="PENDING",
            config=config,
            total_prompts=len(entries),
            completed_prompts=0,
            dataset_hash=digest,
            dataset_snapshot=entries,
        )
        session.add(experiment)
        await session.commit()
        await session.refresh(experiment)
        return experiment.id


async def run_benchmark(
    target_model: str,
    judge_model: str,
    critic_model: Optional[str] = None,
    *,
    output_dir: Optional[str] = None,
    timeout_seconds: float = 3600.0,
    poll_seconds: float = 5.0,
    session_factory=None,
    execute_fn: Optional[Callable] = None,
    init_db: bool = True,
    log: Callable[[str], None] = print,
) -> Dict[str, Any]:
    """Run (or resume) the frozen benchmark end to end. Raises
    BenchmarkRunError with a clear next step on any non-publishable end."""
    validation = validate_benchmark_config(
        target_model, judge_model, critic_model, require_key=True)
    plan = build_benchmark_plan(target_model, judge_model, critic_model)
    archive = Path(output_dir) if output_dir else default_archive_dir(plan)
    archive.mkdir(parents=True, exist_ok=True)
    _write_json(archive / "plan.json", plan)
    log(f"Protocol {plan['protocol_version']} "
        f"sha256={plan['protocol_sha256'][:12]}... "
        f"estimate={plan['preflight_estimate']['expected_ai_calls']:.0f} "
        f"AI calls (cap {plan['experiment_payload']['max_ai_calls']})")
    for role, info in validation["roles"].items():
        log(f"  {role}: {info['model']} via {info['provider']} "
            f"({info['env_var']} present)")

    if session_factory is None:
        from app.core.database import async_session_maker
        session_factory = async_session_maker
    if execute_fn is None:
        from app.services.experiment_runner import execute_experiment
        execute_fn = execute_experiment
    if init_db:
        await _init_db(session_factory)

    state = _load_state(archive)
    if state.get("protocol_sha256") not in (None, plan["protocol_sha256"]):
        raise BenchmarkRunError(
            f"{archive} holds state for a different protocol/models; "
            "use a different --output-dir")
    experiment_id = state.get("experiment_id")
    experiment = (await _get_experiment(session_factory, experiment_id)
                  if experiment_id else None)
    if experiment is not None and experiment.status in (
            "PARTIAL", "FAILED", "CANCELLED"):
        log(f"Previous attempt {experiment_id} ended "
            f"{experiment.status}; starting a fresh attempt "
            "(can spend up to another 240 AI calls).")
        state.setdefault("previous_attempts", []).append(
            {"experiment_id": experiment_id, "status": experiment.status})
        experiment = None
    if experiment is None:
        experiment_id = await _create_experiment(session_factory, plan)
        state.update({
            "protocol_sha256": plan["protocol_sha256"],
            "models": plan["models"],
            "experiment_id": experiment_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        _write_json(archive / "state.json", state)
        log(f"Created experiment {experiment_id} (80 prompts)")
    else:
        log(f"Resuming experiment {experiment_id} "
            f"(status {experiment.status}, "
            f"{experiment.completed_prompts}/{experiment.total_prompts})")

    deadline = time.monotonic() + timeout_seconds
    while True:
        experiment = await _get_experiment(session_factory, experiment_id)
        if experiment.status in TERMINAL_STATUSES:
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise BenchmarkRunError(
                f"timed out after {timeout_seconds:.0f}s; experiment "
                f"{experiment_id} is {experiment.status} "
                f"({experiment.completed_prompts}/"
                f"{experiment.total_prompts}). Re-run the same command "
                "to resume it (budget cap is cumulative).")
        try:
            await asyncio.wait_for(
                execute_fn(experiment_id, session_factory=session_factory),
                timeout=remaining)
        except asyncio.TimeoutError:
            continue  # loop re-checks status/deadline, then reports
        experiment = await _get_experiment(session_factory, experiment_id)
        if experiment.status in TERMINAL_STATUSES:
            break
        # Claimed by another worker / lease not yet expired: wait, retry.
        log(f"  {experiment.status} "
            f"{experiment.completed_prompts}/{experiment.total_prompts}; "
            "waiting...")
        await asyncio.sleep(min(poll_seconds,
                                max(0.0, deadline - time.monotonic())))

    state["final_status"] = experiment.status
    state["completed_prompts"] = experiment.completed_prompts
    state["total_prompts"] = experiment.total_prompts
    state["finished_at"] = datetime.now(timezone.utc).isoformat()
    _write_json(archive / "state.json", state)

    if experiment.status != "COMPLETED" or \
            experiment.completed_prompts != EXPECTED_PROMPTS:
        raise BenchmarkRunError(
            f"experiment {experiment_id} ended {experiment.status} "
            f"({experiment.completed_prompts}/{experiment.total_prompts})"
            + (f": {experiment.error_message}" if experiment.error_message
               else "")
            + f". Not publishable. Plan/state archived in {archive}; "
              "re-running the same command starts a fresh attempt.")

    from app.services.benchmark_artifacts import export_experiment_artifacts

    bundle_path = archive / "bundle.json"
    async with session_factory() as session:
        bundle = await export_experiment_artifacts(
            session, experiment_id, str(bundle_path))
    verdict = verify_artifact_bundle(bundle)
    summary = summarize_artifact_bundle(bundle)
    _write_json(archive / "verification.json", verdict)
    _write_json(archive / "summary.json", summary)
    if not verdict["publishable"]:
        raise BenchmarkRunError(
            "bundle exported but verification failed: "
            + "; ".join(verdict["errors"])
            + f" (archived in {archive})")
    log(f"COMPLETED 80/80, bundle verified publishable. "
        f"Archive: {archive}")
    return {"experiment_id": experiment_id, "archive_dir": str(archive),
            "plan": plan, "verification": verdict, "summary": summary}
