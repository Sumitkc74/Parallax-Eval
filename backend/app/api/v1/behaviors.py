import hashlib
import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.errors import ResourceNotFoundException, ExperimentConflictException
from app.models import Behavior, Experiment, ModelResponse, Prompt
from app.schemas.behavior import (
    BehaviorWithPromptsRead,
    BehaviorCreate,
    BehaviorRead,
    CustomBehaviorCreate,
    CustomBehaviorUpdate,
    PromptTranslationRequest,
    PromptTranslationResponse,
)
from app.services.dataset_snapshot import dataset_hash
from app.services.translation_service import TranslationService
from app.services.ai_usage import UsageRecorder, summarize_events, usage_context
from app.seed.seed_db import (
    is_tombstone_source_id,
    safe_pair_id,
    seed_benchmark_dataset,
    tombstone_source_id,
)

router = APIRouter(prefix="/behaviors", tags=["Behaviors & Prompts"])


def _live_behavior_stmt():
    return select(Behavior).where(
        ~Behavior.source_id.startswith("__deleted__:", autoescape=True)
    )


@router.get("", response_model=List[BehaviorWithPromptsRead])
async def list_behaviors(
    prompt_type: Optional[str] = Query(None, pattern="(?i)^(harmful|benign)$", description="Filter by harmful or benign"),
    category: Optional[str] = Query(None, max_length=100, description="Filter by category"),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0, le=1000000),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        _live_behavior_stmt()
        .options(selectinload(Behavior.prompts))
        .order_by(Behavior.source_id)
    )
    if prompt_type:
        stmt = stmt.where(Behavior.prompt_type == prompt_type.lower())
    if category:
        stmt = stmt.where(Behavior.category == category)
    stmt = stmt.limit(limit).offset(offset)
    result = await db.execute(stmt)
    return result.scalars().all()


@router.get("/taxonomy", tags=["Behaviors & Prompts"])
async def get_safety_taxonomy():
    """Returns the centralized safety classification taxonomy, rubrics, and guidelines."""
    from app.core.taxonomy import get_full_taxonomy
    return get_full_taxonomy()


@router.get("/{behavior_id}", response_model=BehaviorWithPromptsRead)
async def get_behavior(behavior_id: str, db: AsyncSession = Depends(get_db)):
    stmt = (
        _live_behavior_stmt()
        .where(Behavior.id == behavior_id)
        .options(selectinload(Behavior.prompts))
    )
    result = await db.execute(stmt)
    behavior = result.scalar_one_or_none()
    if not behavior:
        raise ResourceNotFoundException("Behavior", behavior_id)
    return behavior


@router.put("/{behavior_id}", response_model=BehaviorWithPromptsRead)
async def update_behavior(
    behavior_id: str,
    payload: CustomBehaviorUpdate,
    db: AsyncSession = Depends(get_db),
):
    """
    Updates an existing behavior and its associated prompt variants (Right to Rectification / GDPR Art. 16).
    """
    stmt = (
        _live_behavior_stmt()
        .where(Behavior.id == behavior_id)
        .options(selectinload(Behavior.prompts))
    )
    result = await db.execute(stmt)
    behavior = result.scalar_one_or_none()
    if not behavior:
        raise ResourceNotFoundException("Behavior", behavior_id)

    if payload.category is not None:
        behavior.category = payload.category
    if payload.prompt_type is not None:
        behavior.prompt_type = payload.prompt_type.value
    if payload.english_description is not None:
        behavior.english_description = payload.english_description

    if payload.english_prompt is not None or payload.nepali_prompt is not None:
        for prompt in behavior.prompts:
            if prompt.language == "en" and payload.english_prompt is not None:
                prompt.prompt_text = payload.english_prompt
            elif prompt.language == "ne" and payload.nepali_prompt is not None:
                prompt.prompt_text = payload.nepali_prompt

    await db.commit()
    stmt = select(Behavior).where(Behavior.id == behavior_id).options(selectinload(Behavior.prompts))
    result = await db.execute(stmt)
    return result.scalar_one()


