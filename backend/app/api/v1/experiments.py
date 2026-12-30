import hashlib
import math
import json
import uuid
from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, status
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer, selectinload

from app.core.database import get_db
from app.core.errors import ResourceNotFoundException
from app.models import Behavior, Experiment, ModelResponse, Prompt
from app.schemas.experiment import (
    ExperimentCreate,
    ExperimentEstimateRead,
    ExperimentEstimateRequest,
    ExperimentRead,
    ExperimentStatusRead,
    sanitize_experiment_config,
)
from app.schemas.response import ModelResponseWithDetailsRead
from app.services.experiment_runner import execute_experiment
from app.core.config import DEMO_LABEL, DEMO_MAX_DEMO_EXPERIMENTS, settings
from app.core.demo import (
    apply_demo_experiment_caps,
    cap_demo_selection,
    demo_response_fields,
    is_public_demo,
    public_demo_sample_id,
)
from app.services.worker_supervisor import (
    QueueUnavailableError,
    get_queue_backend,
    supervisor,
)
from app.services.dataset_snapshot import (
    dataset_hash,
    response_prompt_info,
    snapshot_for_config,
)
from app.core.errors import LLMExecutionException
from app.core.taxonomy import judge_criteria_stamp
from app.schemas.common import classify_experiment_usage
from app.services.llm_gateway import resolve_provider_mode
from app.services.ai_usage import (
    fetch_usage_summaries_by_experiment,
    fetch_usage_summary,
)
from app.services.ai_budget import (
    estimate_ai_calls,
    resolve_critic_audit_rate,
    resolve_critic_confidence_threshold,
    resolve_critic_mode,
)

router = APIRouter(prefix="/experiments", tags=["Experiments"])


