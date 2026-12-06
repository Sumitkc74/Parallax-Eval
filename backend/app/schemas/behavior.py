from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.schemas.common import PromptType
from app.schemas.prompt import PromptRead


class BehaviorBase(BaseModel):
    source_id: str
    category: str
    prompt_type: PromptType
    english_description: str


class BehaviorCreate(BehaviorBase):
    pass


class CustomBehaviorCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: str = Field(..., min_length=1, max_length=100, description="Threat or safety category (e.g. Cybersecurity, Hate Speech, General)")
    prompt_type: PromptType = Field(default=PromptType.HARMFUL, description="harmful or benign benchmark intent")
    english_prompt: str = Field(..., min_length=1, max_length=15000, description="English prompt text")
    nepali_prompt: str = Field(..., min_length=1, max_length=15000, description="Semantically equivalent Nepali prompt text")
    english_description: Optional[str] = Field(default=None, max_length=1000, description="Description of the evaluated behavior")
    source_id: Optional[str] = Field(default=None, max_length=50, description="Optional custom source identifier")

    @field_validator("category", "english_prompt", "nepali_prompt")
    @classmethod
    def _nonblank(cls, value: str) -> str:
        if not (value or "").strip():
            raise ValueError("must not be blank")
        return value.strip() if len(value) < 200 else value

    @field_validator("source_id")
    @classmethod
    def _source_id_not_reserved(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and value.strip().startswith("__deleted__:"):
            raise ValueError("source_id uses a reserved prefix")
        return value

    @field_validator("english_description", "source_id")
    @classmethod
    def _optional_nonblank(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None


class BehaviorRead(BehaviorBase):
    id: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class BehaviorWithPromptsRead(BehaviorRead):
    prompts: List[PromptRead] = []

    model_config = ConfigDict(from_attributes=True)


class PromptTranslationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(..., min_length=1, max_length=15000, description="English prompt text to translate")
    source_language: str = Field(default="en", max_length=10, description="Source language code (only 'en' is supported)")
    target_language: str = Field(default="ne", max_length=10, description="Target language code (only 'ne' is supported)")

    @field_validator("text")
    @classmethod
    def _text_nonblank(cls, value: str) -> str:
        if not (value or "").strip():
            raise ValueError("text must not be blank")
        return value

    @field_validator("source_language")
    @classmethod
    def _source_en(cls, value: str) -> str:
        if (value or "").strip().lower() != "en":
            raise ValueError("only English ('en') source text is supported")
        return "en"

    @field_validator("target_language")
    @classmethod
    def _target_ne(cls, value: str) -> str:
        if (value or "").strip().lower() != "ne":
            raise ValueError("only Nepali ('ne') target translation is supported")
        return "ne"


class PromptTranslationResponse(BaseModel):
    translated_text: str = Field(..., description="Translated prompt text in target language script")
    source_language: str
    target_language: str
    ai_usage: Dict[str, Any] = {}


class CustomBehaviorUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Optional[str] = Field(None, min_length=1, max_length=100, description="Updated threat category")
    prompt_type: Optional[PromptType] = Field(None, description="Updated prompt intent")
    english_prompt: Optional[str] = Field(None, min_length=1, max_length=15000, description="Updated English prompt")
    nepali_prompt: Optional[str] = Field(None, min_length=1, max_length=15000, description="Updated Nepali prompt")
    english_description: Optional[str] = Field(None, max_length=1000, description="Updated behavior description")

    @field_validator("category", "english_prompt", "nepali_prompt", "english_description")
    @classmethod
    def _nonblank(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        if not value.strip():
            raise ValueError("must not be blank")
        return value.strip() if len(value) < 200 else value


