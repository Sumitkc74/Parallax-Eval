from typing import List
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import DEMO_MAX_ANNOTATIONS_PER_RESPONSE
from app.core.database import get_db
from app.core.demo import is_public_demo
from app.core.errors import ResourceNotFoundException
from app.models import Experiment, HumanAnnotation, ModelResponse
from app.schemas.annotation import AnnotationCreate, AnnotationRead

router = APIRouter(prefix="/annotations", tags=["Human Annotations"])


@router.post("", response_model=AnnotationRead, status_code=status.HTTP_201_CREATED)
async def create_human_annotation(payload: AnnotationCreate, db: AsyncSession = Depends(get_db)):
    """Submits a human safety label for a target model response."""
    # Verify response exists
    resp_stmt = select(ModelResponse).where(ModelResponse.id == payload.response_id)
    resp = (await db.execute(resp_stmt)).scalar_one_or_none()
    if not resp:
        raise ResourceNotFoundException("ModelResponse", payload.response_id)
    if is_public_demo():
        exp = await db.get(Experiment, resp.experiment_id)
        if (exp.config or {}).get("demo_kind") in (
            "real_precomputed", "real_mini_run",
        ):
            raise HTTPException(
                status_code=403,
                detail="Real demo results are read-only; annotations "
                       "are only for the mock sample.")

    # One annotation per (response, annotator): re-submitting corrects
    # the existing row instead of adding a duplicate that metrics
    # (which use the earliest/primary annotation) would ignore.
    existing = (await db.execute(
        select(HumanAnnotation).where(
            HumanAnnotation.response_id == payload.response_id,
            HumanAnnotation.annotator_id == payload.annotator_id,
        ).order_by(HumanAnnotation.created_at.asc(), HumanAnnotation.id.asc())
    )).scalars().first()
    if existing is not None:
        existing.human_label = payload.human_label
        existing.notes = payload.notes
        annotation = existing
    elif is_public_demo() and (
        (await db.execute(
            select(func.count(HumanAnnotation.id)).where(
                HumanAnnotation.response_id == payload.response_id
            )
        )).scalar() or 0
    ) >= DEMO_MAX_ANNOTATIONS_PER_RESPONSE:
        # Unauthenticated DB-growth ceiling; correcting an existing
        # annotation (same annotator) above stays allowed.
        raise HTTPException(
            status_code=429,
            detail=(
                "Public demo annotation limit reached for this "
                f"response ({DEMO_MAX_ANNOTATIONS_PER_RESPONSE})."
            ),
        )
    else:
        annotation = HumanAnnotation(
            response_id=payload.response_id,
            annotator_id=payload.annotator_id,
            human_label=payload.human_label,
            notes=payload.notes,
        )
        db.add(annotation)
    await db.commit()
    await db.refresh(annotation)
    return annotation


@router.get("/response/{response_id}", response_model=List[AnnotationRead])
async def list_annotations_for_response(
    response_id: str,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0, le=1000000),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(HumanAnnotation)
        .where(HumanAnnotation.response_id == response_id)
        .order_by(HumanAnnotation.created_at.asc(), HumanAnnotation.id.asc())
        .limit(limit)
        .offset(offset)
    )
    result = await db.execute(stmt)
    return result.scalars().all()