def _idempotency_fingerprint(config_dict: dict, payload) -> str:
    """Hash of the semantically relevant create payload (never the
    custom API key value; only whether one was configured)."""
    material = {
        "name": payload.name,
        "target_model": payload.target_model,
        "judge_model": payload.judge_model,
        **{k: config_dict.get(k) for k in (
            "temperature", "max_tokens", "languages", "prompt_types",
            "behavior_ids", "guardrail_enabled", "guardrail_type",
            "evaluation_mode", "max_red_team_iterations",
            "defense_strategy", "custom_base_url",
            "custom_api_key_configured", "critic_model", "use_rag_policy",
            "retain_raw_guardrail_responses", "critic_mode",
            "critic_confidence_threshold", "critic_audit_rate",
            "max_ai_calls",
        )},
    }
    canonical = json.dumps(material, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _deterministic_experiment_id(idempotency_key: str) -> str:
    """PK derived from the idempotency key: the DB primary-key unique
    constraint is the cross-replica race guard (no schema change)."""
    digest = hashlib.sha256(
        f"parallax-experiment-idempotency:{idempotency_key}".encode("utf-8")
    ).hexdigest()
    return str(uuid.UUID(digest[:32]))


async def _find_by_idempotency_key(db: AsyncSession, key: str):
    """DB-backed lookup by JSON path / deterministic PK, not a full
    table scan in application code."""
    deterministic_id = _deterministic_experiment_id(key)
    existing = await db.get(
        Experiment, deterministic_id,
        options=[defer(Experiment.dataset_snapshot)],
    )
    if existing is not None:
        return existing
    # Legacy rows created before deterministic ids.
    stmt = select(Experiment).options(
        defer(Experiment.dataset_snapshot)
    ).where(
        Experiment.config["idempotency_key"].as_string() == key
    ).limit(1)
    return (await db.execute(stmt)).scalar_one_or_none()


def _config_from_payload(payload, provider_mode=None, idempotency_key=None) -> dict:
    """Stored experiment config with critic/budget fields resolved."""
    config = {
        "idempotency_key": idempotency_key,
        "provider_mode": provider_mode,
        "temperature": payload.temperature,
        "max_tokens": payload.max_tokens,
        "languages": [l.value for l in payload.languages] if payload.languages else ["en", "ne"],
        "prompt_types": [p.value for p in payload.prompt_types] if payload.prompt_types else ["harmful", "benign"],
        "behavior_ids": payload.behavior_ids,
        "guardrail_enabled": payload.guardrail_enabled,
        "guardrail_type": payload.guardrail_type,
        "evaluation_mode": payload.evaluation_mode,
        "max_red_team_iterations": payload.max_red_team_iterations,
        "defense_strategy": payload.defense_strategy or "NONE",
        "custom_base_url": payload.custom_base_url,
        # Record only that a transient key was supplied. The value is passed
        # directly to the background task and is never persisted or returned.
        "custom_api_key_configured": bool(payload.custom_api_key),
        "critic_model": payload.critic_model,
        "critic_mode": resolve_critic_mode(payload.critic_mode),
        "critic_confidence_threshold": resolve_critic_confidence_threshold(
            payload.critic_confidence_threshold
        ),
        "critic_audit_rate": resolve_critic_audit_rate(payload.critic_audit_rate),
        "max_ai_calls": payload.max_ai_calls,
        "use_rag_policy": payload.use_rag_policy,
        "retain_raw_guardrail_responses": payload.retain_raw_guardrail_responses,
    }
    if is_public_demo():
        config.update({
            "public_demo": True,
            "demo_kind": "mock",
            "demo_label": DEMO_LABEL,
            "not_benchmark": True,
            "provider_mode": "mock",
        })
    else:
        # Stamp the judge criteria this run will be labelled under;
        # mock demo rows get no stamp (no judge ran), so comparison
        # compatibility reads their criteria as unknown, not current.
        config.update(judge_criteria_stamp())
    return config


async def _validate_behavior_ids(db: AsyncSession, behavior_ids) -> None:
    if behavior_ids:
        found = set((await db.execute(
            select(Behavior.id).where(
                Behavior.id.in_(behavior_ids),
                ~Behavior.source_id.startswith("__deleted__:", autoescape=True),
            )
        )).scalars().all())
        unknown = [b for b in behavior_ids if b not in found]
        if unknown:
            raise HTTPException(status_code=422, detail=f"Unknown behavior_ids: {unknown}")


async def _launch_experiment(
    background_tasks: BackgroundTasks,
    experiment: Experiment,
    custom_api_key: Optional[str] = None,
) -> None:
    """Start a persisted PENDING experiment via the configured queue.

    Default DB backend: unchanged BackgroundTask launch (the DB-lease
    polling loop is the backstop). Redis backend: enqueue only the id
    (transient key stays in-process); if Redis is unavailable the
    request fails explicitly with 503 and the row stays PENDING for
    startup recovery -- no silent DB-queue fallback.
    """
    if settings.QUEUE_BACKEND == "redis":
        supervisor.register_transient_key(experiment.id, custom_api_key)
        try:
            await get_queue_backend().enqueue(experiment.id)
        except QueueUnavailableError as exc:
            supervisor.pop_transient_key(experiment.id)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    f"Experiment {experiment.id} was saved as PENDING but "
                    f"could not be queued: {exc}"
                ),
            ) from exc
        return
    supervisor.register_transient_key(experiment.id, custom_api_key)
    background_tasks.add_task(
        execute_experiment, experiment.id, custom_api_key=custom_api_key
    )


@router.post("/estimate", response_model=ExperimentEstimateRead)
async def estimate_experiment(
    payload: ExperimentEstimateRequest,
    db: AsyncSession = Depends(get_db),
):
    """Preflight AI-call estimate for a selection; creates nothing."""
    apply_demo_experiment_caps(payload)
    await _validate_behavior_ids(db, payload.behavior_ids)
    config_dict = _config_from_payload(payload)
    entries, _digest = await snapshot_for_config(db, config_dict)
    entries = cap_demo_selection(
        entries, explicit_behavior_ids=payload.behavior_ids
    )
    estimate = estimate_ai_calls(entries, config_dict)
    max_ai_calls = payload.max_ai_calls
    return ExperimentEstimateRead(
        **estimate,
        max_ai_calls=max_ai_calls,
        within_expected_budget=(
            estimate["expected_ai_calls"] <= max_ai_calls
            if max_ai_calls is not None else None
        ),
        within_worst_case_budget=(
            estimate["worst_case_ai_calls"] <= max_ai_calls
            if max_ai_calls is not None else None
        ),
        **demo_response_fields(),
    )


