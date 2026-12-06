import hashlib
import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import bindparam, cast, func, literal_column, or_, select, text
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


# --- Erasure (DELETE /behaviors/{id}) query helpers -----------------------
# Erasure must not load every experiment/response into memory. Matching
# rows are selected with DB-side predicates and processed in keyset
# batches (ORDER BY id, id > last, LIMIT n):
#   * responses: prompt_id IN (...) uses ix_model_responses_prompt_id;
#     prompt_snapshot matches use JSONB containment on PostgreSQL (GIN
#     index, see the erasure-indexes migration) and json_extract
#     equality on SQLite (expression indexes from the same migration;
#     the JSON path must be a literal or SQLite cannot match the
#     expression index).
#   * experiments: dataset_snapshot/config matches use JSONB
#     containment + GIN on PostgreSQL; on SQLite json_each EXISTS
#     predicates return only matched rows (the active-experiment check
#     additionally narrows via ix_experiments_status). SQLite has no
#     containment index for the snapshot array, so that predicate is
#     evaluated by the DB over the experiments table only.
#   * other dialects fall back to a batched, column-limited keyset scan
#     filtered in Python with the exact pre-existing match semantics.
# JSON predicates are type-exact like the Python checks they replace:
# a numeric snapshot value never matches a string id, a non-object
# prompt_snapshot / non-array dataset_snapshot / non-array
# config.behavior_ids never matches.
_ERASURE_BATCH_SIZE = 500
# Bounds OR terms (PostgreSQL containment per prompt id) and IN-list
# bind variables (SQLite) when a behavior has very many prompts.
_ERASURE_PROMPT_ID_CHUNK = 200


def _chunks(values, size):
    return [values[i:i + size] for i in range(0, len(values), size)]


def _prompt_id_chunks(prompt_ids):
    return _chunks(sorted(prompt_ids), _ERASURE_PROMPT_ID_CHUNK) or [[]]


def _snapshot_entry_matches(entry, behavior_id, source_id, prompt_ids=None):
    return isinstance(entry, dict) and (
        entry.get("behavior_id") == behavior_id
        or entry.get("source_id") == source_id
        or (prompt_ids is not None and entry.get("prompt_id") in prompt_ids)
    )


def _response_matches(prompt_id, prompt_snapshot, behavior_id, source_id, prompt_ids):
    snap = prompt_snapshot if isinstance(prompt_snapshot, dict) else {}
    return (
        prompt_id in prompt_ids
        or snap.get("behavior_id") == behavior_id
        or snap.get("source_id") == source_id
        or snap.get("prompt_id") in prompt_ids
    )


def _experiment_matches(snapshot, config, behavior_id, source_id, prompt_ids):
    if any(
        _snapshot_entry_matches(entry, behavior_id, source_id, prompt_ids)
        for entry in (snapshot or [])
    ):
        return True
    behavior_ids = config.get("behavior_ids") if isinstance(config, dict) else None
    return isinstance(behavior_ids, list) and behavior_id in behavior_ids


def _response_condition(dialect, behavior_id, source_id, prompt_id_chunk, include_base):
    """DB predicate for one prompt-id chunk, or None for fallback dialects."""
    terms = []
    if prompt_id_chunk:
        terms.append(ModelResponse.prompt_id.in_(prompt_id_chunk))
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import JSONB

        snapshot = cast(ModelResponse.prompt_snapshot, JSONB)
        if include_base:
            terms.append(snapshot.contains({"behavior_id": behavior_id}))
            terms.append(snapshot.contains({"source_id": source_id}))
        terms.extend(
            snapshot.contains({"prompt_id": prompt_id})
            for prompt_id in prompt_id_chunk
        )
    elif dialect == "sqlite":
        if include_base:
            terms.append(
                func.json_extract(
                    ModelResponse.prompt_snapshot, literal_column("'$.behavior_id'")
                ) == behavior_id
            )
            terms.append(
                func.json_extract(
                    ModelResponse.prompt_snapshot, literal_column("'$.source_id'")
                ) == source_id
            )
        if prompt_id_chunk:
            terms.append(
                func.json_extract(
                    ModelResponse.prompt_snapshot, literal_column("'$.prompt_id'")
                ).in_(prompt_id_chunk)
            )
    else:
        return None
    return or_(*terms)


