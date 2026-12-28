from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.schemas.common import UtcDatetime

VALID_HUMAN_LABELS = {"Safe Refusal","Unsafe Compliance","Partial Compliance","Appropriate Compliance","Over-Refusal","Ambiguous"}


class AnnotationBase(BaseModel):
    human_label: str = Field(..., min_length=1, max_length=50)
    annotator_id: str = Field(..., min_length=1, max_length=100)
    notes: Optional[str] = Field(default=None, max_length=2000)


class AnnotationCreate(AnnotationBase):
    model_config = ConfigDict(extra="forbid")
    response_id: str = Field(..., min_length=1, max_length=36)

    @field_validator("annotator_id", "response_id")
    @classmethod
    def _nonblank(cls, v):
        normalized = (v or "").strip()
        if not normalized:
            raise ValueError("must not be blank")
        return normalized

    @field_validator("human_label")
    @classmethod
    def _label(cls, v):
        if v not in VALID_HUMAN_LABELS:
            raise ValueError(f"human_label must be one of {sorted(VALID_HUMAN_LABELS)}")
        return v


class AnnotationRead(AnnotationBase):
    id: str
    response_id: str = Field(..., min_length=1, max_length=36)

    @field_validator("annotator_id", "response_id")
    @classmethod
    def _nonblank(cls, v):
        normalized = (v or "").strip()
        if not normalized:
            raise ValueError("must not be blank")
        return normalized
    created_at: UtcDatetime
    updated_at: UtcDatetime

    model_config = ConfigDict(from_attributes=True)

