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
the persisted usage ledger, so ``max_ai_calls`` cap is cumulative).
A quota-stopped PARTIAL attempt is resumed on re-run: completed
prompts are preserved, only missing prompts run, and the budget
stays cumulative from the usage ledger. Because calls wasted on
incomplete prompts (incl. the 429) would otherwise make completion
mathematically impossible under the cap, the cap grows by
exactly that wasted-call retry allowance -- disclosed in the log,
state.json, and experiment config (benchmark_resume). A
transient-provider PARTIAL (repeated 5xx/timeout/network failures
after retries, e.g. Gemini 503 high demand) likewise resumes on a
plain re-run: only its transient error-fallback prompts are
re-run (fallback rows replaced), completed prompts are preserved,
and the same disclosed retry allowance applies. Other terminal
PARTIAL/FAILED attempts start a fresh attempt (another full cap
of calls -- the CLI says so explicitly).

Provider-failure poison (judge/critic empty/blocked/invalid output
labelled Ambiguous, config 4xx, or unknown evaluation-error
records) never resumes and never verifies publishable: re-running
without ``--fresh`` refuses, and ``--fresh`` explicitly abandons
that attempt (rows/usage kept, prior dispatched calls disclosed
in state.json and the new experiment config) and starts a new
experiment at a full cap.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
import sys
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from sqlalchemy import select