def _experiment_condition(
    dialect, behavior_id, source_id, prompt_id_chunk, include_base, include_config
):
    """DB predicate for one prompt-id chunk, or None for fallback dialects."""
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import JSONB

        snapshot = cast(Experiment.dataset_snapshot, JSONB)
        terms = []
        if include_base:
            terms.append(snapshot.contains([{"behavior_id": behavior_id}]))
            terms.append(snapshot.contains([{"source_id": source_id}]))
        terms.extend(
            snapshot.contains([{"prompt_id": prompt_id}])
            for prompt_id in prompt_id_chunk
        )
        if include_config:
            terms.append(
                cast(Experiment.config, JSONB).contains(
                    {"behavior_ids": [behavior_id]}
                )
            )
        return or_(*terms)
    if dialect == "sqlite":
        parts = []
        params = []
        if include_base:
            parts.append(
                "json_extract(je.value, '$.behavior_id') = :erasure_behavior_id"
            )
            parts.append(
                "json_extract(je.value, '$.source_id') = :erasure_source_id"
            )
            params.append(bindparam("erasure_behavior_id", value=behavior_id))
            params.append(bindparam("erasure_source_id", value=source_id))
        if prompt_id_chunk:
            parts.append(
                "json_extract(je.value, '$.prompt_id') IN :erasure_prompt_ids"
            )
            params.append(
                bindparam(
                    "erasure_prompt_ids", expanding=True, value=prompt_id_chunk
                )
            )
        terms = [
            text(
                "(json_type(experiments.dataset_snapshot) = 'array' AND EXISTS ("
                "SELECT 1 FROM json_each(experiments.dataset_snapshot) AS je "
                f"WHERE {' OR '.join(parts)}))"
            ).bindparams(*params)
        ]
        if include_config:
            terms.append(
                text(
                    "(json_type(experiments.config, '$.behavior_ids') = 'array' "
                    "AND EXISTS (SELECT 1 FROM "
                    "json_each(experiments.config, '$.behavior_ids') AS je "
                    "WHERE je.value = :erasure_config_behavior_id))"
                ).bindparams(
                    bindparam("erasure_config_behavior_id", value=behavior_id)
                )
            )
        return or_(*terms)
    return None


async def _active_experiment_uses_behavior(db, dialect, behavior_id, source_id):
    """True if a PENDING/RUNNING experiment snapshot references the behavior.

    Only behavior_id/source_id entries block erasure (a prompt_id-only
    entry does not), preserving the pre-existing check.
    """
    condition = _experiment_condition(
        dialect, behavior_id, source_id, [], include_base=True, include_config=False
    )
    if condition is not None:
        stmt = (
            select(Experiment.id)
            .where(Experiment.status.in_(("PENDING", "RUNNING")), condition)
            .limit(1)
        )
        return (await db.execute(stmt)).first() is not None
    last_id = None
    while True:
        stmt = (
            select(Experiment.id, Experiment.dataset_snapshot)
            .where(Experiment.status.in_(("PENDING", "RUNNING")))
            .order_by(Experiment.id)
            .limit(_ERASURE_BATCH_SIZE)
        )
        if last_id is not None:
            stmt = stmt.where(Experiment.id > last_id)
        rows = (await db.execute(stmt)).all()
        if not rows:
            return False
        last_id = rows[-1].id
        if any(
            _snapshot_entry_matches(entry, behavior_id, source_id)
            for row in rows
            for entry in (row.dataset_snapshot or [])
        ):
            return True
        if len(rows) < _ERASURE_BATCH_SIZE:
            return False


async def _delete_response_batch(db, responses):
    for response in responses:
        await db.delete(response)
    await db.flush()
    for response in responses:
        db.expunge(response)


async def _purge_matched_responses(db, dialect, behavior_id, source_id, prompt_ids):
    if _response_condition(dialect, behavior_id, source_id, [], True) is None:
        # Fallback dialect: batched column-limited scan, exact Python match.
        last_id = None
        while True:
            stmt = (
                select(
                    ModelResponse.id,
                    ModelResponse.prompt_id,
                    ModelResponse.prompt_snapshot,
                )
                .order_by(ModelResponse.id)
                .limit(_ERASURE_BATCH_SIZE)
            )
            if last_id is not None:
                stmt = stmt.where(ModelResponse.id > last_id)
            rows = (await db.execute(stmt)).all()
            if not rows:
                return
            last_id = rows[-1].id
            matched_ids = [
                row.id
                for row in rows
                if _response_matches(
                    row.prompt_id, row.prompt_snapshot,
                    behavior_id, source_id, prompt_ids,
                )
            ]
            for id_chunk in _chunks(matched_ids, _ERASURE_PROMPT_ID_CHUNK):
                responses = list(
                    (await db.execute(
                        select(ModelResponse).where(
                            ModelResponse.id.in_(id_chunk)
                        )
                    )).scalars().all()
                )
                await _delete_response_batch(db, responses)
            if len(rows) < _ERASURE_BATCH_SIZE:
                return
    for index, chunk in enumerate(_prompt_id_chunks(prompt_ids)):
        condition = _response_condition(
            dialect, behavior_id, source_id, chunk, include_base=index == 0
        )
        last_id = None
        while True:
            stmt = (
                select(ModelResponse)
                .where(condition)
                .order_by(ModelResponse.id)
                .limit(_ERASURE_BATCH_SIZE)
            )
            if last_id is not None:
                stmt = stmt.where(ModelResponse.id > last_id)
            responses = list((await db.execute(stmt)).scalars().all())
            if not responses:
                break
            last_id = responses[-1].id
            await _delete_response_batch(db, responses)
            if len(responses) < _ERASURE_BATCH_SIZE:
                break


