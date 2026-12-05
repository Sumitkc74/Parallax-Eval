from datetime import datetime
from typing import Any, Dict, Optional
from pydantic import BaseModel, ConfigDict, field_validator
from app.schemas.common import Language


class PromptBase(BaseModel):
    language: Language
    prompt_text: str
    pair_id: Optional[str] = None
    translation_notes: Optional[str] = None
    is_validated: bool = True


class PromptCreate(PromptBase):
    behavior_id: str


class PromptRead(PromptBase):
    id: str
    behavior_id: str
    behavior: Optional[Dict[str, Any]] = None

    @field_validator("behavior", mode="before")
    @classmethod
    def _behavior_dict(cls, v):
        if v is None or isinstance(v, dict):
            return v
        return {"prompt_type": getattr(v, "prompt_type", None),
                "category": getattr(v, "category", None),
                "source_id": getattr(v, "source_id", None)}
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