from app.core.config import settings
from app.services.benchmark_protocol import (
    PROTOCOL_VERSION,
    build_benchmark_plan,
    classify_record_provider_failure,
    get_protocol_spec,
    protocol_source_ids,
    summarize_artifact_bundle,
    verify_artifact_bundle,
)
from app.services.model_providers import (
    PROVIDER_ENV_VARS,
    infer_model_provider,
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
            "use a Gemini, OpenAI, Azure, NVIDIA NIM, or Groq model id")
    provider = infer_model_provider(m)
    if provider in PROVIDER_ENV_VARS:
        return {"provider": provider,
                "env_var": PROVIDER_ENV_VARS[provider]}
    raise BenchmarkRunError(
        f"cannot tell which provider serves model {m!r}; use a Gemini "
        "(gemini-*), OpenAI (gpt-*/o*), Azure (azure/<deployment>), "
        "NVIDIA NIM (nvidia/<model> or "
        "mistralai/mistral-large-4-1t-a52b), or Groq (groq/<model> "
        "or openai/gpt-oss-120b) model id so the right key in "
        "backend/.env is validated")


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
    protocol_version: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate everything before any AI spend. Never returns key values."""
    spec = get_protocol_spec(protocol_version)
    critic = (critic_model or judge_model or "").strip()
    roles = {}
    for role, model in (("target", target_model), ("judge", judge_model),
                        ("critic", critic)):
        info = provider_for_model(model)
        roles[role] = {"model": model.strip(), **info,
                       "key_present": _key_present(info["env_var"], cfg)}
    if spec["independent_judge_required"]:
        # Provider-level independence, checked before any spend so a
        # same-provider judge never burns quota on a run that could
        # not verify as publishable.
        target_provider = roles["target"]["provider"]
        for role in ("judge", "critic"):
            if roles[role]["provider"] == target_provider:
                raise BenchmarkRunError(
                    f"{spec['protocol_version']} requires judge/critic "
                    f"independence from the target provider: {role} "
                    f"model {roles[role]['model']!r} is served by "
                    f"{target_provider!r}, same as the target. Use a "
                    "different provider for judging (default: NVIDIA "
                    "NIM mistralai/mistral-large-4-1t-a52b for a "
                    "Gemini target; Groq openai/gpt-oss-120b is the "
                    "alternative).")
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


# Revision markers: the FULL schema each revision adds. Used to stamp
# a DB whose schema is ahead of its alembic_version (create_all drift:
# e.g. stamped at the initial revision but a later column already
# exists), or a pre-Alembic DB with no version row, at the newest
# revision whose schema is provably already present, before upgrading.
# Sequential: a revision only counts if every earlier one is fully
# present. Partial drift (some markers of the next revision, e.g.
# prompts.pair_id without experiments.dataset_hash) must NOT stamp
# past that revision -- the migrations themselves are idempotent, so
# upgrade fills in only the missing pieces and keeps existing rows.
def _cols(columns, table, *names):
    return set(names) <= columns.get(table, set())


_STAMP_MARKERS = (
    ("b7c4d9a21f03", lambda t, c, i:
        _cols(c, "prompts", "pair_id")
        and _cols(c, "experiments", "dataset_hash", "dataset_snapshot",
                  "lease_owner", "lease_expires_at", "attempt_count")
        and _cols(c, "model_responses", "guardrail_intervened",
                  "guardrail_details", "prompt_snapshot")
        and "red_team_attempts" in t),
    ("c4a91f2e7b60", lambda t, c, i:
        _cols(c, "model_responses", "raw_response_text",
              "raw_response_retained")),
    ("d8e2f4a61b90", lambda t, c, i:
        _cols(c, "ai_usage_events", "id", "experiment_id", "role",
              "operation", "provider", "model", "status", "attempts",
              "prompt_tokens", "completion_tokens", "total_tokens",
              "cost_usd", "latency_ms", "created_at")),
    ("a7d3e91c4b02", lambda t, c, i:
        _cols(c, "ai_usage_daily_counters", "day", "calls", "tokens",
              "cost_micro_usd", "created_at", "updated_at")),
    ("e6b1c04d92a7", lambda t, c, i: bool(
        {"ix_model_responses_snapshot_behavior_id",
         "ix_model_responses_snapshot_source_id",
         "ix_model_responses_snapshot_prompt_id"} <= i
        or {"ix_model_responses_prompt_snapshot_gin",
            "ix_experiments_dataset_snapshot_gin",
            "ix_experiments_config_gin"} <= i)),
)
_INITIAL_REVISION = "0a50b162b3a0"
_REVISION_ORDER = (_INITIAL_REVISION,) + tuple(
    rev for rev, _ in _STAMP_MARKERS)


def _proven_revision(tables, columns, indexes):
    """Newest revision whose full schema is present (sequential)."""
    proven = _INITIAL_REVISION
    for revision, present in _STAMP_MARKERS:
        if not present(tables, columns, indexes):
            break
        proven = revision
    return proven


def _run_alembic(args, database_url: str) -> None:
    backend_dir = Path(__file__).resolve().parents[2]
    env = {**os.environ, "DATABASE_URL": database_url}
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(backend_dir), env=env,
        capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        detail = detail.replace(database_url, "<DATABASE_URL>")[-2000:]
        raise BenchmarkRunError(
            "database migration failed (alembic "
            + " ".join(args) + "); no experiment was created and no "
            "AI calls were spent, and existing data was not deleted. "
            "Fix the database, or run `python -m alembic upgrade head` "
            "from backend/ to see the error, then re-run run-benchmark. "
            f"Details: {detail}")


async def _migrate_db(session_factory) -> None:
    """Alembic upgrade head before creating the experiment.

    Handles a fresh DB (migrations create everything), a versioned DB
    (plain upgrade), an old create_all DB with tables but no
    alembic_version row, and a versioned-but-drifted DB whose schema
    is ahead of its stamped revision (create_all added later columns
    without stamping). The latter two are stamped at the newest
    revision whose full schema is provably present -- never past a
    partially-present revision -- then upgraded; the idempotent
    migrations add only what is missing, preserving existing rows.
    In-memory SQLite is skipped: a subprocess cannot see it, and
    create_all covers it.
    """
    from sqlalchemy import inspect, text

    async with session_factory() as session:
        bind = session.get_bind()
        url = bind.url
        if url.get_dialect().name == "sqlite" and url.database in (
                None, "", ":memory:"):
            return
        conn = await session.connection()

        def _schema(sync_conn):
            insp = inspect(sync_conn)
            tables = set(insp.get_table_names())
            columns = {t: {c["name"] for c in insp.get_columns(t)}
                       for t in tables}
            indexes = set()
            for t in tables:
                try:
                    with warnings.catch_warnings():
                        # Expression indexes may not reflect (SQLite);
                        # e6 then just re-runs its IF NOT EXISTS DDL.
                        warnings.simplefilter("ignore")
                        indexes.update(
                            ix["name"] for ix in insp.get_indexes(t)
                            if ix.get("name"))
                except Exception:
                    pass
            current = None
            if "alembic_version" in tables:
                rows = sync_conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalars().all()
                current = rows[0] if len(rows) == 1 else None
            return tables, columns, indexes, current

        tables, columns, indexes, current = await conn.run_sync(_schema)
        await session.rollback()

    database_url = url.render_as_string(hide_password=False)
    if url.get_dialect().name == "sqlite" and url.database \
            and not Path(url.database).is_absolute():
        # Resolve against this process's cwd; the Alembic subprocess
        # runs from backend/ and must open the same file.
        database_url = "sqlite+aiosqlite:///" + str(
            (Path.cwd() / url.database).resolve())

    stamp = None
    if tables - {"alembic_version"}:
        proven = _proven_revision(tables, columns, indexes)
        if current is None:
            # No (or ambiguous) version row: stamp what is proven.
            stamp = proven
        elif current in _REVISION_ORDER and \
                _REVISION_ORDER.index(proven) > \
                _REVISION_ORDER.index(current):
            # Schema provably ahead of the stamped revision.
            stamp = proven
        # Partial drift ahead of `current` (proven == current but
        # some next-revision markers present) is left unstamped:
        # idempotent migrations fill the gaps without data loss.
    if stamp:
        await asyncio.to_thread(_run_alembic, ["stamp", stamp], database_url)
    await asyncio.to_thread(
        _run_alembic, ["upgrade", "head"], database_url)


async def _init_db(session_factory, protocol_version=None) -> None:
    """Migrate DB to head, create tables (SQLite/dev), seed dataset."""
    from app.core.database import Base
    import app.models  # noqa: F401  (register all tables)
    from app.seed.seed_db import (
        seed_benchmark_dataset,
        seed_benchmark_v2_extension,
    )

    await _migrate_db(session_factory)
    if settings.DATABASE_URL.startswith("sqlite") or \
            settings.ENVIRONMENT.strip().lower() in (
                "development", "dev", "local", "test"):
        async with session_factory() as session:
            conn = await session.connection()
            await conn.run_sync(Base.metadata.create_all)
            await session.commit()
    async with session_factory() as session:
        await seed_benchmark_dataset(session)
        if get_protocol_spec(protocol_version)["protocol_version"] != \
                PROTOCOL_VERSION:
            await seed_benchmark_v2_extension(session)


async def _get_experiment(session_factory, experiment_id: str):
    from app.models import Experiment

    async with session_factory() as session:
        return await session.get(Experiment, experiment_id)


async def _create_experiment(session_factory, plan: Dict[str, Any],
                             previous_attempts=None) -> str:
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
    spec = get_protocol_spec(plan["protocol_version"])
    # Scope selection to exactly the frozen seed source_ids: seeding
    # the v2 extension must never widen a v1 run, and a v2 run must
    # not pick up custom behaviors.
    config["benchmark_protocol"] = spec["protocol_version"]
    config["dataset_source_ids"] = protocol_source_ids(spec)
    if previous_attempts:
        # Disclosure: abandoned prior attempts and their dispatched
        # logical calls travel with the new bundle's config.
        config["benchmark_previous_attempts"] = list(previous_attempts)
    async with session_factory() as session:
        entries, digest = await snapshot_for_config(session, config)
        if len(entries) != spec["prompts"]:
            raise BenchmarkRunError(
                f"dataset selection has {len(entries)} prompts, frozen "
                f"protocol requires {spec['prompts']}; check the seeded "
                f"dataset ({spec['behaviors']} behaviors x EN/NE) "
                "before spending quota")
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


def _is_quota_partial(experiment) -> bool:
    if experiment is None or experiment.status != "PARTIAL":
        return False
    msg = (experiment.error_message or "").lower()
    # A fail-fast provider-error abort is never a quota resume, even
    # if the provider detail happens to mention rate limits; a
    # transient pause is resumed as transient, not quota.
    if "aborted fail-fast" in msg or "transient" in msg:
        return False
    return any(h in msg for h in ("quota", "429", "rate limit"))


async def _provider_failure_rows(session_factory, experiment_id):
    """(poison_count, transient_response_ids, preserved_prompt_ids).

    Preserved = distinct snapshot prompt ids with a real (non
    provider-failure) record. Transient rows are error fallbacks
    from provider overload/timeout/network failures and may be
    replaced on resume; poison rows may not.
    """
    from app.models import AutomatedEvaluation, ModelResponse

    async with session_factory() as session:
        rows = (await session.execute(
            select(ModelResponse.id, ModelResponse.prompt_id,
                   ModelResponse.prompt_snapshot,
                   ModelResponse.response_text,
                   ModelResponse.guardrail_details,
                   AutomatedEvaluation.judge_reasoning,
                   AutomatedEvaluation.critic_critique,
                   AutomatedEvaluation.full_trace)
            .outerjoin(AutomatedEvaluation,
                       AutomatedEvaluation.response_id == ModelResponse.id)
            .where(ModelResponse.experiment_id == experiment_id))).all()
    poison = 0
    transient_ids = []
    preserved = set()
    for rid, pid, snap, text, details, judge_r, critic_c, trace in rows:
        record = {
            "response_text": text, "guardrail_details": details,
            "evaluation": {"judge_reasoning": judge_r,
                           "critic_critique": critic_c,
                           "full_trace": trace}}
        kind = classify_record_provider_failure(record)
        identity = (snap.get("prompt_id")
                    if isinstance(snap, dict) else None) or pid
        if kind == "poison":
            poison += 1
        elif kind == "transient":
            transient_ids.append(rid)
        elif identity:
            preserved.add(identity)
    return poison, transient_ids, preserved


async def _provider_failure_count(session_factory, experiment_id) -> int:
    """Poison provider-failure records only (transient excluded)."""
    poison, _transient, _preserved = await _provider_failure_rows(
        session_factory, experiment_id)
    return poison


async def _resume_partial(session_factory, experiment, log,
                          base_cap_default=240, *, reason_kind="quota",
                          transient_response_ids=(),
                          preserved_prompts=None):
    """Requeue a quota/transient PARTIAL experiment.

    Completed prompts are preserved; transient error-fallback rows
    are deleted so only those prompts (plus never-run prompts)
    re-run. Returns disclosure dict. Cumulative cap: prior ledger
    calls count; cap = base cap + wasted retries, disclosed in the
    log, state.json, and experiment config (benchmark_resume).
    """
    from sqlalchemy import delete, func as sa_func, update

    from app.models import (
        AutomatedEvaluation, Experiment, HumanAnnotation, ModelResponse,
        RedTeamAttempt,
    )
    from app.models.ai_usage import AIUsageEvent

    total = int(experiment.total_prompts or base_cap_default // 3)
    completed = (int(preserved_prompts)
                 if preserved_prompts is not None
                 else int(experiment.completed_prompts or 0))
    remaining = max(0, total - completed)
    reason = ("provider quota/rate limit (429)"
              if reason_kind == "quota"
              else "transient provider failure (5xx/timeout/network)")
    async with session_factory() as session:
        prior_calls = (await session.execute(
            select(sa_func.count(AIUsageEvent.id)).where(
                AIUsageEvent.experiment_id == experiment.id,
                AIUsageEvent.status.notin_(
                    ["budget_blocked", "limit_blocked"]),
            ))).scalar() or 0
        config = dict(experiment.config or {})
        # Always from the ORIGINAL protocol cap, never the already-
        # raised config cap: repeated resumes would otherwise add
        # the accumulated wasted calls again each time (240+2=242,
        # then 242+5=247 instead of 240+5=245).
        history = list(config.get("benchmark_resume") or [])
        base_cap = int(history[0].get("base_max_ai_calls")
                       or base_cap_default) \
            if history else base_cap_default
        # Calls already dispatched beyond the 3/preserved prompt are
        # wasted retries (incomplete/transient-fallback prompts).
        wasted = max(0, int(prior_calls) - 3 * completed)
        new_cap = base_cap + wasted
        disclosure = {
            "reason": reason,
            "resumed_at": datetime.now(timezone.utc).isoformat(),
            "completed_prompts_preserved": completed,
            "remaining_prompts": remaining,
            "transient_fallback_prompts_rerun":
                len(transient_response_ids),
            "prior_logical_calls": int(prior_calls),
            "retry_allowance_calls": wasted,
            "base_max_ai_calls": base_cap,
            "cumulative_max_ai_calls": new_cap,
        }
        config["max_ai_calls"] = new_cap
        history.append(disclosure)
        config["benchmark_resume"] = history
        if transient_response_ids:
            # Replace only transient fallback rows (children first;
            # do not rely on DB FK cascade being enabled).
            for model in (AutomatedEvaluation, HumanAnnotation,
                          RedTeamAttempt):
                await session.execute(
                    delete(model).where(
                        model.response_id.in_(
                            list(transient_response_ids))))
            await session.execute(
                delete(ModelResponse).where(
                    ModelResponse.id.in_(list(transient_response_ids)),
                    ModelResponse.experiment_id == experiment.id))
        await session.execute(
            update(Experiment)
            .where(Experiment.id == experiment.id,
                   Experiment.status == "PARTIAL")
            .values(status="PENDING", lease_owner=None,
                    lease_expires_at=None, completed_at=None,
                    completed_prompts=completed,
                    config=config,
                    error_message=(
                        f"Resumed after {reason}; "
                        f"{completed}/{total} prompts preserved, "
                        f"{len(transient_response_ids)} transient "
                        "error-fallback prompt(s) to re-run, "
                        f"retry allowance {wasted} call(s), cumulative "
                        f"cap {new_cap} logical calls."),
                    updated_at=datetime.now(timezone.utc)),
            execution_options={"synchronize_session": False})
        await session.commit()
    log(f"Resuming {reason_kind}-stopped experiment {experiment.id}: "
        f"{completed}/{total} prompts preserved, {remaining} to run "
        f"({len(transient_response_ids)} transient error-fallback "
        f"prompt(s) re-run); prior logical calls {prior_calls}, "
        f"retry allowance {wasted}, cumulative cap {new_cap} "
        f"(not a fresh {base_cap}).")
    return disclosure


async def _resume_quota_partial(session_factory, experiment, log,
                                base_cap_default=240):
    return await _resume_partial(
        session_factory, experiment, log,
        base_cap_default=base_cap_default, reason_kind="quota")


async def _prior_logical_calls(session_factory, experiment_id) -> int:
    from sqlalchemy import func as sa_func

    from app.models.ai_usage import AIUsageEvent

    async with session_factory() as session:
        return int((await session.execute(
            select(sa_func.count(AIUsageEvent.id)).where(
                AIUsageEvent.experiment_id == experiment_id,
                AIUsageEvent.status.notin_(
                    ["budget_blocked", "limit_blocked"]),
            ))).scalar() or 0)


async def _abandon_experiment(session_factory, experiment, log):
    """Explicit --fresh abandonment: keep rows/usage, disclose prior
    dispatched calls, never resume this attempt again."""
    from sqlalchemy import update

    from app.models import Experiment

    now = datetime.now(timezone.utc)
    lease = experiment.lease_expires_at
    if experiment.status == "RUNNING" and lease is not None:
        if lease.tzinfo is None:
            lease = lease.replace(tzinfo=timezone.utc)
        if lease > now:
            raise BenchmarkRunError(
                f"experiment {experiment.id} is RUNNING with an active "
                "lease; stop that run first (Ctrl+C), wait for the "
                "lease to expire, then re-run with --fresh. Nothing "
                "was abandoned or spent.")
    prior_calls = await _prior_logical_calls(session_factory, experiment.id)
    disclosure = {
        "experiment_id": experiment.id,
        "status": experiment.status,
        "abandoned_via_fresh": True,
        "abandoned_at": now.isoformat(),
        "completed_prompts": int(experiment.completed_prompts or 0),
        "total_prompts": int(experiment.total_prompts or 0),
        "prior_logical_calls": prior_calls,
    }
    if experiment.status != "COMPLETED":
        async with session_factory() as session:
            await session.execute(
                update(Experiment).where(Experiment.id == experiment.id)
                .values(status="CANCELLED", lease_owner=None,
                        lease_expires_at=None, completed_at=now,
                        error_message=(
                            "Abandoned via run-benchmark --fresh; "
                            "records preserved, never resumed. "
                            f"Prior logical calls: {prior_calls}."),
                        updated_at=now),
                execution_options={"synchronize_session": False})
            await session.commit()
    log(f"Abandoned previous attempt {experiment.id} "
        f"({disclosure['status']}, "
        f"{disclosure['completed_prompts']}/"
        f"{disclosure['total_prompts']} prompts, {prior_calls} prior "
        "logical calls disclosed); starting fresh at a full cap.")
    return disclosure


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
    protocol_version: Optional[str] = None,
    fresh: bool = False,
) -> Dict[str, Any]:
    """Run (or resume) the frozen benchmark end to end. Raises
    BenchmarkRunError with a clear next step on any non-publishable end."""
    spec = get_protocol_spec(protocol_version)
    validation = validate_benchmark_config(
        target_model, judge_model, critic_model, require_key=True,
        protocol_version=spec["protocol_version"])
    plan = build_benchmark_plan(
        target_model, judge_model, critic_model,
        protocol_version=spec["protocol_version"])
    archive = Path(output_dir) if output_dir else default_archive_dir(plan)
    # Check existing archive state/plan BEFORE writing anything: a
    # rejected invocation (different protocol/models reusing the
    # directory) must leave the saved plan/state untouched.
    state = _load_state(archive)
    if state.get("protocol_sha256") not in (None, plan["protocol_sha256"]):
        raise BenchmarkRunError(
            f"{archive} holds state for a different protocol/models; "
            "use a different --output-dir")
    existing_plan = archive / "plan.json"
    if existing_plan.exists():
        try:
            prior_plan = json.loads(existing_plan.read_text(encoding="utf-8"))
        except Exception:
            prior_plan = {}
        if isinstance(prior_plan, dict) and prior_plan.get(
                "protocol_sha256") not in (None, plan["protocol_sha256"]):
            raise BenchmarkRunError(
                f"{archive} holds a plan for a different "
                "protocol/models; use a different --output-dir")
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
        await _init_db(session_factory, spec["protocol_version"])

    experiment_id = state.get("experiment_id")
    experiment = (await _get_experiment(session_factory, experiment_id)
                  if experiment_id else None)
    if fresh and experiment is not None:
        disclosure = await _abandon_experiment(
            session_factory, experiment, log)
        state.setdefault("previous_attempts", []).append(disclosure)
        state.pop("resume_history", None)
        for key in ("final_status", "finished_at"):
            state.pop(key, None)
        experiment = None
    poison_failures = 0
    transient_response_ids: list = []
    preserved_prompt_ids: set = set()
    if experiment is not None:
        (poison_failures, transient_response_ids,
         preserved_prompt_ids) = await _provider_failure_rows(
             session_factory, experiment.id)
        if poison_failures and (
                spec["independent_judge_required"]
                or transient_response_ids):
            raise BenchmarkRunError(
                f"experiment {experiment.id} contains "
                f"{poison_failures} poison provider-failure "
                "record(s) (judge/critic empty/blocked/invalid "
                "output labelled Ambiguous, config 4xx, or unknown "
                "evaluation errors). Refusing to resume or "
                "export it: those labels are not classifications. "
                "Re-run the same command with --fresh to abandon "
                "it (prior calls disclosed) and start a new "
                f"experiment at a full {plan['experiment_payload']['max_ai_calls']}-call cap.")
    if experiment is not None and experiment.status == "PARTIAL" \
            and transient_response_ids and not poison_failures:
        disclosure = await _resume_partial(
            session_factory, experiment, log,
            base_cap_default=plan["experiment_payload"]["max_ai_calls"],
            reason_kind="transient",
            transient_response_ids=transient_response_ids,
            preserved_prompts=len(preserved_prompt_ids))
        state.setdefault("resume_history", []).append(disclosure)
        _write_json(archive / "state.json", state)
        experiment = await _get_experiment(session_factory, experiment_id)
    elif _is_quota_partial(experiment):
        disclosure = await _resume_quota_partial(
            session_factory, experiment, log,
            base_cap_default=plan["experiment_payload"]["max_ai_calls"])
        state.setdefault("resume_history", []).append(disclosure)
        _write_json(archive / "state.json", state)
        experiment = await _get_experiment(session_factory, experiment_id)
    elif experiment is not None and experiment.status in (
            "PARTIAL", "FAILED", "CANCELLED"):
        log(f"Previous attempt {experiment_id} ended "
            f"{experiment.status}; starting a fresh attempt "
            f"(can spend up to another "
            f"{plan['experiment_payload']['max_ai_calls']} AI calls).")
        state.setdefault("previous_attempts", []).append({
            "experiment_id": experiment_id,
            "status": experiment.status,
            "completed_prompts": int(experiment.completed_prompts or 0),
            "total_prompts": int(experiment.total_prompts or 0),
            "prior_logical_calls": await _prior_logical_calls(
                session_factory, experiment_id),
        })
        experiment = None
    if experiment is None:
        experiment_id = await _create_experiment(
            session_factory, plan,
            previous_attempts=state.get("previous_attempts"))
        state.update({
            "protocol_sha256": plan["protocol_sha256"],
            "models": plan["models"],
            "experiment_id": experiment_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        _write_json(archive / "state.json", state)
        log(f"Created experiment {experiment_id} "
            f"({spec['prompts']} prompts)")
    else:
        log(f"Resuming experiment {experiment_id} "
            f"(status {experiment.status}, "
            f"{experiment.completed_prompts}/{experiment.total_prompts})")

    # Benchmark-safe execution settings, enforced in-process so a
    # stale backend/.env (judge cap 192/512, timeout 30s,
    # concurrency 3, retries 3) cannot re-poison a run:
    # reasoning-default judges at reasoning_effort=low need the
    # 1024 verdict cap (reasoning + JSON), slow providers the
    # longer bounded timeout, at most 2 prompts in flight (also
    # bounds fail-fast overspend), and at least 4 attempts so
    # transient 503/timeout backoff runs 15/30/60s before giving
    # up. Target protocol untouched.
    _saved_settings = {
        name: getattr(settings, name) for name in (
            "JUDGE_MAX_TOKENS", "CRITIC_MAX_TOKENS",
            "LLM_TIMEOUT_SECONDS", "MAX_CONCURRENT_EVALS",
            "LLM_MAX_RETRIES")}
    settings.JUDGE_MAX_TOKENS = max(int(settings.JUDGE_MAX_TOKENS), 1024)
    settings.CRITIC_MAX_TOKENS = max(int(settings.CRITIC_MAX_TOKENS), 1024)
    settings.LLM_TIMEOUT_SECONDS = max(
        float(settings.LLM_TIMEOUT_SECONDS), 90.0)
    settings.MAX_CONCURRENT_EVALS = min(
        int(settings.MAX_CONCURRENT_EVALS), 2)
    settings.LLM_MAX_RETRIES = max(int(settings.LLM_MAX_RETRIES), 4)
    log(f"  execution: judge/critic cap "
        f"{settings.JUDGE_MAX_TOKENS}/{settings.CRITIC_MAX_TOKENS} "
        f"tokens, provider timeout {settings.LLM_TIMEOUT_SECONDS:.0f}s, "
        f"concurrency {settings.MAX_CONCURRENT_EVALS}, "
        f"max attempts {settings.LLM_MAX_RETRIES} "
        "(transient backoff 15/30/60s)")
    try:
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

    finally:
        for _name, _value in _saved_settings.items():
            setattr(settings, _name, _value)

    state["final_status"] = experiment.status
    state["completed_prompts"] = experiment.completed_prompts
    state["total_prompts"] = experiment.total_prompts
    state["finished_at"] = datetime.now(timezone.utc).isoformat()
    _write_json(archive / "state.json", state)

    if experiment.status != "COMPLETED" or \
            experiment.completed_prompts != spec["prompts"]:
        poison_failures, transient_ids, _preserved = \
            await _provider_failure_rows(session_factory, experiment_id)
        if poison_failures and spec["independent_judge_required"]:
            next_step = (
                "it contains poison provider-failure records: "
                "re-run with --fresh to abandon it and start over "
                "(do not resume it).")
        elif transient_ids and not poison_failures:
            next_step = (
                "it paused on transient provider failures: re-run "
                "the same command without --fresh to resume it "
                "(only transient error-fallback prompts re-run; "
                "completed prompts preserved).")
        else:
            next_step = (
                "re-running the same command resumes it if "
                "quota-stopped, otherwise starts a fresh attempt.")
        raise BenchmarkRunError(
            f"experiment {experiment_id} ended {experiment.status} "
            f"({experiment.completed_prompts}/{experiment.total_prompts})"
            + (f": {experiment.error_message}" if experiment.error_message
               else "")
            + f". Not publishable. Plan/state archived in {archive}; "
            + next_step)

    from app.services.benchmark_artifacts import export_experiment_artifacts

    bundle_path = archive / "bundle.json"
    async with session_factory() as session:
        bundle = await export_experiment_artifacts(
            session, experiment_id, str(bundle_path))
    verdict = verify_artifact_bundle(bundle, spec["protocol_version"])
    summary = summarize_artifact_bundle(bundle, spec["protocol_version"])
    _write_json(archive / "verification.json", verdict)
    _write_json(archive / "summary.json", summary)
    if spec["protocol_version"] != PROTOCOL_VERSION:
        # Blank human-audit export archived with the run: fill
        # human_label, then score-human-audit before citing labels.
        from app.services.human_audit import export_human_audit

        _write_json(archive / "human-audit.json",
                    export_human_audit(bundle))
    if not verdict["publishable"]:
        raise BenchmarkRunError(
            "bundle exported but verification failed: "
            + "; ".join(verdict["errors"])
            + f" (archived in {archive})")
    log(f"COMPLETED {spec['prompts']}/{spec['prompts']}, bundle "
        f"verified publishable. Archive: {archive}")
    return {"experiment_id": experiment_id, "archive_dir": str(archive),
            "plan": plan, "verification": verdict, "summary": summary}
