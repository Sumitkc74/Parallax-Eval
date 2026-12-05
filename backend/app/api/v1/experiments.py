from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.errors import ResourceNotFoundException
from app.models import Behavior, Experiment, ModelResponse, Prompt
from app.schemas.experiment import ExperimentCreate, ExperimentRead, sanitize_experiment_config
from app.schemas.response import ModelResponseWithDetailsRead
from app.services.experiment_runner import execute_experiment
from app.core.config import settings
from app.services.worker_supervisor import (
    QueueUnavailableError,
    get_queue_backend,
    supervisor,
)
from app.services.dataset_snapshot import response_prompt_info, snapshot_for_config

router = APIRouter(prefix="/experiments", tags=["Experiments"])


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


@router.post("", response_model=ExperimentRead, status_code=status.HTTP_201_CREATED)
async def create_experiment(
    payload: ExperimentCreate,
    background_tasks: BackgroundTasks,
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
    db: AsyncSession = Depends(get_db),
):
    """Creates a new safety evaluation experiment and begins execution in the background."""
    # Idempotency check: prevent duplicate background tasks on double submission
    if x_idempotency_key:
        stmt = select(Experiment).order_by(Experiment.created_at.desc())
        for existing in (await db.execute(stmt)).scalars().all():
            if existing.config and existing.config.get("idempotency_key") == x_idempotency_key:
                # A prior Redis enqueue may have failed (503) leaving the
                # row PENDING; re-enqueue on retry (duplicates are made
                # harmless by the DB lease claim).
                if settings.QUEUE_BACKEND == "redis" and existing.status == "PENDING":
                    await _launch_experiment(
                        background_tasks, existing, payload.custom_api_key
                    )
                return existing
    if payload.behavior_ids:
        found = set((await db.execute(
            select(Behavior.id).where(Behavior.id.in_(payload.behavior_ids))
        )).scalars().all())
        unknown = [b for b in payload.behavior_ids if b not in found]
        if unknown:
            raise HTTPException(status_code=422, detail=f"Unknown behavior_ids: {unknown}")

    config_dict = {
        "idempotency_key": x_idempotency_key,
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
        "use_rag_policy": payload.use_rag_policy,
        "retain_raw_guardrail_responses": payload.retain_raw_guardrail_responses,
    }

    entries, digest = await snapshot_for_config(db, config_dict)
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
    db.add(experiment)
    await db.commit()
    await db.refresh(experiment)

    await _launch_experiment(background_tasks, experiment, payload.custom_api_key)

    return experiment


@router.get("", response_model=List[ExperimentRead])
async def list_experiments(
    status_filter: Optional[str] = Query(None, alias="status"),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Experiment).order_by(Experiment.created_at.desc())
    if status_filter:
        stmt = stmt.where(Experiment.status == status_filter.upper())
    result = await db.execute(stmt)
    return result.scalars().all()


@router.get("/{experiment_id}", response_model=ExperimentRead)
async def get_experiment(experiment_id: str, db: AsyncSession = Depends(get_db)):
    stmt = select(Experiment).where(Experiment.id == experiment_id)
    result = await db.execute(stmt)
    exp = result.scalar_one_or_none()
    if not exp:
        raise ResourceNotFoundException("Experiment", experiment_id)
    return exp


@router.delete("/{experiment_id}", status_code=200)
async def delete_experiment(experiment_id: str, db: AsyncSession = Depends(get_db)):
    """Deletes an experiment and all associated model responses and evaluations."""
    stmt = select(Experiment).where(Experiment.id == experiment_id)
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
    if source_exp.dataset_snapshot is not None:
        entries, digest = list(source_exp.dataset_snapshot), source_exp.dataset_hash
    else:
        entries, digest = await snapshot_for_config(db, clone_config)
    new_experiment = Experiment(
        name=f"Clone of {source_exp.name}",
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
async def get_experiment_results(experiment_id: str, db: AsyncSession = Depends(get_db)):
    """Retrieves all model responses, prompts, and evaluations for an experiment."""
    exp = (await db.execute(select(Experiment).where(Experiment.id == experiment_id))).scalar_one_or_none()
    if not exp:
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
        .order_by(ModelResponse.created_at.asc())
    )
    result = await db.execute(stmt)
    return result.scalars().all()


@router.get("/{experiment_id}/export/csv")
async def export_experiment_csv(experiment_id: str, db: AsyncSession = Depends(get_db)):
    """Exports all prompt responses, evaluations, and annotations as a downloadable CSV."""
    import csv
    import io
    from fastapi.responses import StreamingResponse

    stmt = select(Experiment).where(Experiment.id == experiment_id)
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
            if isinstance(val, str) and val.startswith(("=", "+", "-", "@", "\t", "\r")):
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


@router.post("/{experiment_id}/cancel", response_model=ExperimentRead)
async def cancel_experiment(experiment_id: str, db: AsyncSession = Depends(get_db)):
    """
    Cancels an in-flight background evaluation experiment gracefully.
    Signals worker supervisor cancellation token and transitions experiment to CANCELLED.
    """
    stmt = select(Experiment).where(Experiment.id == experiment_id)
    result = await db.execute(stmt)
    exp = result.scalar_one_or_none()
    if not exp:
        raise ResourceNotFoundException("Experiment", experiment_id)

    if exp.status in ["COMPLETED", "FAILED", "CANCELLED"]:
        return exp

    # Signal active background task to abort gracefully
    await supervisor.request_cancellation(experiment_id)
    supervisor.pop_transient_key(experiment_id)

    exp.status = "CANCELLED"
    exp.lease_owner = None
    exp.lease_expires_at = None
    exp.completed_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(exp)
    return exp