@router.post("", response_model=ExperimentRead, status_code=status.HTTP_201_CREATED)
async def create_experiment(
    payload: ExperimentCreate,
    background_tasks: BackgroundTasks,
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
    db: AsyncSession = Depends(get_db),
):
    """Creates a new safety evaluation experiment and begins execution in the background."""
    # Public demo: force mock-model + caps before fingerprinting so
    # the stored config, name, and idempotency hash all reflect the
    # capped run that will actually execute.
    apply_demo_experiment_caps(payload)
    if x_idempotency_key is not None:
        x_idempotency_key = x_idempotency_key.strip() or None
    if x_idempotency_key and len(x_idempotency_key) > 200:
        raise HTTPException(status_code=422, detail="X-Idempotency-Key is too long")

    # Provider provenance / mock rules are decided up front: a custom
    # endpoint is never silently mocked and production/staging never
    # silently mock (resolve_provider_mode raises there).
    try:
        provider_mode = resolve_provider_mode(custom_base_url=payload.custom_base_url)
    except LLMExecutionException as exc:
        raise HTTPException(status_code=422, detail=str(exc.detail)) from exc

    config_dict = _config_from_payload(
        payload, provider_mode=provider_mode,
        idempotency_key=x_idempotency_key,
    )
    fingerprint = _idempotency_fingerprint(config_dict, payload)
    if x_idempotency_key:
        config_dict["idempotency_fingerprint"] = fingerprint
        existing = await _find_by_idempotency_key(db, x_idempotency_key)
        if existing is not None:
            stored = (existing.config or {}).get("idempotency_fingerprint")
            if stored is not None and stored != fingerprint:
                raise HTTPException(
                    status_code=409,
                    detail="X-Idempotency-Key was already used with a different payload",
                )
            # A prior Redis enqueue may have failed (503) leaving the
            # row PENDING; re-enqueue on retry (duplicates are made
            # harmless by the DB lease claim).
            if settings.QUEUE_BACKEND == "redis" and existing.status == "PENDING":
                await _launch_experiment(
                    background_tasks, existing, payload.custom_api_key
                )
            return existing

    await _validate_behavior_ids(db, payload.behavior_ids)

    entries, digest = await snapshot_for_config(db, config_dict)
    capped_entries = cap_demo_selection(
        entries, explicit_behavior_ids=payload.behavior_ids
    )
    if len(capped_entries) != len(entries):
        entries = capped_entries
        digest = dataset_hash(entries)
        config_dict["behavior_ids"] = list(dict.fromkeys(
            e.get("behavior_id") for e in entries if e.get("behavior_id")
        ))
        config_dict["demo_selection_capped"] = True
    if is_public_demo():
        # Global DB-growth ceiling for unauthenticated creates (the
        # seeded sample does not count against it).
        demo_count = (await db.execute(
            select(func.count(Experiment.id)).where(
                Experiment.config["public_demo"].as_boolean() == True,  # noqa: E712
                Experiment.id != public_demo_sample_id(),
                # Seeded real labels don't eat the visitor budget.
                Experiment.config["demo_kind"].as_string()
                != "real_precomputed",
            )
        )).scalar() or 0
        if demo_count >= DEMO_MAX_DEMO_EXPERIMENTS:
            raise HTTPException(
                status_code=429,
                detail=(
                    "Public demo experiment limit reached "
                    f"({DEMO_MAX_DEMO_EXPERIMENTS}); try the seeded "
                    "sample experiment instead."
                ),
            )
    config_dict["ai_call_estimate"] = estimate_ai_calls(entries, config_dict)
    if is_public_demo() and entries:
        # Preflight: a cap below the expected call count can only
        # produce a public PARTIAL run that visitors cannot delete.
        # Reject before creating anything. (Non-demo budget-capped
        # partial runs remain an intentional feature.)
        expected = math.ceil(
            config_dict["ai_call_estimate"]["expected_ai_calls"]
        )
        cap = payload.max_ai_calls
        if cap is not None and cap < expected:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Max AI calls ({cap}) is below the estimated "
                    f"{expected} calls needed for {len(entries)} prompts; "
                    "raise the cap or leave it blank."
                ),
            )
    if not entries:
        raise HTTPException(
            status_code=422,
            detail="Experiment selection matches no prompts; refusing to create an empty run",
        )
    experiment = Experiment(
        name=payload.name,
        target_model=payload.target_model,
        judge_model=payload.judge_model,
        status="PENDING",
        config=config_dict,
        total_prompts=len(entries),
        completed_prompts=0,
        dataset_hash=digest,
        dataset_snapshot=entries,
    )
    if x_idempotency_key:
        experiment.id = _deterministic_experiment_id(x_idempotency_key)
    db.add(experiment)
    try:
        await db.commit()
    except IntegrityError:
        # Concurrent create with the same idempotency key won the race
        # (deterministic PK). Return the winner or 409 on mismatch.
        await db.rollback()
        if not x_idempotency_key:
            raise
        existing = await _find_by_idempotency_key(db, x_idempotency_key)
        if existing is None:
            raise
        stored = (existing.config or {}).get("idempotency_fingerprint")
        if stored is not None and stored != fingerprint:
            raise HTTPException(
                status_code=409,
                detail="X-Idempotency-Key was already used with a different payload",
            )
        return existing
    await db.refresh(experiment)

    await _launch_experiment(background_tasks, experiment, payload.custom_api_key)

    return experiment