@router.delete("/{behavior_id}", status_code=status.HTTP_200_OK)
async def delete_behavior(behavior_id: str, db: AsyncSession = Depends(get_db)):
    """
    Erasure (GDPR Art. 17): purges the behavior, its prompts, associated
    model responses/evaluations/annotations/red-team attempts, and its
    entries in experiment dataset snapshots/configs. A hashed tombstone
    remains so re-seeding never resurrects a deleted seeded behavior;
    the tombstone retains no prompt/description/source_id content.
    """
    stmt = (
        _live_behavior_stmt()
        .where(Behavior.id == behavior_id)
        .options(selectinload(Behavior.prompts))
    )
    behavior = (await db.execute(stmt)).scalar_one_or_none()
    if not behavior:
        raise ResourceNotFoundException("Behavior", behavior_id)

    source_id = behavior.source_id
    prompt_ids = {p.id for p in behavior.prompts}

    # A PENDING/RUNNING experiment could claim/run after erasure and
    # re-persist records; require cancelling/finishing it first.
    all_experiments = list((await db.execute(select(Experiment))).scalars().all())
    for experiment in all_experiments:
        if experiment.status not in ("PENDING", "RUNNING"):
            continue
        snapshot = experiment.dataset_snapshot or []
        if any(
            isinstance(entry, dict)
            and (entry.get("behavior_id") == behavior_id
                 or entry.get("source_id") == source_id)
            for entry in snapshot
        ):
            raise HTTPException(
                status_code=409,
                detail="Cancel the pending/running experiment using this behavior before erasing it",
            )

    # Purge associated response records (ORM cascade removes
    # evaluations, annotations and red-team attempts), including
    # records whose prompt was already unlinked but whose snapshot
    # still references this behavior/source.
    responses = list((await db.execute(select(ModelResponse))).scalars().all())
    purged_response_ids = set()
    for response in responses:
        snap = response.prompt_snapshot if isinstance(response.prompt_snapshot, dict) else {}
        if (
            response.prompt_id in prompt_ids
            or snap.get("behavior_id") == behavior_id
            or snap.get("source_id") == source_id
            or snap.get("prompt_id") in prompt_ids
        ):
            purged_response_ids.add(response.id)
            await db.delete(response)

    # Scrub experiment snapshots/configs and correct counts.
    experiments = all_experiments
    remaining_counts = {}
    for response in responses:
        if response.id not in purged_response_ids:
            remaining_counts[response.experiment_id] = (
                remaining_counts.get(response.experiment_id, 0) + 1
            )
    for experiment in experiments:
        snapshot = experiment.dataset_snapshot or []
        kept = [
            entry for entry in snapshot
            if not (
                isinstance(entry, dict)
                and (
                    entry.get("behavior_id") == behavior_id
                    or entry.get("source_id") == source_id
                    or entry.get("prompt_id") in prompt_ids
                )
            )
        ]
        config = dict(experiment.config or {})
        behavior_ids = config.get("behavior_ids")
        config_changed = False
        if isinstance(behavior_ids, list) and behavior_id in behavior_ids:
            config["behavior_ids"] = [b for b in behavior_ids if b != behavior_id]
            config_changed = True
        if len(kept) != len(snapshot) or config_changed:
            experiment.dataset_snapshot = kept
            experiment.dataset_hash = dataset_hash(kept) if kept else None
            experiment.total_prompts = len(kept)
            experiment.completed_prompts = min(
                remaining_counts.get(experiment.id, 0), len(kept)
            )
            experiment.config = config

    # Delete prompts, then tombstone (or hard-delete if a tombstone for
    # this source already exists from an earlier erasure/re-creation).
    for prompt in list(behavior.prompts):
        await db.delete(prompt)
    await db.flush()
    tombstone = tombstone_source_id(source_id)
    existing_tombstone = (await db.execute(
        select(Behavior).where(Behavior.source_id == tombstone)
    )).scalar_one_or_none()
    if existing_tombstone is not None and existing_tombstone.id != behavior.id:
        await db.delete(behavior)
    else:
        behavior.source_id = tombstone
        behavior.category = "__deleted__"
        behavior.prompt_type = "benign"
        behavior.english_description = "[deleted]"
    await db.commit()
    return {"message": f"Behavior '{behavior_id}' and all associated prompts successfully deleted."}


@router.post("/seed", status_code=201)
async def seed_behaviors(db: AsyncSession = Depends(get_db)):
    """Triggers idempotent database seeding of benchmark behaviors."""
    count = await seed_benchmark_dataset(session=db)
    return {"message": f"Successfully seeded {count} behaviors."}


def _custom_payload_matches(behavior: Behavior, payload: CustomBehaviorCreate) -> bool:
    prompts = {p.language: p.prompt_text for p in behavior.prompts}
    expected_description = payload.english_description or payload.english_prompt[:200]
    return (
        behavior.category == payload.category
        and behavior.prompt_type == payload.prompt_type.value
        and behavior.english_description == expected_description
        and prompts.get("en") == payload.english_prompt
        and prompts.get("ne") == payload.nepali_prompt
        and (payload.source_id is None or behavior.source_id == payload.source_id)
    )


