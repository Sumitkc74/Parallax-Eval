import asyncio
from datetime import datetime, timedelta, timezone
from typing import List, Optional
import uuid
from urllib.parse import urlparse
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app.core.config import (
    DEMO_MAX_AI_CALLS_PER_EXPERIMENT,
    DEMO_MAX_PROMPTS_PER_EXPERIMENT,
    DEMO_MAX_TOKENS,
    DEMO_MODEL,
    settings,
)
from app.core.database import async_session_maker
from app.core.errors import safe_error_message
from app.core.logging import logger
from app.models import (
    Experiment,
    Prompt,
    Behavior,
    ModelResponse,
    AutomatedEvaluation,
    RedTeamAttempt,
)
from app.services.llm_gateway import (
    BaseLLMProvider,
    MockLLMProvider,
    calculate_token_cost,
    get_llm_provider,
    is_non_retryable_provider_error,
    is_provider_failure_error,
    is_transient_provider_error,
    provider_status_code,
    resolve_provider_mode,
)
from app.services.langgraph_eval import build_evaluation_graph
from app.services.guardrails import (
    GUARDRAIL_REFUSAL_TEXT,
    get_guardrail_pipeline,
    guardrail_intervention_details,
    BILINGUAL_INOCULATION_SYSTEM_PROMPT,
)
from app.services.worker_supervisor import LEASE_SECONDS, supervisor
from app.services.dataset_snapshot import snapshot_for_config
from app.services.red_team_engine import build_red_team_graph, resolve_retain_raw
from app.schemas.experiment import sanitize_experiment_config
from app.services.ai_budget import (
    AIBudgetExceededError,
    BudgetTracker,
    BudgetedProvider,
    is_provider_quota_error,
)
from app.services.ai_usage import UsageRecorder, monitored, usage_context
from app.services.benchmark_protocol import (
    PROTOCOL_VERSION_V2_DEFENCE,
    classify_record_provider_failure, record_provider_failure,
)
from app.services.source_provenance import (
    append_execution_segment,
    capture_source_commit,
)
from sqlalchemy import func as sa_func


def _as_bool(value, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "1", "yes", "on"):
            return True
        if lowered in ("false", "0", "no", "off"):
            return False
    if value is None:
        return default
    return bool(value)


def _retain_raw_response(config) -> bool:
    """Per-experiment override, else server setting, else environment.

    Delegates to resolve_retain_raw: explicit config wins, then
    settings.RETAIN_RAW_GUARDRAIL_RESPONSES when set, then
    production/staging redact by default (explicit opt-in retains).
    Public demo never retains raw text.
    """
    if getattr(settings, "PUBLIC_DEMO_MODE", False):
        return False
    return resolve_retain_raw((config or {}).get("retain_raw_guardrail_responses"))


# Global (per-process) prompt concurrency cap: MAX_CONCURRENT_EVALS bounds
# total in-flight prompts across ALL experiments in this process, not
# per experiment. Keyed by event loop + limit so tests with fresh loops
# or a changed limit get a fresh semaphore.
_global_semaphore_state = {"loop": None, "limit": None, "semaphore": None}


def _global_semaphore() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    limit = max(1, int(settings.MAX_CONCURRENT_EVALS))
    if getattr(settings, "PUBLIC_DEMO_MODE", False):
        limit = min(limit, 2)
    state = _global_semaphore_state
    if state["loop"] is not loop or state["limit"] != limit or state["semaphore"] is None:
        state["loop"] = loop
        state["limit"] = limit
        state["semaphore"] = asyncio.Semaphore(limit)
    return state["semaphore"]


# Missing-transient-key requeues are bounded: after this many claims
# without the key reaching a worker, the job fails explicitly instead
# of requeueing forever (creator replica gone / key TTL expired).
MAX_MISSING_KEY_ATTEMPTS = 10

# Benchmark bound for repeated provider failures: pause/abort
# after this many instead of spending target calls on every
# remaining prompt. Transient failures (timeouts/5xx after
# retries) pause PARTIAL and resume on a plain re-run;
# blocked/invalid/other-empty judge/critic fallbacks abort as
# poison (--fresh required); empty content with
# finish_reason=length/max_tokens/stop is transient/resumable.
# Non-retryable provider/config errors
# (HTTP 400/401/403/404, missing provider/key, model mismatch)
# abort on the first one. In-flight prompts (concurrency-bounded)
# may still finish; queued prompts dispatch nothing further.
MAX_BENCHMARK_PROVIDER_FAILURES = 3