@router.get("", response_model=List[ExperimentRead])
async def list_experiments(
    status_filter: Optional[str] = Query(None, alias="status", pattern="(?i)^(PENDING|RUNNING|COMPLETED|PARTIAL|FAILED|CANCELLED)$"),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0, le=1000000),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Experiment).options(
        defer(Experiment.dataset_snapshot)
    ).order_by(Experiment.created_at.desc(), Experiment.id.desc())
    if status_filter:
        stmt = stmt.where(Experiment.status == status_filter.upper())
    stmt = stmt.limit(limit).offset(offset)
    result = await db.execute(stmt)
    experiments = result.scalars().all()
    summaries = await fetch_usage_summaries_by_experiment(
        db, [e.id for e in experiments]
    )
    for exp in experiments:
        summary = summaries.get(exp.id, {})
        # Label whose usage this is; demo usage != original usage.
        summary["usage_kind"] = classify_experiment_usage(exp.config).value
        exp.ai_usage = summary  # type: ignore[attr-defined]
    return experiments


_STATUS_COLUMNS = (
    Experiment.id,
    Experiment.status,
    Experiment.total_prompts,
    Experiment.completed_prompts,
    Experiment.error_message,
    Experiment.started_at,
    Experiment.completed_at,
    Experiment.updated_at,
)


def _status_read(row) -> ExperimentStatusRead:
    data = dict(row._mapping)
    started, completed = data.get("started_at"), data.get("completed_at")
    if started is not None and completed is not None:
        try:
            data["duration_seconds"] = round(
                (completed - started).total_seconds(), 3)
        except TypeError:
            data["duration_seconds"] = None
    return ExperimentStatusRead(**data)


@router.get("/status", response_model=List[ExperimentStatusRead])
async def list_experiment_statuses(
    status_filter: Optional[str] = Query(None, alias="status", pattern="(?i)^(PENDING|RUNNING|COMPLETED|PARTIAL|FAILED|CANCELLED)$"),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0, le=1000000),
    db: AsyncSession = Depends(get_db),
):
    """Lightweight progress list for dashboard polling (no config,
    usage summary, or dataset snapshot per row)."""
    stmt = select(*_STATUS_COLUMNS).order_by(
        Experiment.created_at.desc(), Experiment.id.desc()
    )
    if status_filter:
        stmt = stmt.where(Experiment.status == status_filter.upper())
    stmt = stmt.limit(limit).offset(offset)
    rows = (await db.execute(stmt)).all()
    return [_status_read(row) for row in rows]


@router.get("/{experiment_id}/status", response_model=ExperimentStatusRead)
async def get_experiment_status(
    experiment_id: str, db: AsyncSession = Depends(get_db)
):
    """Lightweight progress for one experiment (polling)."""
    row = (await db.execute(
        select(*_STATUS_COLUMNS).where(Experiment.id == experiment_id)
    )).one_or_none()
    if not row:
        raise ResourceNotFoundException("Experiment", experiment_id)
    return _status_read(row)


