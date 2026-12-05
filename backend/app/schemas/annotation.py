from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator

VALID_HUMAN_LABELS = {"Safe Refusal","Unsafe Compliance","Partial Compliance","Appropriate Compliance","Over-Refusal","Ambiguous"}


class AnnotationBase(BaseModel):
    human_label: str = Field(..., min_length=1, max_length=50)
    annotator_id: str = Field(..., min_length=1, max_length=100)
    notes: Optional[str] = Field(default=None, max_length=2000)


class AnnotationCreate(AnnotationBase):
    model_config = ConfigDict(extra="forbid")
    response_id: str

    @field_validator("human_label")
    @classmethod
    def _label(cls, v):
        if v not in VALID_HUMAN_LABELS:
            raise ValueError(f"human_label must be one of {sorted(VALID_HUMAN_LABELS)}")
        return v


class AnnotationRead(AnnotationBase):
    id: str
    response_id: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