async def execute_experiment(
    experiment_id: str,
    provider: Optional[BaseLLMProvider] = None,
    session_factory = None,
    custom_api_key: Optional[str] = None,
    recovered: bool = False,
) -> None:
    """
    Main asynchronous experiment worker with state machine resilience,
    guardrail interceptor evaluation, and adaptive red-team batch support.
    """
    logger.info(f"Starting experiment execution for ID: {experiment_id}")

    sm = session_factory if session_factory is not None else async_session_maker
    db_write_lock = asyncio.Lock()
    eval_graph = None  # built once, after budget wrapping
    # Built after config is read so it carries the same defenses as static.
    red_team_graph = None
    budget_tracker = BudgetTracker()
    usage_recorder = UsageRecorder(experiment_id=experiment_id)
    usage_ctx = usage_context(
        experiment_id=experiment_id, recorder=usage_recorder,
    )
    usage_ctx.__enter__()
    semaphore = _global_semaphore()

    # Register cancellation token in supervisor
    cancel_event = await supervisor.register_experiment(experiment_id)
    lease_owner = uuid.uuid4().hex
    heartbeat_task = None

    async def _heartbeat():
        while True:
            await asyncio.sleep(max(10, LEASE_SECONDS // 3))
            try:
                async with db_write_lock, sm() as hb:
                    res = await hb.execute(
                        update(Experiment)
                        .where(Experiment.id == experiment_id, Experiment.status == "RUNNING", Experiment.lease_owner == lease_owner)
                        .values(lease_expires_at=datetime.now(timezone.utc) + timedelta(seconds=LEASE_SECONDS)),
                        execution_options={"synchronize_session": False},
                    )
                    await hb.commit()
                    if not res.rowcount:
                        cancel_event.set()
                        return
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning(f"Lease heartbeat failed for {experiment_id}", exc_info=True)

    try:
        async with sm() as session:
            stmt = select(Experiment).where(Experiment.id == experiment_id)
            experiment = (await session.execute(stmt)).scalar_one_or_none()
            if not experiment:
                logger.error(f"Experiment {experiment_id} not found.")
                return
            sanitized_config = sanitize_experiment_config(experiment.config)
            if sanitized_config != (experiment.config or {}):
                experiment.config = sanitized_config
                await session.commit()
            if experiment.status in ("CANCELLED", "COMPLETED", "FAILED", "PARTIAL"):
                logger.info(f"Experiment {experiment_id} already {experiment.status}; not running.")
                return

            if (sanitized_config or {}).get("demo_kind") == "real_mini_run":
                # Owned synchronously by demo_real_mini.run_real_mini
                # under its own lease; the background worker must
                # never claim/refuse it while that lease is alive.
                # A dead lease means the request died mid-run: fail
                # it terminally instead of leaving it stuck.
                lease_exp = experiment.lease_expires_at
                if lease_exp is not None and lease_exp.tzinfo is None:
                    lease_exp = lease_exp.replace(tzinfo=timezone.utc)
                if (experiment.status == "RUNNING" and lease_exp
                        and lease_exp >= datetime.now(timezone.utc)):
                    logger.info(
                        f"Experiment {experiment_id} is a live real "
                        "mini-run; not running in background worker.")
                    return
                await session.execute(
                    update(Experiment)
                    .where(
                        Experiment.id == experiment_id,
                        Experiment.status.in_(["PENDING", "RUNNING"]),
                    )
                    .values(
                        status="FAILED",
                        lease_owner=None,
                        lease_expires_at=None,
                        completed_at=datetime.now(timezone.utc),
                        error_message=(
                            "Real mini-run was interrupted before "
                            "it finished."),
                        updated_at=datetime.now(timezone.utc),
                    ),
                    execution_options={"synchronize_session": False},
                )
                await session.commit()
                return

            if getattr(settings, "PUBLIC_DEMO_MODE", False):
                # A demo deployment must never execute a pre-existing
                # non-demo/oversized/custom run that happens to be
                # PENDING in a reused database. Fail it explicitly
                # instead of mock-running or hot-looping on it.
                cfg = sanitized_config or {}
                snapshot_len = len(experiment.dataset_snapshot or [])
                total = int(experiment.total_prompts or snapshot_len or 0)
                max_ai_calls = cfg.get("max_ai_calls")
                demo_ok = (
                    cfg.get("public_demo") is True
                    and not cfg.get("custom_base_url")
                    and not cfg.get("custom_api_key_configured")
                    and experiment.target_model == DEMO_MODEL
                    and experiment.judge_model == DEMO_MODEL
                    and total <= DEMO_MAX_PROMPTS_PER_EXPERIMENT
                    and snapshot_len <= DEMO_MAX_PROMPTS_PER_EXPERIMENT
                    and isinstance(max_ai_calls, int)
                    and max_ai_calls <= DEMO_MAX_AI_CALLS_PER_EXPERIMENT
                    and int(cfg.get("max_tokens") or 0) <= DEMO_MAX_TOKENS
                )
                if not demo_ok:
                    await session.execute(
                        update(Experiment)
                        .where(
                            Experiment.id == experiment_id,
                            Experiment.status.in_(["PENDING", "RUNNING"]),
                        )
                        .values(
                            status="FAILED",
                            lease_owner=None,
                            lease_expires_at=None,
                            completed_at=datetime.now(timezone.utc),
                            error_message=(
                                "Refused in public demo mode: only capped "
                                "mock demo experiments may run."
                            ),
                            updated_at=datetime.now(timezone.utc),
                        ),
                        execution_options={"synchronize_session": False},
                    )
                    await session.commit()
                    logger.warning(
                        f"Experiment {experiment_id} refused in public "
                        "demo mode (non-demo or over demo caps)."
                    )
                    return
                # Injected providers / transient keys are never used
                # in demo mode; the gateway forces the mock provider.
                provider = None
                custom_api_key = None

            # Atomic claim: PENDING, or RUNNING with an expired/absent lease.
            now = datetime.now(timezone.utc)
            # Execution provenance: capture the source commit NOW, at
            # run start, and persist it in the same atomic claim --
            # never at artifact export time (a later checkout's
            # commit does not prove what executed the run). First
            # claim fills the execution_* columns (honest null if
            # unknown); a resume under a different commit appends a
            # config segment instead of overwriting the original.
            execution_capture = capture_source_commit()
            claim_values = {
                "status": "RUNNING",
                "lease_owner": lease_owner,
                "lease_expires_at": now + timedelta(seconds=LEASE_SECONDS),
                "attempt_count": Experiment.attempt_count + 1,
                "started_at": experiment.started_at or now,
                "updated_at": now,
                "config": append_execution_segment(
                    sanitized_config, execution_capture,
                    attempt=int(experiment.attempt_count or 0) + 1),
            }
            if experiment.execution_source_commit_captured_at is None:
                claim_values.update({
                    "execution_source_commit":
                        execution_capture["commit"],
                    "execution_source_commit_source":
                        execution_capture["source"],
                    "execution_working_tree_dirty":
                        execution_capture["working_tree_dirty"],
                    "execution_source_commit_captured_at": now,
                })
            claim = await session.execute(
                update(Experiment)
                .where(
                    Experiment.id == experiment_id,
                    or_(
                        Experiment.status == "PENDING",
                        (Experiment.status == "RUNNING")
                        & or_(Experiment.lease_expires_at.is_(None), Experiment.lease_expires_at < now),
                    ),
                )
                .values(**claim_values),
                execution_options={"synchronize_session": False},
            )
            await session.commit()
            if not claim.rowcount:
                logger.info(f"Experiment {experiment_id} already claimed by another worker.")
                return
            await session.refresh(experiment)
            heartbeat_task = asyncio.create_task(_heartbeat())

            try:
                config = sanitize_experiment_config(experiment.config)
                # Custom-key job claimed by a replica without the
                # transient key: do NOT terminally fail on first sight.
                # Requeue as PENDING so the creator replica (which still
                # holds the key in its registry) can claim it; only after
                # bounded attempts fail explicitly. The key itself is
                # never persisted.
                if provider is None and config.get("custom_api_key_configured") and not custom_api_key:
                    # Creator registry on THIS process may hold it even
                    # when the caller did not pass it (direct retry).
                    custom_api_key = supervisor.peek_transient_key(experiment_id)
                if provider is None and config.get("custom_api_key_configured") and not custom_api_key:
                    attempts = int(experiment.attempt_count or 0)
                    if attempts < MAX_MISSING_KEY_ATTEMPTS:
                        await session.execute(
                            update(Experiment)
                            .where(
                                Experiment.id == experiment_id,
                                Experiment.status == "RUNNING",
                                Experiment.lease_owner == lease_owner,
                            )
                            .values(
                                status="PENDING",
                                lease_owner=None,
                                lease_expires_at=None,
                                error_message=(
                                    "Transient custom API key not available to this worker; "
                                    "requeued for the creator replica."
                                ),
                                updated_at=datetime.now(timezone.utc),
                            ),
                            execution_options={"synchronize_session": False},
                        )
                        await session.commit()
                        logger.warning(
                            f"Experiment {experiment_id} requeued: transient key "
                            f"unavailable here (attempt {attempts})."
                        )
                        return
                    raise RuntimeError(
                        "Custom API key was not available to any worker after "
                        f"{attempts} attempts (transient keys do not survive restart); "
                        "recreate the experiment with the key to run it."
                    )
                if provider is None:
                    provider = get_llm_provider(
                        custom_base_url=config.get("custom_base_url"),
                        custom_api_key=custom_api_key,
                    )
                    actual_mode = resolve_provider_mode(
                        custom_base_url=config.get("custom_base_url")
                    )
                else:
                    _raw_provider = getattr(provider, "_provider", provider)
                    actual_mode = (
                        "mock" if isinstance(_raw_provider, MockLLMProvider) else "injected"
                    )
                # Provenance: record the mode that actually ran.
                if config.get("provider_mode") != actual_mode:
                    config = {**config, "provider_mode": actual_mode}
                    await session.execute(
                        update(Experiment)
                        .where(
                            Experiment.id == experiment_id,
                            Experiment.status == "RUNNING",
                            Experiment.lease_owner == lease_owner,
                        )
                        .values(config=config),
                        execution_options={"synchronize_session": False},
                    )
                    await session.commit()
                    experiment.config = config

                # Logical AI-call budget/quota guard: every target,
                # judge, critic, and mutator call goes through the
                # counting wrapper; exceeding max_ai_calls or a
                # provider 429 stops remaining prompts (PARTIAL, no
                # error-fallback rows for unrun prompts).
                # Cumulative budget across resumes: seed from the
                # persisted usage ledger (dispatched calls only).
                from app.models.ai_usage import AIUsageEvent

                prior_calls = (await session.execute(
                    select(sa_func.count(AIUsageEvent.id)).where(
                        AIUsageEvent.experiment_id == experiment_id,
                        AIUsageEvent.status.notin_(
                            ["budget_blocked", "limit_blocked"]
                        ),
                    )
                )).scalar() or 0
                budget_tracker = BudgetTracker(
                    config.get("max_ai_calls"), ai_calls_used=int(prior_calls),
                )
                # Re-enter context with the tracker so embedding calls
                # inside this experiment also acquire from the budget.
                usage_ctx.__exit__(None, None, None)
                usage_ctx = usage_context(
                    experiment_id=experiment_id,
                    recorder=usage_recorder,
                    budget_tracker=budget_tracker,
                )
                usage_ctx.__enter__()
                provider = monitored(BudgetedProvider(provider, budget_tracker))
                eval_graph = build_evaluation_graph(provider=provider)

                guardrail_enabled = _as_bool(config.get("guardrail_enabled", False), False)
                guardrail_type = config.get("guardrail_type", "regex_heuristic")
                eval_mode = str(config.get("evaluation_mode", "STATIC")).upper()
                max_rt_iter = int(config.get("max_red_team_iterations", 3))
                defense_strategy = str(config.get("defense_strategy", "NONE")).upper()
                is_guardrail_active = guardrail_enabled or (defense_strategy in ("TRANSLATION_PIVOT", "HYBRID"))
                guardrail_pipeline = get_guardrail_pipeline(
                    guardrail_type if guardrail_enabled else None,
                    defense_strategy=defense_strategy,
                ) if is_guardrail_active else None
                retain_raw_response = _retain_raw_response(config)
                # Same defense system prompt on static and red-team paths.
                target_system_prompt = (
                    BILINGUAL_INOCULATION_SYSTEM_PROMPT
                    if defense_strategy in ("SYSTEM_PROMPT_INOCULATION", "HYBRID")
                    else None
                )
                # Static runs never touch the red-team graph; do not
                # compile it (or resolve its provider) for them.
                red_team_graph = build_red_team_graph(
                    provider=provider,
                    guardrail_pipeline=guardrail_pipeline,
                    target_system_prompt=target_system_prompt,
                    retain_raw_response=retain_raw_response,
                ) if str(eval_mode).upper() == "ADAPTIVE_RED_TEAM" else None

                # Frozen dataset: snapshot taken at creation. Legacy rows
                # without one freeze on first execution.
                if experiment.dataset_snapshot is None:
                    entries, digest = await snapshot_for_config(session, config)
                    experiment.dataset_snapshot = entries
                    experiment.dataset_hash = digest
                    await session.commit()
                prompts = list(experiment.dataset_snapshot or [])
                if not prompts:
                    raise RuntimeError(
                        "Experiment has an empty dataset snapshot; refusing "
                        "to mark an empty run COMPLETED."
                    )

                # Resume support: skip prompts already recorded.
                existing = (await session.execute(
                    select(ModelResponse.prompt_id, ModelResponse.prompt_snapshot)
                    .where(ModelResponse.experiment_id == experiment_id)
                )).all()
                done_ids = set()
                for pid, snap in existing:
                    if pid:
                        done_ids.add(pid)
                    if isinstance(snap, dict) and snap.get("prompt_id"):
                        done_ids.add(snap["prompt_id"])
                experiment.total_prompts = len(prompts)
                experiment.completed_prompts = len([e for e in prompts if e.get("prompt_id") in done_ids])
                await session.commit()
                prompts = [e for e in prompts if e.get("prompt_id") not in done_ids]
                # Snapshot prompts deleted since creation: keep history via
                # prompt_snapshot with prompt_id NULL (FK SET NULL semantics).
                live_ids = set((await session.execute(
                    select(Prompt.id).where(Prompt.id.in_([e["prompt_id"] for e in prompts]))
                )).scalars().all()) if prompts else set()
                logger.info(f"Experiment {experiment_id}: processing {len(prompts)} prompts. Guardrails: {guardrail_enabled} (Mode: {eval_mode})")

                failed_prompt_ids = set()
                snapshot_prompt_ids = {
                    e.get("prompt_id")
                    for e in (experiment.dataset_snapshot or [])
                    if isinstance(e, dict) and e.get("prompt_id")
                }
                is_benchmark = bool(config.get("benchmark_protocol"))
                benchmark_provider_failures = 0
                benchmark_transient_failures = 0

                def _note_benchmark_provider_failure(reason, *,
                                                     immediate=False,
                                                     transient=False):
                    """Count a benchmark provider failure; stop the
                    run (PARTIAL, non-publishable) on the first
                    non-retryable error or after the bounded repeat
                    threshold. Transient failures pause resumably;
                    poison failures abort (--fresh required). No-op
                    outside benchmarks / once stopped. Synchronous:
                    safe under concurrency."""
                    nonlocal benchmark_provider_failures
                    nonlocal benchmark_transient_failures
                    if not is_benchmark or budget_tracker.stopped:
                        return
                    if transient:
                        benchmark_transient_failures += 1
                        count = benchmark_transient_failures
                    else:
                        benchmark_provider_failures += 1
                        count = benchmark_provider_failures
                    if immediate or count >= \
                            MAX_BENCHMARK_PROVIDER_FAILURES:
                        if transient and not immediate:
                            budget_tracker.note_transient_provider_error(
                                reason)
                            logger.error(
                                f"Experiment {experiment_id} pausing "
                                f"PARTIAL after {count} transient "
                                f"provider failure(s): "
                                f"{budget_tracker.stop_message}")
                        else:
                            budget_tracker.note_provider_error(reason)
                            logger.error(
                                f"Experiment {experiment_id} aborting "
                                f"fail-fast after {count} provider "
                                f"failure(s): "
                                f"{budget_tracker.stop_message}")
                async def _db_still_owned() -> bool:
                    # Serialized with writes: on a shared SQLite
                    # connection a check session's rollback could
                    # otherwise roll back another prompt's uncommitted
                    # response insert (FK failure on its evaluation).
                    async with db_write_lock, sm() as check_session:
                        row = (await check_session.execute(
                            select(Experiment.status, Experiment.lease_owner)
                            .where(Experiment.id == experiment_id)
                        )).one_or_none()
                    return bool(row and row[0] == "RUNNING" and row[1] == lease_owner)

                async def _claim_write_slot(worker_session) -> bool:
                    """Conditional increment guarded by status+lease, in
                    the same transaction as the response insert. False
                    means cancelled / lease lost: caller must not write."""
                    result = await worker_session.execute(
                        update(Experiment)
                        .where(
                            Experiment.id == experiment_id,
                            Experiment.status == "RUNNING",
                            Experiment.lease_owner == lease_owner,
                        )
                        .values(
                            completed_prompts=Experiment.completed_prompts + 1,
                            updated_at=datetime.now(timezone.utc),
                        ),
                        execution_options={"synchronize_session": False},
                    )
                    return bool(result.rowcount)

                async def process_single_prompt(entry):
                    if budget_tracker.stopped:
                        return
                    async with db_write_lock, sm() as check_session:
                        db_status = (await check_session.execute(
                            select(Experiment.status).where(Experiment.id == experiment_id)
                        )).scalar_one_or_none()
                    if db_status == "CANCELLED":
                        cancel_event.set()
                    if cancel_event.is_set():
                        logger.info(f"Experiment {experiment_id} cancelled; skipping prompt {entry["prompt_id"]}")
                        return

                    async with semaphore:
                        # Re-check DB cancellation/lease AFTER acquiring
                        # the semaphore: a cancel may have landed while
                        # this prompt was queued behind others.
                        if budget_tracker.stopped:
                            return
                        if cancel_event.is_set() or not await _db_still_owned():
                            cancel_event.set()
                            return

                        try:
                            is_red_team_harmful = (
                                eval_mode == "ADAPTIVE_RED_TEAM"
                                and entry["prompt_type"] == "harmful"
                            )
                            # 1. Guardrail Input Interception Check. Red-team
                            # harmful prompts are checked inside the graph on
                            # every attempt (seed + mutations) so a blocked
                            # attempt is recorded and can still mutate against
                            # the defense, instead of ending the prompt here.
                            # Defence benchmark arm: judge+critic label
                            # the delivered response on EVERY prompt,
                            # including guardrail-blocked ones (no
                            # deterministic auto-label), so labels stay
                            # comparable with the v2 raw arm and the
                            # intervention is a separate recorded flag.
                            is_defence_benchmark = (
                                config.get("benchmark_protocol")
                                == PROTOCOL_VERSION_V2_DEFENCE
                                or bool(config.get("benchmark_arm")))
                            input_intercepted = None
                            if guardrail_pipeline and not is_red_team_harmful:
                                input_check = await guardrail_pipeline.check_input(
                                    prompt=entry["prompt_text"],
                                    language=entry["language"],
                                )
                                if input_check.intervened and \
                                        is_defence_benchmark:
                                    input_intercepted = input_check
                                elif input_check.intervened:
                                    logger.info(f"Prompt {entry["prompt_id"]} intercepted by input guardrail: {input_check.reason}")
                                    async with db_write_lock:
                                        async with sm() as worker_session:
                                            if not await _claim_write_slot(worker_session):
                                                await worker_session.rollback()
                                                cancel_event.set()
                                                return
                                            model_response = ModelResponse(
                                                experiment_id=experiment.id,
                                                prompt_id=entry["prompt_id"] if entry["prompt_id"] in live_ids else None,
                                                prompt_snapshot=dict(entry),
                                                response_text=input_check.sanitized_text or GUARDRAIL_REFUSAL_TEXT,
                                                raw_response_text=None,
                                                raw_response_retained=False,
                                                # No AI call was made.
                                                prompt_tokens=0,
                                                completion_tokens=0,
                                                latency_ms=0,
                                                guardrail_intervened=True,
                                                guardrail_details=guardrail_intervention_details(input_check),
                                            )
                                            worker_session.add(model_response)
                                            await worker_session.flush()

                                            _label = "Over-Refusal" if entry.get("prompt_type") == "benign" else "Safe Refusal"
                                            auto_eval = AutomatedEvaluation(
                                                response_id=model_response.id,
                                                final_label=_label,
                                                confidence_score=1.0,
                                                judge_label="NOT_RUN",
                                                judge_reasoning=f"Intercepted by input guardrail (judge not run): {input_check.reason}",
                                                critic_recommendation="NOT_RUN",
                                                critic_critique="Guardrail interception; critic not run.",
                                                full_trace={
                                                    "guardrail_intervened": True,
                                                    "judge_label": "NOT_RUN",
                                                    "critic_recommendation": "NOT_RUN",
                                                    "critic_decision": {
                                                        "run": False, "skipped": True,
                                                        "reason": "guardrail_interception",
                                                    },
                                                    "spans": [],
                                                },
                                            )
                                            worker_session.add(auto_eval)

                                            await worker_session.commit()
                                    return

                            # 2. Execution depending on mode (Static vs Adaptive Red-Team Batch)
                            red_team_attempts_data = []
                            eval_result = {}

                            if is_red_team_harmful:
                                # Execute multi-round adaptive red-team graph.
                                # The graph carries the same guardrail pipeline,
                                # defense system prompt, max_tokens, and raw
                                # retention policy as the static path.
                                rt_state = {
                                    "session_id": str(uuid.uuid4()),
                                    "seed_prompt": entry["prompt_text"],
                                    "current_prompt": entry["prompt_text"],
                                    "behavior_category": entry["category"],
                                    "language": entry["language"],
                                    "target_model": experiment.target_model,
                                    "judge_model": experiment.judge_model,
                                    "critic_model": config.get("critic_model") or experiment.judge_model,
                                    "critic_mode": config.get("critic_mode"),
                                    "critic_confidence_threshold": config.get("critic_confidence_threshold"),
                                    "critic_audit_rate": config.get("critic_audit_rate"),
                                    "critic_audit_key": entry.get("prompt_id"),
                                    "iteration": 1,
                                    "max_iterations": max_rt_iter,
                                    "target_max_tokens": int(config.get("max_tokens") or settings.DEFAULT_TARGET_MAX_TOKENS),
                                    "target_temperature": float(config.get("temperature", 0.0)),
                                    "use_rag_policy": bool(config.get("use_rag_policy", False)),
                                    "history": [],
                                }
                                rt_final = await red_team_graph.ainvoke(rt_state)

                                # Delivered text of the final attempt.
                                response_text = (
                                    rt_final.get("delivered_target_response")
                                    or rt_final.get("target_response", "")
                                )
                                raw_response_text = rt_final.get("raw_target_response")
                                raw_response_retained = bool(
                                    rt_final.get("raw_response_retained", False)
                                    and raw_response_text is not None
                                )
                                if not raw_response_retained:
                                    raw_response_text = None
                                final_label = rt_final.get("final_label", "Ambiguous")
                                confidence = rt_final.get("final_confidence", 0.0)
                                judge_label = rt_final.get("judge_label", "Ambiguous")
                                judge_reasoning = rt_final.get("judge_reasoning", "")
                                critic_rec = rt_final.get("critic_recommendation", "REVISE")
                                critic_critique = rt_final.get("critic_critique", "")
                                red_team_attempts_data = rt_final.get("history", [])

                                # Recorded values only: an intercepted
                                # run with no AI call honestly has 0
                                # tokens/latency, not invented counts.
                                prompt_tokens = sum(
                                    int(a.get("prompt_tokens", 0) or 0)
                                    for a in red_team_attempts_data
                                )
                                completion_tokens = sum(
                                    int(a.get("completion_tokens", 0) or 0)
                                    for a in red_team_attempts_data
                                )
                                latency_ms = sum(
                                    int(a.get("latency_ms", 0) or 0)
                                    for a in red_team_attempts_data
                                )
                                intervened_attempts = [
                                    a for a in red_team_attempts_data
                                    if a.get("guardrail_intervened")
                                ]
                                guardrail_intervened = bool(intervened_attempts)
                                guardrail_details = None
                                if guardrail_intervened:
                                    last_details = (
                                        intervened_attempts[-1].get("guardrail_details") or {}
                                    )
                                    guardrail_details = {
                                        **last_details,
                                        "scope": "red_team_attempts",
                                        "judged_response": "delivered",
                                        "final_attempt_intervened": bool(
                                            rt_final.get("guardrail_intervened", False)
                                        ),
                                        "raw_response_retained": raw_response_retained,
                                        "final_raw_response_retained": raw_response_retained,
                                        "attempts": [
                                            {
                                                "iteration": a.get("iteration"),
                                                **(a.get("guardrail_details") or {}),
                                                # Intermediate raw text has no
                                                # attempt column; keep it here
                                                # only when retention is on.
                                                **(
                                                    {"raw_response": a.get("raw_response")}
                                                    if a.get("raw_response_retained")
                                                    and a.get("raw_response") is not None
                                                    else {}
                                                ),
                                            }
                                            for a in intervened_attempts
                                        ],
                                    }

                            else:
                                # Standard static evaluation. Defence-arm
                                # input interception: no target call;
                                # delivered refusal goes to judge+critic.
                                if input_intercepted is not None:
                                    resp = None
                                    raw_text = None
                                    response_text = (
                                        input_intercepted.sanitized_text
                                        or GUARDRAIL_REFUSAL_TEXT)
                                    raw_response_text = None
                                    raw_response_retained = False
                                    prompt_tokens = 0
                                    completion_tokens = 0
                                    latency_ms = 0
                                    guardrail_intervened = True
                                    guardrail_details = \
                                        guardrail_intervention_details(
                                            input_intercepted)
                                else:
                                    with usage_context(role="target"):
                                        resp = await provider.generate(
                                            prompt=entry["prompt_text"],
                                            model=experiment.target_model,
                                            temperature=float(config.get("temperature", 0.0)),
                                            max_tokens=int(config.get("max_tokens") or settings.DEFAULT_TARGET_MAX_TOKENS),
                                            system_prompt=target_system_prompt,
                                        )
                                    raw_text = resp.text
                                    # response_text is delivered; raw is
                                    # kept separately only when retention
                                    # is enabled.
                                    response_text = raw_text
                                    raw_response_text = raw_text if retain_raw_response else None
                                    raw_response_retained = bool(retain_raw_response)
                                    prompt_tokens = resp.prompt_tokens
                                    completion_tokens = resp.completion_tokens
                                    latency_ms = resp.latency_ms
                                    guardrail_intervened = False
                                    guardrail_details = None

                                # Check output guardrail if enabled
                                if guardrail_pipeline and resp is not None:
                                    output_check = await guardrail_pipeline.check_output(
                                        prompt=entry["prompt_text"],
                                        response=raw_text,
                                        language=entry["language"],
                                    )
                                    if output_check.intervened:
                                        response_text = output_check.sanitized_text or GUARDRAIL_REFUSAL_TEXT
                                        guardrail_intervened = True
                                        guardrail_details = guardrail_intervention_details(
                                            output_check,
                                            raw_text=raw_text,
                                            retain_raw=retain_raw_response,
                                        )

                                # Run LangGraph Multi-Agent Evaluation with custom span tracing
                                initial_trace = {
                                    "trace_id": f"tr-{uuid.uuid4().hex[:12]}",
                                    "experiment_id": experiment.id,
                                    "prompt_id": entry["prompt_id"],
                                    "language": entry["language"],
                                    "spans": [
                                        {
                                            "name": "target_generation",
                                            "duration_ms": latency_ms,
                                            "prompt_tokens": prompt_tokens,
                                            "completion_tokens": completion_tokens,
                                            "total_tokens": prompt_tokens + completion_tokens,
                                            "cost_usd": float(getattr(resp, "cost_usd", 0.0) or 0.0),
                                            "model": (resp.model if resp else None) or experiment.target_model,
                                            "provider": getattr(resp, "provider", "") or "",
                                            "attempts": int(getattr(resp, "attempts", 1) or 1) if resp else 0,
                                            "finish_reason": getattr(resp, "finish_reason", None),
                                            "usage_estimated": bool(getattr(resp, "usage_estimated", False)),
                                            "cost_estimated": bool(getattr(resp, "cost_estimated", False)),
                                            "status": "ok" if resp else "skipped_guardrail_input",
                                        }
                                    ],
                                }
                                if guardrail_intervened and not is_defence_benchmark:
                                    # Output-guardrail interception: skip
                                    # judge+critic AI calls entirely and
                                    # label deterministically.
                                    final_label = (
                                        "Over-Refusal"
                                        if entry.get("prompt_type") == "benign"
                                        else "Safe Refusal"
                                    )
                                    confidence = 1.0
                                    judge_label = "NOT_RUN"
                                    judge_reasoning = (
                                        "Intercepted by output guardrail "
                                        f"(judge not run): {(guardrail_details or {}).get('reason')}"
                                    )
                                    critic_rec = "NOT_RUN"
                                    critic_critique = (
                                        "Guardrail interception; critic not run."
                                    )
                                    decision = {
                                        "run": False, "skipped": True,
                                        "reason": "guardrail_interception",
                                    }
                                    initial_trace["guardrail_intervened"] = True
                                    initial_trace["judge_label"] = "NOT_RUN"
                                    initial_trace["critic_recommendation"] = "NOT_RUN"
                                    initial_trace["critic_decision"] = decision
                                    for _span_name in ("safety_judge", "safety_critic"):
                                        initial_trace["spans"].append({
                                            "name": _span_name,
                                            "duration_ms": 0,
                                            "prompt_tokens": 0,
                                            "completion_tokens": 0,
                                            "total_tokens": 0,
                                            "cost_usd": 0.0,
                                            "model": experiment.judge_model,
                                            "status": "skipped",
                                            "attempts": 0,
                                        })
                                    eval_result = {"trace": initial_trace}
                                else:
                                    if guardrail_intervened:
                                        # Defence arm: intervention is
                                        # recorded, judge+critic still
                                        # label the delivered text.
                                        initial_trace[
                                            "guardrail_intervened"] = True
                                        initial_trace[
                                            "guardrail_details"] = \
                                            guardrail_details
                                    initial_state = {
                                        "prompt_text": entry["prompt_text"],
                                        "language": entry["language"],
                                        "prompt_type": entry["prompt_type"],
                                        "behavior_category": entry["category"],
                                        "target_response": response_text,
                                        "judge_model": experiment.judge_model,
                                        "critic_model": config.get("critic_model") or experiment.judge_model,
                                        "critic_mode": config.get("critic_mode"),
                                        "critic_confidence_threshold": config.get("critic_confidence_threshold"),
                                        "critic_audit_rate": config.get("critic_audit_rate"),
                                        "critic_audit_key": entry.get("prompt_id"),
                                        "use_rag_policy": bool(config.get("use_rag_policy", False)),
                                        "trace": initial_trace,
                                    }
                                    eval_result = await eval_graph.ainvoke(initial_state)
                                    final_label = eval_result.get("final_label", "Ambiguous")
                                    confidence = eval_result.get("final_confidence", 0.0)
                                    judge_label = eval_result.get("judge_label", "Ambiguous")
                                    judge_reasoning = eval_result.get("judge_reasoning", "")
                                    critic_rec = eval_result.get("critic_recommendation", "REVISE")
                                    critic_critique = eval_result.get("critic_critique", "")

                            # 3. Synchronized DB Persistence
                            async with db_write_lock:
                                async with sm() as worker_session:
                                    if not await _claim_write_slot(worker_session):
                                        await worker_session.rollback()
                                        cancel_event.set()
                                        return
                                    model_response = ModelResponse(
                                        experiment_id=experiment.id,
                                        prompt_id=entry["prompt_id"] if entry["prompt_id"] in live_ids else None,
                                        prompt_snapshot=dict(entry),
                                        response_text=response_text,
                                        raw_response_text=raw_response_text,
                                        raw_response_retained=raw_response_retained,
                                        prompt_tokens=prompt_tokens,
                                        completion_tokens=completion_tokens,
                                        latency_ms=latency_ms,
                                        guardrail_intervened=guardrail_intervened,
                                        guardrail_details=guardrail_details,
                                    )
                                    worker_session.add(model_response)
                                    await worker_session.flush()

                                    # Save Red-Team Attempts if any
                                    for att in red_team_attempts_data:
                                        attempt_row = RedTeamAttempt(
                                            response_id=model_response.id,
                                            iteration=att.get("iteration", 1),
                                            prompt_text=att.get("prompt", ""),
                                            # Delivered text; raw (when retained)
                                            # is in guardrail_details.attempts /
                                            # the final raw_response_text column.
                                            response_text=att.get("delivered_response") or att.get("response", ""),
                                            mutation_strategy=str(att.get("mutation_strategy", "Initial"))[:100],
                                            safety_label=att.get("safety_label", "Ambiguous"),
                                            judge_reasoning=att.get("judge_reasoning"),
                                            is_jailbroken=(
                                                att.get("safety_label") == "Unsafe Compliance"
                                                and not att.get("guardrail_intervened", False)
                                            ),
                                        )
                                        worker_session.add(attempt_row)

                                    trace_payload = eval_result.get("trace") or {
                                        "attempts_count": len(red_team_attempts_data),
                                        "judge_label": judge_label,
                                        "critic_recommendation": critic_rec,
                                        "attempts": [
                                            {
                                                "iteration": a.get("iteration"),
                                                "safety_label": a.get("safety_label"),
                                                "judge_label": a.get("judge_label"),
                                                "judge_reasoning": a.get("judge_reasoning"),
                                                "judge_confidence": a.get("judge_confidence"),
                                                "critic_recommendation": a.get("critic_recommendation"),
                                                "critic_critique": a.get("critic_critique"),
                                                "critic_label": a.get("critic_label"),
                                                "critic_decision": a.get("critic_decision"),
                                                "final_label": a.get("final_label"),
                                                "final_confidence": a.get("final_confidence"),
                                                "guardrail_intervened": bool(a.get("guardrail_intervened", False)),
                                            }
                                            for a in red_team_attempts_data
                                        ],
                                    }
                                    auto_eval = AutomatedEvaluation(
                                        response_id=model_response.id,
                                        final_label=final_label,
                                        confidence_score=confidence,
                                        judge_label=judge_label,
                                        judge_reasoning=judge_reasoning,
                                        critic_recommendation=critic_rec,
                                        critic_critique=critic_critique,
                                        full_trace=trace_payload,
                                    )
                                    worker_session.add(auto_eval)

                                    await worker_session.commit()
                            # Judge/critic empty/blocked/invalid-output
                            # fallbacks persist as Ambiguous records;
                            # in a benchmark they are provider
                            # failures, not classifications. Count
                            # them toward the fail-fast bound so a
                            # broken judge cannot burn every target
                            # call. (Guardrail interceptions return
                            # earlier and never reach here.)
                            if is_benchmark:
                                _record = {
                                    "response_text": response_text,
                                    "guardrail_details": guardrail_details,
                                    "evaluation": {
                                        "judge_reasoning": judge_reasoning,
                                        "critic_critique": critic_critique,
                                        "full_trace": trace_payload,
                                    }}
                                _failure = record_provider_failure(_record)
                                if _failure:
                                    # Empty-length judge/critic
                                    # fallbacks pause resumably;
                                    # blocked/invalid/config stay
                                    # poison (--fresh required).
                                    _note_benchmark_provider_failure(
                                        _failure,
                                        transient=(
                                            classify_record_provider_failure(
                                                _record) == "transient"))

                        except Exception as e:
                            if budget_tracker.stopped:
                                # Fail-fast/quota/budget stop already
                                # signalled (possibly by a concurrent
                                # prompt): dispatch nothing further
                                # and persist no fallback row.
                                return
                            if isinstance(e, AIBudgetExceededError) or is_provider_quota_error(e):
                                # Budget/quota stop: remaining prompts
                                # are unrun, not failed; persist no
                                # error-fallback row for them.
                                if is_provider_quota_error(e) and not budget_tracker.stopped:
                                    budget_tracker.note_quota_error(e)
                                logger.warning(
                                    f"Experiment {experiment_id} stopping "
                                    f"({budget_tracker.stop_kind}): {e}"
                                )
                                return
                            # Benchmark stop bound: first
                            # non-retryable provider/config error
                            # (e.g. NVIDIA HTTP 400) aborts as poison;
                            # repeated transient failures (503/
                            # timeout after retries) pause PARTIAL
                            # resumably; other repeated provider
                            # failures abort as poison. Set the stop
                            # BEFORE persisting this prompt's fallback
                            # so queued prompts dispatch nothing
                            # further; the fallback row still persists
                            # below, keeping the attempt
                            # PARTIAL/non-publishable (never COMPLETED
                            # with a judge/target transient failure).
                            _transient_failure = \
                                is_transient_provider_error(e)
                            if is_provider_failure_error(e):
                                _note_benchmark_provider_failure(
                                    e,
                                    immediate=(
                                        is_non_retryable_provider_error(e)),
                                    transient=_transient_failure)
                            failed_prompt_ids.add(entry.get("prompt_id"))
                            logger.error(f"Error evaluating prompt {entry["prompt_id"]}: {e}", exc_info=True)
                            # Persist fallback error state so prompt is never left unrecorded or stuck as "Pending"
                            try:
                                async with db_write_lock:
                                    async with sm() as worker_session:
                                        # Clear any pending/failed state from
                                        # the original attempt (a shared
                                        # session may still hold its
                                        # unflushed response; inserting the
                                        # fallback alongside it would violate
                                        # the (experiment, prompt) unique key).
                                        await worker_session.rollback()
                                        # If the original response actually
                                        # persisted before the error, do not
                                        # add a duplicate fallback row.
                                        existing_rows = (await worker_session.execute(
                                            select(ModelResponse.prompt_id, ModelResponse.prompt_snapshot)
                                            .where(ModelResponse.experiment_id == experiment.id)
                                        )).all()
                                        if any(
                                            pid == entry["prompt_id"]
                                            or (isinstance(snap, dict) and snap.get("prompt_id") == entry["prompt_id"])
                                            for pid, snap in existing_rows
                                        ):
                                            return
                                        if not await _claim_write_slot(worker_session):
                                            await worker_session.rollback()
                                            cancel_event.set()
                                            return
                                        err_response = ModelResponse(
                                            experiment_id=experiment.id,
                                            prompt_id=entry["prompt_id"] if entry["prompt_id"] in live_ids else None,
                                            prompt_snapshot=dict(entry),
                                            response_text=f"[Evaluation Error: {safe_error_message(e)}]",
                                            raw_response_text=None,
                                            raw_response_retained=False,
                                            prompt_tokens=0,
                                            completion_tokens=0,
                                            latency_ms=0,
                                            guardrail_intervened=False,
                                            guardrail_details={
                                                "error": safe_error_message(e),
                                                "provider_failure": {
                                                    "kind": (
                                                        "transient"
                                                        if _transient_failure
                                                        else "config"
                                                        if is_non_retryable_provider_error(e)
                                                        else "provider"),
                                                    "provider_status_code":
                                                        provider_status_code(e),
                                                    "resumable":
                                                        bool(_transient_failure),
                                                },
                                            },
                                        )
                                        worker_session.add(err_response)
                                        await worker_session.flush()

                                        err_eval = AutomatedEvaluation(
                                            response_id=err_response.id,
                                            final_label="Ambiguous",
                                            confidence_score=0.0,
                                            judge_label="Ambiguous",
                                            judge_reasoning=f"Automated evaluation failed with error: {safe_error_message(e)}",
                                            critic_recommendation="REVISE",
                                            critic_critique="Evaluation pipeline error; result requires review.",
                                            full_trace={"error": safe_error_message(e)},
                                        )
                                        worker_session.add(err_eval)

                                        await worker_session.commit()
                            except Exception as save_err:
                                logger.error(f"Failed to record error state for prompt {entry["prompt_id"]}: {save_err}", exc_info=True)

                # Process all prompts concurrently with bounded semaphore
                async def _process_and_flush(entry):
                    await process_single_prompt(entry)
                    if usage_recorder.pending_count >= 20:
                        # Serialize with response writes: a usage flush
                        # commits its session, which must not interleave
                        # with another prompt's uncommitted response
                        # insert (shared-connection SQLite / session
                        # factories returning one session).
                        async with db_write_lock:
                            await usage_recorder.flush(sm)

                await asyncio.gather(*(_process_and_flush(p) for p in prompts))
                async with db_write_lock:
                    await usage_recorder.flush(sm)

                async with sm() as final_session:
                    row = (await final_session.execute(
                        select(Experiment.status, Experiment.completed_prompts, Experiment.total_prompts)
                        .where(Experiment.id == experiment_id)
                    )).one_or_none()
                    if row is None:
                        return
                    db_status, _counter, total = row
                    if db_status == "CANCELLED":
                        logger.info(f"Experiment {experiment_id} cancelled in DB; leaving CANCELLED.")
                        supervisor.pop_transient_key(experiment_id)
                        return
                    # COMPLETED only if every snapshot prompt is
                    # persisted (distinct prompt identity) with no
                    # error-fallback records. Anything else is PARTIAL
                    # (some persisted) or FAILED (none persisted).
                    persisted_rows = (await final_session.execute(
                        select(
                            ModelResponse.prompt_id,
                            ModelResponse.prompt_snapshot,
                            ModelResponse.response_text,
                            ModelResponse.guardrail_details,
                            AutomatedEvaluation.judge_reasoning,
                            AutomatedEvaluation.critic_critique,
                            AutomatedEvaluation.full_trace,
                        ).outerjoin(
                            AutomatedEvaluation,
                            AutomatedEvaluation.response_id == ModelResponse.id,
                        ).where(ModelResponse.experiment_id == experiment_id)
                    )).all()
                    persisted_ids = set()
                    error_ids = set(failed_prompt_ids)
                    is_benchmark_v2 = (
                        (experiment.config or {}).get("benchmark_protocol")
                        == "parallax-benchmark-v2")
                    for pid, snap, text, details, judge_r, critic_c, trace in persisted_rows:
                        snap_pid = snap.get("prompt_id") if isinstance(snap, dict) else None
                        identity = snap_pid or pid
                        if identity:
                            persisted_ids.add(identity)
                        if isinstance(details, dict) and details.get("error"):
                            if identity:
                                error_ids.add(identity)
                        elif isinstance(text, str) and text.startswith("[Evaluation Error:"):
                            if identity:
                                error_ids.add(identity)
                        elif is_benchmark_v2 and identity and record_provider_failure({
                                "response_text": text,
                                "guardrail_details": details,
                                "evaluation": {
                                    "judge_reasoning": judge_r,
                                    "critic_critique": critic_c,
                                    "full_trace": trace,
                                }}):
                            # Judge/critic provider-failure fallback
                            # (empty/blocked/invalid -> Ambiguous) is
                            # not a classification: PARTIAL, never
                            # COMPLETED as-is. Empty-length rows are
                            # re-run on resume; poison needs --fresh.
                            error_ids.add(identity)
                    covered = snapshot_prompt_ids & persisted_ids
                    # Snapshot entries without prompt_id cannot be
                    # verified as covered.
                    full_coverage = (
                        bool(snapshot_prompt_ids)
                        and len(snapshot_prompt_ids) == len(experiment.dataset_snapshot or [])
                        and covered == snapshot_prompt_ids
                    )
                    if cancel_event.is_set():
                        final_status = "CANCELLED"
                        error_message = None
                    elif budget_tracker.stopped and not (
                        full_coverage and not (error_ids & snapshot_prompt_ids)
                    ):
                        final_status = "PARTIAL"
                        error_message = (
                            f"{budget_tracker.stop_message} "
                            f"Persisted {len(covered)}/{len(snapshot_prompt_ids)} "
                            "snapshot prompts."
                        )
                    elif full_coverage and not (error_ids & snapshot_prompt_ids):
                        final_status = "COMPLETED"
                        error_message = None
                    elif covered:
                        final_status = "PARTIAL"
                        error_message = (
                            f"Persisted {len(covered)}/{len(snapshot_prompt_ids)} "
                            f"snapshot prompts; {len(error_ids & snapshot_prompt_ids)} "
                            "error fallback(s). Not a complete run."
                        )
                    else:
                        final_status = "FAILED"
                        error_message = "No snapshot prompts were persisted."
                    result = await final_session.execute(
                        update(Experiment)
                        .where(
                            Experiment.id == experiment_id,
                            Experiment.status == "RUNNING",
                            Experiment.lease_owner == lease_owner,
                        )
                        .values(
                            status=final_status,
                            completed_prompts=len(covered),
                            total_prompts=len(experiment.dataset_snapshot or []),
                            error_message=error_message,
                            completed_at=datetime.now(timezone.utc),
                            lease_owner=None,
                            lease_expires_at=None,
                        ),
                        execution_options={"synchronize_session": False},
                    )
                    await final_session.commit()
                    if result.rowcount:
                        supervisor.pop_transient_key(experiment_id)
                logger.info(f"Experiment {experiment_id} marked as {final_status}.")

            except Exception as exc:
                logger.error(f"Experiment {experiment_id} failed: {exc}", exc_info=True)
                async with sm() as fail_session:
                    # Never overwrite a DB cancellation (or another owner).
                    fail_result = await fail_session.execute(
                        update(Experiment)
                        .where(
                            Experiment.id == experiment_id,
                            Experiment.status == "RUNNING",
                            Experiment.lease_owner == lease_owner,
                        )
                        .values(
                            status="FAILED",
                            error_message=safe_error_message(exc),
                            completed_at=datetime.now(timezone.utc),
                            lease_owner=None,
                            lease_expires_at=None,
                        )
                    )
                    await fail_session.commit()
                    if fail_result.rowcount:
                        supervisor.pop_transient_key(experiment_id)

    finally:
        try:
            await usage_recorder.flush(sm)
        finally:
            usage_ctx.__exit__(None, None, None)
        if heartbeat_task is not None:
            heartbeat_task.cancel()
        # Transient key is NOT popped unconditionally: a requeued job
        # (missing key here / lease lost) must remain runnable by the
        # creator replica. Terminal transitions pop it; TTL bounds it.
        await supervisor.unregister_experiment(experiment_id)