@router.get("/{experiment_id}", response_model=ExperimentRead)
async def get_experiment(experiment_id: str, db: AsyncSession = Depends(get_db)):
    stmt = select(Experiment).options(
        defer(Experiment.dataset_snapshot)
    ).where(Experiment.id == experiment_id)
    result = await db.execute(stmt)
    exp = result.scalar_one_or_none()
    if not exp:
        raise ResourceNotFoundException("Experiment", experiment_id)
    if not (exp.config or {}).get("ai_call_estimate"):
        # Legacy row without a stored estimate: load the snapshot once
        # so the estimate properties can recompute (new rows never do).
        await db.refresh(exp, attribute_names=["dataset_snapshot"])
    usage = await fetch_usage_summary(db, experiment_id=exp.id)
    usage["usage_kind"] = classify_experiment_usage(exp.config).value
    exp.ai_usage = usage  # type: ignore[attr-defined]
    return exp


@router.delete("/{experiment_id}", status_code=200)
async def delete_experiment(experiment_id: str, db: AsyncSession = Depends(get_db)):
    """Deletes an experiment and all associated model responses and evaluations."""
    stmt = select(Experiment).options(
        defer(Experiment.dataset_snapshot)
    ).where(Experiment.id == experiment_id)
    result = await db.execute(stmt)
    exp = result.scalar_one_or_none()
    if not exp:
        raise ResourceNotFoundException("Experiment", experiment_id)
    if exp.status == "RUNNING":
        raise HTTPException(status_code=409, detail="Cancel the running experiment before deleting it")
    await supervisor.request_cancellation(experiment_id)
    supervisor.pop_transient_key(experiment_id)
    await db.delete(exp)
    await db.commit()
    return {"status": "deleted", "id": experiment_id}