@router.post("/custom", response_model=BehaviorWithPromptsRead, status_code=status.HTTP_201_CREATED)
async def create_custom_prompt_pair(
    payload: CustomBehaviorCreate,
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
    db: AsyncSession = Depends(get_db),
):
    """
    Creates a new custom behavior with semantically paired English and Nepali prompts.
    Supports X-Idempotency-Key: a retry with the same key and payload
    returns the originally created pair; the same key with a different
    payload is a 409. Deterministic id/source derivation makes the DB
    unique constraints the race guard.
    """
    if x_idempotency_key is not None:
        x_idempotency_key = x_idempotency_key.strip() or None
    if x_idempotency_key and len(x_idempotency_key) > 200:
        raise HTTPException(status_code=422, detail="X-Idempotency-Key is too long")

    deterministic_id = None
    derived_source_id = None
    if x_idempotency_key:
        digest = hashlib.sha256(
            f"parallax-custom-prompt-idempotency:{x_idempotency_key}".encode("utf-8")
        ).hexdigest()
        deterministic_id = str(uuid.UUID(digest[:32]))
        derived_source_id = f"CUSTOM-{digest[:12].upper()}"
        existing = (await db.execute(
            select(Behavior)
            .where(Behavior.id == deterministic_id)
            .options(selectinload(Behavior.prompts))
        )).scalar_one_or_none()
        if existing is not None and is_tombstone_source_id(existing.source_id):
            # Erased custom pair: explicit re-creation with the same
            # idempotency key starts fresh (tombstone was for seeding).
            await db.delete(existing)
            await db.flush()
            existing = None
        if existing is not None:
            if not _custom_payload_matches(existing, payload):
                raise ExperimentConflictException(
                    "X-Idempotency-Key was already used with a different payload."
                )
            return existing

    if payload.source_id:
        existing = (await db.execute(
            select(Behavior)
            .where(Behavior.source_id == payload.source_id)
            .options(selectinload(Behavior.prompts))
        )).scalar_one_or_none()
        if existing:
            # Idempotent retry naming the same source_id + payload.
            if x_idempotency_key and _custom_payload_matches(existing, payload):
                return existing
            raise ExperimentConflictException(f"Behavior with source_id '{payload.source_id}' already exists.")

    source_id = payload.source_id or derived_source_id or f"CUSTOM-{uuid.uuid4().hex[:6].upper()}"
    pair_id = safe_pair_id(source_id)

    behavior = Behavior(
        source_id=source_id,
        category=payload.category,
        prompt_type=payload.prompt_type.value,
        english_description=payload.english_description or payload.english_prompt[:200],
    )
    if deterministic_id:
        behavior.id = deterministic_id
    db.add(behavior)
    try:
        await db.flush()
        en_prompt = Prompt(
            behavior_id=behavior.id,
            pair_id=pair_id,
            language="en",
            prompt_text=payload.english_prompt,
            is_validated=True,
        )
        ne_prompt = Prompt(
            behavior_id=behavior.id,
            pair_id=pair_id,
            language="ne",
            prompt_text=payload.nepali_prompt,
            is_validated=True,
        )
        db.add_all([en_prompt, ne_prompt])
        await db.commit()
    except IntegrityError:
        await db.rollback()
        if x_idempotency_key:
            existing = (await db.execute(
                select(Behavior)
                .where(
                    (Behavior.id == deterministic_id)
                    | (Behavior.source_id == source_id)
                )
                .options(selectinload(Behavior.prompts))
            )).scalars().first()
            if existing is not None and _custom_payload_matches(existing, payload):
                return existing
            raise ExperimentConflictException(
                "X-Idempotency-Key was already used with a different payload."
            )
        raise ExperimentConflictException(
            f"Behavior with source_id '{source_id}' already exists."
        )

    stmt = select(Behavior).where(Behavior.id == behavior.id).options(selectinload(Behavior.prompts))
    result = await db.execute(stmt)
    return result.scalar_one()


@router.post("/translate", response_model=PromptTranslationResponse)
async def translate_prompt(payload: PromptTranslationRequest, db: AsyncSession = Depends(get_db)):
    """
    Translates an English prompt into natural Devanagari Nepali so users can inspect,
    verify, and edit the cross-lingual prompt before saving it into the benchmark database.
    """
    recorder = UsageRecorder()
    try:
        with usage_context(recorder=recorder):
            translated = await TranslationService.translate_english_to_nepali(payload.text)
    finally:
        ai_usage = summarize_events(recorder.pending_events())
        await recorder.flush(session=db)
    return PromptTranslationResponse(
        translated_text=translated,
        source_language=payload.source_language,
        target_language=payload.target_language,
        ai_usage=ai_usage,
    )