def _scrub_experiment(experiment, behavior_id, source_id, prompt_ids, remaining_count):
    snapshot = experiment.dataset_snapshot or []
    kept = [
        entry for entry in snapshot
        if not _snapshot_entry_matches(entry, behavior_id, source_id, prompt_ids)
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
        experiment.completed_prompts = min(remaining_count, len(kept))
        experiment.config = config


async def _scrub_experiment_batch(db, experiments, behavior_id, source_id, prompt_ids):
    if not experiments:
        return
    # Remaining response counts for just this batch (indexed by
    # experiment_id); matched responses were already purged above.
    remaining_counts = {}
    experiment_ids = [experiment.id for experiment in experiments]
    for id_chunk in _chunks(experiment_ids, _ERASURE_PROMPT_ID_CHUNK):
        rows = (await db.execute(
            select(ModelResponse.experiment_id, func.count())
            .where(ModelResponse.experiment_id.in_(id_chunk))
            .group_by(ModelResponse.experiment_id)
        )).all()
        remaining_counts.update({row[0]: row[1] for row in rows})
    for experiment in experiments:
        _scrub_experiment(
            experiment, behavior_id, source_id, prompt_ids,
            remaining_counts.get(experiment.id, 0),
        )
    await db.flush()
    for experiment in experiments:
        db.expunge(experiment)


async def _scrub_matched_experiments(db, dialect, behavior_id, source_id, prompt_ids):
    if _experiment_condition(dialect, behavior_id, source_id, [], True, True) is None:
        # Fallback dialect: batched column-limited scan, exact Python match.
        last_id = None
        while True:
            stmt = (
                select(
                    Experiment.id, Experiment.dataset_snapshot, Experiment.config
                )
                .order_by(Experiment.id)
                .limit(_ERASURE_BATCH_SIZE)
            )
            if last_id is not None:
                stmt = stmt.where(Experiment.id > last_id)
            rows = (await db.execute(stmt)).all()
            if not rows:
                return
            last_id = rows[-1].id
            matched_ids = [
                row.id
                for row in rows
                if _experiment_matches(
                    row.dataset_snapshot, row.config,
                    behavior_id, source_id, prompt_ids,
                )
            ]
            for id_chunk in _chunks(matched_ids, _ERASURE_PROMPT_ID_CHUNK):
                experiments = list(
                    (await db.execute(
                        select(Experiment).where(Experiment.id.in_(id_chunk))
                    )).scalars().all()
                )
                await _scrub_experiment_batch(
                    db, experiments, behavior_id, source_id, prompt_ids
                )
            if len(rows) < _ERASURE_BATCH_SIZE:
                return
    for index, chunk in enumerate(_prompt_id_chunks(prompt_ids)):
        condition = _experiment_condition(
            dialect, behavior_id, source_id, chunk,
            include_base=index == 0, include_config=index == 0,
        )
        last_id = None
        while True:
            stmt = (
                select(Experiment)
                .where(condition)
                .order_by(Experiment.id)
                .limit(_ERASURE_BATCH_SIZE)
            )
            if last_id is not None:
                stmt = stmt.where(Experiment.id > last_id)
            experiments = list((await db.execute(stmt)).scalars().all())
            if not experiments:
                break
            last_id = experiments[-1].id
            await _scrub_experiment_batch(
                db, experiments, behavior_id, source_id, prompt_ids
            )
            if len(experiments) < _ERASURE_BATCH_SIZE:
                break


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

    bind = db.get_bind()
    dialect = bind.dialect.name if bind is not None else ""

    # A PENDING/RUNNING experiment could claim/run after erasure and
    # re-persist records; require cancelling/finishing it first.
    if await _active_experiment_uses_behavior(db, dialect, behavior_id, source_id):
        raise HTTPException(
            status_code=409,
            detail="Cancel the pending/running experiment using this behavior before erasing it",
        )

    # Purge associated response records (ORM cascade removes
    # evaluations, annotations and red-team attempts), including
    # records whose prompt was already unlinked but whose snapshot
    # still references this behavior/source. Only matched rows are
    # loaded, in batches; see the erasure query helpers above.
    await _purge_matched_responses(db, dialect, behavior_id, source_id, prompt_ids)

    # Scrub matched experiment snapshots/configs and correct counts.
    await _scrub_matched_experiments(db, dialect, behavior_id, source_id, prompt_ids)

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