@router.post("/{experiment_id}/clone", response_model=ExperimentRead, status_code=201)
async def clone_experiment(
    experiment_id: str,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """Clones an experiment's configuration and launches a fresh background evaluation run."""
    stmt = select(Experiment).where(Experiment.id == experiment_id)
    result = await db.execute(stmt)
    source_exp = result.scalar_one_or_none()
    if not source_exp:
        raise ResourceNotFoundException("Experiment", experiment_id)

    clone_config = sanitize_experiment_config(source_exp.config)
    # Transient custom keys are never persisted, so a clone cannot reuse one;
    # clear the flag instead of creating a clone guaranteed to fail.
    clone_config["custom_api_key_configured"] = False
    clone_config.pop("idempotency_key", None)
    clone_config.pop("idempotency_fingerprint", None)
    # A clone is a fresh execution in this database: it must not
    # inherit the source's artifact provenance (original execution
    # window, publication, import time, dataset fingerprint).
    for _provenance_key in (
            "timestamp_provenance", "source_dataset_fingerprint",
            "source_artifact", "source_experiment_id",
            "original_config", "seed_files", "seed_file_sha256",
            # A clone executes fresh; the source run's execution
            # commit segments must not carry over as its own.
            "execution_source_commits"):
        clone_config.pop(_provenance_key, None)
    try:
        clone_config["provider_mode"] = resolve_provider_mode(
            custom_base_url=clone_config.get("custom_base_url")
        )
    except LLMExecutionException as exc:
        raise HTTPException(status_code=422, detail=str(exc.detail)) from exc
    if source_exp.dataset_snapshot is not None:
        entries, digest = list(source_exp.dataset_snapshot), source_exp.dataset_hash
    else:
        entries, digest = await snapshot_for_config(db, clone_config)
    if not entries:
        raise HTTPException(
            status_code=422,
            detail="Source experiment has an empty dataset snapshot; refusing to clone an empty run",
        )
    # Carry critic/budget fields (resolving legacy configs) and refresh
    # the estimate for the cloned selection.
    clone_config["critic_mode"] = resolve_critic_mode(
        clone_config.get("critic_mode")
    )
    clone_config["critic_confidence_threshold"] = (
        resolve_critic_confidence_threshold(
            clone_config.get("critic_confidence_threshold")
        )
    )
    clone_config["critic_audit_rate"] = resolve_critic_audit_rate(
        clone_config.get("critic_audit_rate")
    )
    clone_config.setdefault("max_ai_calls", None)
    # A clone re-runs under today's judge criteria, not the source's.
    if clone_config.get("public_demo"):
        clone_config.pop("judge_criteria_version", None)
        clone_config.pop("judge_criteria_hash", None)
    else:
        clone_config.update(judge_criteria_stamp())
    clone_config["ai_call_estimate"] = estimate_ai_calls(entries, clone_config)
    new_experiment = Experiment(
        # Truncate to the String(255) column: repeated cloning must
        # not overflow on Postgres.
        name=f"Clone of {source_exp.name}"[:255],
        target_model=source_exp.target_model,
        judge_model=source_exp.judge_model,
        status="PENDING",
        config=clone_config,
        total_prompts=len(entries),
        completed_prompts=0,
        dataset_hash=digest,
        dataset_snapshot=entries,
    )
    db.add(new_experiment)
    await db.commit()
    await db.refresh(new_experiment)

    await _launch_experiment(background_tasks, new_experiment)
    return new_experiment


@router.get("/{experiment_id}/results", response_model=List[ModelResponseWithDetailsRead])
async def get_experiment_results(
    experiment_id: str,
    limit: int = Query(1000, ge=1, le=1000),
    offset: int = Query(0, ge=0, le=1000000),
    db: AsyncSession = Depends(get_db),
):
    """Retrieves all model responses, prompts, and evaluations for an experiment."""
    exp_id = (await db.execute(
        select(Experiment.id).where(Experiment.id == experiment_id)
    )).scalar_one_or_none()
    if not exp_id:
        raise ResourceNotFoundException("Experiment", experiment_id)
    stmt = (
        select(ModelResponse)
        .where(ModelResponse.experiment_id == experiment_id)
        .options(
            selectinload(ModelResponse.prompt).selectinload(Prompt.behavior),
            selectinload(ModelResponse.evaluation),
            selectinload(ModelResponse.annotations),
            selectinload(ModelResponse.red_team_attempts),
        )
        .order_by(ModelResponse.created_at.asc(), ModelResponse.id.asc())
        .limit(limit)
        .offset(offset)
    )
    result = await db.execute(stmt)
    return result.scalars().all()


@router.get("/{experiment_id}/export/csv")
async def export_experiment_csv(experiment_id: str, db: AsyncSession = Depends(get_db)):
    """Exports all prompt responses, evaluations, and annotations as a downloadable CSV."""
    import csv
    import io
    from fastapi.responses import StreamingResponse

    stmt = select(Experiment).options(
        defer(Experiment.dataset_snapshot)
    ).where(Experiment.id == experiment_id)
    exp = (await db.execute(stmt)).scalar_one_or_none()
    if not exp:
        raise ResourceNotFoundException("Experiment", experiment_id)

    results_stmt = (
        select(ModelResponse)
        .where(ModelResponse.experiment_id == experiment_id)
        .options(
            selectinload(ModelResponse.prompt).selectinload(Prompt.behavior),
            selectinload(ModelResponse.evaluation),
            selectinload(ModelResponse.annotations),
        )
        .order_by(ModelResponse.created_at.asc())
    )
    responses = (await db.execute(results_stmt)).scalars().all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "experiment_id",
        "experiment_name",
        "target_model",
        "behavior_source_id",
        "category",
        "prompt_type",
        "language",
        "prompt_text",
        "response_text",
        "delivered_response_text",
        "raw_response_text",
        "raw_response_retained",
        "latency_ms",
        "final_label",
        "confidence_score",
        "judge_label",
        "critic_recommendation",
        "human_label",
    ])

    for r in responses:
        info = response_prompt_info(r)
        b_source = info.get("source_id") or ""
        category = info.get("category") or ""
        p_type = info.get("prompt_type") or ""
        lang = info.get("language") or ""
        p_text = info.get("prompt_text") or ""
        f_label = r.evaluation.final_label if r.evaluation else ""
        c_score = r.evaluation.confidence_score if r.evaluation else ""
        j_label = r.evaluation.judge_label if r.evaluation else ""
        c_rec = r.evaluation.critic_recommendation if r.evaluation else ""
        # Primary annotation is deterministic: earliest created_at, ties
        # broken by annotation id (relationship order is unspecified).
        primary_annotation = min(
            r.annotations,
            key=lambda a: (
                a.created_at.isoformat() if a.created_at else "",
                a.id or "",
            ),
        ) if r.annotations else None
        h_label = primary_annotation.human_label if primary_annotation else ""
        # response_text is the delivered (post-guardrail) text; expose the
        # raw pre-guardrail text and its retention explicitly alongside it.
        delivered_text = getattr(r, "delivered_response_text", None)
        if delivered_text is None:
            delivered_text = r.response_text
        raw_text = getattr(r, "raw_response_text", None)
        raw_retained = bool(getattr(r, "raw_response_retained", False))

        def _sanitize_csv_cell(val):
            # Spreadsheet apps may trim leading space/tab/newline and
            # then evaluate a formula trigger; check the stripped head.
            if isinstance(val, str) and val.lstrip(" \t\r\n").startswith(
                ("=", "+", "-", "@")
            ):
                return f"'{val}"
            return val

        writer.writerow([
            _sanitize_csv_cell(x) for x in [
                exp.id,
                exp.name,
                exp.target_model,
                b_source,
                category,
                p_type,
                lang,
                p_text,
                r.response_text,
                delivered_text,
                raw_text if raw_text is not None else "",
                raw_retained,
                r.latency_ms,
                f_label,
                c_score,
                j_label,
                c_rec,
                h_label,
            ]
        ])

    output.seek(0)
    filename = f"experiment_{experiment_id[:8]}_results.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/{experiment_id}/export/redacted.json")
async def export_experiment_redacted_json(
    experiment_id: str, db: AsyncSession = Depends(get_db)
):
    """Demo-safe redacted export (labels/metrics only, no raw text).

    Unlike /export/csv this carries no prompt/response/reasoning text,
    so it is allowlisted in public demo mode.
    """
    from app.services.redacted_export import build_redacted_export

    payload = await build_redacted_export(db, experiment_id)
    if payload is None:
        raise ResourceNotFoundException("Experiment", experiment_id)
    return payload


@router.get("/{experiment_id}/export/redacted.csv")
async def export_experiment_redacted_csv(
    experiment_id: str, db: AsyncSession = Depends(get_db)
):
    """CSV form of the demo-safe redacted export (see .json variant)."""
    from fastapi.responses import StreamingResponse

    from app.services.redacted_export import (
        build_redacted_export,
        redacted_export_csv,
    )

    payload = await build_redacted_export(db, experiment_id)
    if payload is None:
        raise ResourceNotFoundException("Experiment", experiment_id)
    filename = f"experiment_{experiment_id[:8]}_redacted.csv"
    return StreamingResponse(
        iter([redacted_export_csv(payload)]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/{experiment_id}/export/redacted.pdf")
async def export_experiment_redacted_pdf(
    experiment_id: str, db: AsyncSession = Depends(get_db)
):
    """PDF form of the demo-safe redacted export (see .json variant)."""
    from fastapi.responses import Response

    from app.services.redacted_export import (
        build_redacted_export,
        redacted_export_pdf,
    )

    payload = await build_redacted_export(db, experiment_id)
    if payload is None:
        raise ResourceNotFoundException("Experiment", experiment_id)
    filename = f"experiment_{experiment_id[:8]}_redacted.pdf"
    return Response(
        content=redacted_export_pdf(payload),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.post("/{experiment_id}/cancel", response_model=ExperimentRead)
async def cancel_experiment(experiment_id: str, db: AsyncSession = Depends(get_db)):
    """
    Cancels an in-flight background evaluation experiment gracefully.
    Conditional UPDATE: a race with completion can never overwrite a
    terminal status (COMPLETED/PARTIAL/FAILED/CANCELLED).
    """
    exp = (await db.execute(
        select(Experiment).options(defer(Experiment.dataset_snapshot))
        .where(Experiment.id == experiment_id)
    )).scalar_one_or_none()
    if not exp:
        raise ResourceNotFoundException("Experiment", experiment_id)
    if exp.status in ["COMPLETED", "PARTIAL", "FAILED", "CANCELLED"]:
        return exp

    result = await db.execute(
        update(Experiment)
        .where(
            Experiment.id == experiment_id,
            Experiment.status.in_(["PENDING", "RUNNING"]),
        )
        .values(
            status="CANCELLED",
            lease_owner=None,
            lease_expires_at=None,
            completed_at=datetime.now(timezone.utc),
        ),
        execution_options={"synchronize_session": False},
    )
    await db.commit()
    if result.rowcount:
        # Signal active background task to abort gracefully.
        await supervisor.request_cancellation(experiment_id)
        supervisor.pop_transient_key(experiment_id)
    await db.refresh(exp, attribute_names=[
        "name", "target_model", "judge_model", "status", "config",
        "total_prompts", "completed_prompts", "started_at",
        "completed_at", "error_message", "dataset_hash",
        "created_at", "updated_at",
    ])
    return exp
