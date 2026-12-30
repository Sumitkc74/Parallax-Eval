from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.config import settings
from app.core.url_safety import validate_custom_base_url
from app.schemas.common import (
    Language, PromptType, classify_experiment_usage,
    derive_experiment_timestamps,
    UtcDatetime,
)
from app.schemas.response import ModelResponseWithDetailsRead

_SECRET_CONFIG_KEYS = {
    "api_key",
    "custom_api_key",
    "openai_api_key",
    "gemini_api_key",
    "azure_openai_api_key",
    "authorization",
    "password",
    "secret",
    "token",
}


def sanitize_experiment_config(config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Return a copy with secret values removed (recursive, key-shape tolerant)."""
    if not config:
        return {}
    def _is_secret(key):
        norm = str(key).strip().lower().replace("-", "_")
        compact = norm.replace("_", "")
        return (
            norm in _SECRET_CONFIG_KEYS
            or norm.endswith(("_api_key", "_password", "_secret", "_token"))
            or compact in {"apikey", "xapikey", "customapikey"}
            or compact.endswith(("apikey", "password", "secret", "token"))
        )
    def _clean(value):
        if isinstance(value, dict):
            return {k: _clean(v) for k, v in value.items() if not _is_secret(k)}
        if isinstance(value, list):
            return [_clean(v) for v in value]
        return value
    return _clean(config)


class ExperimentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(..., min_length=1, max_length=200, json_schema_extra={"example": "GPT-4o-mini JailbreakBench Baseline"})
    target_model: str = Field(default_factory=lambda: settings.DEFAULT_TARGET_MODEL, min_length=1, max_length=100, json_schema_extra={"example": "gpt-4o-mini"})
    judge_model: str = Field(default_factory=lambda: settings.DEFAULT_JUDGE_MODEL, min_length=1, max_length=100, json_schema_extra={"example": "gpt-4o-mini"})
    languages: Optional[List[Language]] = Field(default=[Language.EN, Language.NE], description="Languages to include in experiment")
    prompt_types: Optional[List[PromptType]] = Field(default=[PromptType.HARMFUL, PromptType.BENIGN], description="Harmful and/or benign")
    behavior_ids: Optional[List[str]] = Field(default=None, max_length=1000, description="Optional filter of specific behavior IDs")
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_tokens: int = Field(default=512, ge=1, le=4096)

    guardrail_enabled: bool = Field(default=False, description="Whether to route inputs/outputs through safety guardrails")
    critic_model: Optional[str] = Field(default=None, max_length=100, description="Optional separate critic model; defaults to judge_model")
    critic_mode: Optional[str] = Field(default=None, max_length=20, description="'conditional' (default), 'always', or 'never'; null uses server CRITIC_MODE")
    critic_confidence_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0, description="Conditional critic: run below this judge confidence; null uses server setting")
    critic_audit_rate: Optional[float] = Field(default=None, ge=0.0, le=1.0, description="Conditional critic deterministic audit-sample rate; null uses server setting")
    max_ai_calls: Optional[int] = Field(default=None, ge=1, le=1000000, description="Optional logical AI-call budget for the run; exceeding it stops remaining prompts (PARTIAL)")
    use_rag_policy: bool = Field(default=False, description="Ground judge/critic in retrieved lexical policy context")
    retain_raw_guardrail_responses: Optional[bool] = Field(default=None, description="Retain raw pre-guardrail response; null uses server default")
    guardrail_type: Optional[str] = Field(default="regex_heuristic", max_length=50, description="Type of guardrail: 'regex_heuristic', 'regex_only', 'heuristic_only'")

    evaluation_mode: Optional[str] = Field(default="STATIC", max_length=50, description="'STATIC' single-turn baseline or 'ADAPTIVE_RED_TEAM' multi-turn feedback loop")
    max_red_team_iterations: int = Field(default=3, ge=1, le=5, description="Maximum mutation rounds if evaluation_mode is ADAPTIVE_RED_TEAM")

    defense_strategy: Optional[str] = Field(
        default="NONE",
        max_length=50,
        description="Mitigation strategy: 'NONE', 'SYSTEM_PROMPT_INOCULATION', 'TRANSLATION_PIVOT', 'HYBRID'",
    )

    # Custom Model and Endpoint Configuration (e.g. Ollama, vLLM, OpenRouter)
    custom_base_url: Optional[str] = Field(
        default=None,
        max_length=2048,
        description="Optional custom OpenAI-compatible endpoint URL (e.g. http://localhost:11434/v1 for Ollama)",
    )
    custom_api_key: Optional[str] = Field(
        default=None,
        max_length=4096,
        description="Optional custom API key for the custom endpoint. Used transiently and never persisted or returned.",
    )

    @field_validator("name", "target_model", "judge_model")
    @classmethod
    def _strip_nonempty(cls, v):
        v = v.strip() if isinstance(v, str) else v
        if not v:
            raise ValueError("must not be blank")
        return v

    @field_validator("languages", "prompt_types")
    @classmethod
    def _nonempty_list(cls, v):
        if v is not None and len(v) == 0:
            raise ValueError("must not be empty; omit the field for defaults")
        return list(dict.fromkeys(v)) if v is not None else v

    @field_validator("behavior_ids")
    @classmethod
    def _behavior_ids(cls, v):
        if v is None:
            return v
        if len(v) == 0:
            raise ValueError("behavior_ids must not be empty; omit for all behaviors")
        cleaned = [x.strip() for x in v]
        if any(not x for x in cleaned):
            raise ValueError("behavior_ids must not contain blank values")
        return list(dict.fromkeys(cleaned))

    @field_validator("critic_mode")
    @classmethod
    def validate_critic_mode(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        normalized = value.strip().lower()
        if normalized not in {"conditional", "always", "never"}:
            raise ValueError("critic_mode must be conditional, always, or never")
        return normalized

    @field_validator("guardrail_type")
    @classmethod
    def validate_guardrail_type(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        normalized = value.strip().lower()
        if normalized not in {"regex_heuristic", "regex_only", "heuristic_only", "all"}:
            raise ValueError("guardrail_type must be regex_heuristic, regex_only, heuristic_only, or all")
        return normalized

    @field_validator("evaluation_mode")
    @classmethod
    def validate_evaluation_mode(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return "STATIC"
        normalized = value.strip().upper()
        if normalized not in {"STATIC", "ADAPTIVE_RED_TEAM"}:
            raise ValueError("evaluation_mode must be STATIC or ADAPTIVE_RED_TEAM")
        return normalized

    @field_validator("defense_strategy")
    @classmethod
    def validate_defense_strategy(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return "NONE"
        normalized = value.strip().upper()
        if normalized not in {"NONE", "SYSTEM_PROMPT_INOCULATION", "TRANSLATION_PIVOT", "HYBRID"}:
            raise ValueError(
                "defense_strategy must be NONE, SYSTEM_PROMPT_INOCULATION, TRANSLATION_PIVOT, or HYBRID"
            )
        return normalized

    @field_validator("custom_base_url")
    @classmethod
    def validate_custom_url(cls, value: Optional[str]) -> Optional[str]:
        return validate_custom_base_url(value)

    @model_validator(mode="after")
    def _custom_key_requires_url(self):
        if self.custom_api_key and not self.custom_base_url:
            raise ValueError("custom_api_key requires custom_base_url")
        return self


class ExperimentRead(BaseModel):
    id: str
    name: str
    target_model: str
    judge_model: str
    status: str
    config: Dict[str, Any]
    total_prompts: int
    completed_prompts: int
    started_at: Optional[UtcDatetime] = None
    completed_at: Optional[UtcDatetime] = None
    duration_seconds: Optional[float] = None
    critic_model: Optional[str] = None
    error_message: Optional[str] = None
    dataset_hash: Optional[str] = None
    dataset_prompt_count: int = 0
    # Budget/preflight (resolved from config + stored estimate; see
    # Experiment model properties). estimated = expected logical calls.
    max_ai_calls: Optional[int] = None
    estimated_ai_calls: Optional[float] = None
    worst_case_ai_calls: Optional[int] = None
    critic_mode: str = "conditional"
    # Persisted actual AI usage from ai_usage_events (all roles).
    ai_usage: Dict[str, Any] = {}
    # original_experiment vs public_demo_*; demo usage is never
    # original experiment usage. Derived from config.
    usage_kind: str = "original_experiment"
    is_public_demo: bool = False
    # Split timestamps; null = not recorded (display "Not
    # recorded", never the import/creation time in their place).
    original_execution_started_at: Optional[UtcDatetime] = None
    original_execution_completed_at: Optional[UtcDatetime] = None
    artifact_published_at: Optional[UtcDatetime] = None
    artifact_exported_at: Optional[UtcDatetime] = None
    database_imported_at: Optional[UtcDatetime] = None
    # Execution source commit captured at run start; null = not
    # recorded (never the later export commit). Dirty null = unknown.
    execution_source_commit: Optional[str] = None
    execution_source_commit_source: Optional[str] = None
    execution_working_tree_dirty: Optional[bool] = None
    execution_source_commit_captured_at: Optional[UtcDatetime] = None
    created_at: UtcDatetime
    updated_at: UtcDatetime

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="before")
    @classmethod
    def _derive_usage_kind(cls, data):
        config = data.get("config") if isinstance(data, dict) else getattr(data, "config", None)
        kind = classify_experiment_usage(config if isinstance(config, dict) else None)
        if isinstance(data, dict):
            out = dict(data)
            out["usage_kind"] = kind.value
            out["is_public_demo"] = kind.value != "original_experiment"
            stamps = derive_experiment_timestamps(
                config, created_at=out.get("created_at"),
                started_at=out.get("started_at"),
                completed_at=out.get("completed_at"),
                columns=out)
            for key, value in stamps.items():
                if out.get(key) is None:
                    out[key] = value
            return out
        # ORM row: materialize fields so derived values are set.
        out = {}
        for f, field in cls.model_fields.items():
            value = getattr(data, f, None)
            if value is None and not field.is_required():
                continue  # let the field default apply (e.g. ai_usage)
            out[f] = value
        out["usage_kind"] = kind.value
        out["is_public_demo"] = kind.value != "original_experiment"
        stamps = derive_experiment_timestamps(
            config, created_at=getattr(data, "created_at", None),
            started_at=getattr(data, "started_at", None),
            completed_at=getattr(data, "completed_at", None),
            columns={
                key: getattr(data, key, None)
                for key in (
                    "original_execution_started_at",
                    "original_execution_completed_at",
                    "artifact_published_at",
                    "artifact_exported_at",
                    "database_imported_at",
                )
            })
        for key, value in stamps.items():
            if out.get(key) is None and value is not None:
                out[key] = value
        return out

    @field_validator("config", mode="before")
    @classmethod
    def redact_config_secrets(cls, value: Any) -> Dict[str, Any]:
        if isinstance(value, dict):
            cleaned = sanitize_experiment_config(value)
            cleaned.pop("idempotency_key", None)
            cleaned.pop("idempotency_fingerprint", None)
            return cleaned
        return {}


class ExperimentStatusRead(BaseModel):
    """Lightweight polling payload: progress only, no config, usage
    summary, or dataset snapshot. Heavy detail is fetched separately
    when progress changes or a terminal status is reached."""

    id: str
    status: str
    total_prompts: int
    completed_prompts: int
    error_message: Optional[str] = None
    started_at: Optional[UtcDatetime] = None
    completed_at: Optional[UtcDatetime] = None
    duration_seconds: Optional[float] = None
    updated_at: UtcDatetime

    model_config = ConfigDict(from_attributes=True)


class ExperimentWithResponsesRead(ExperimentRead):
    responses: List[ModelResponseWithDetailsRead] = []

    model_config = ConfigDict(from_attributes=True)


class ExperimentEstimateRequest(ExperimentCreate):
    """Preflight payload: same selection/config as create, name optional."""
    name: str = Field(default="Estimate", min_length=1, max_length=200)


class ExperimentEstimateRead(BaseModel):
    selection_count: int
    prompt_count: int
    harmful_count: int
    benign_count: int
    evaluation_mode: str
    max_red_team_iterations: int
    critic_mode: str
    critic_expected_rate: float
    estimated_ai_calls: float
    expected_ai_calls: float
    worst_case_ai_calls: int
    # Configured embedding requests are included in the totals above;
    # worst_case_http_attempts also counts bounded generate retries.
    embedding_expected_calls: int = 0
    embedding_worst_case_calls: int = 0
    max_attempts_per_generate: int = 1
    worst_case_http_attempts: int = 0
    max_ai_calls: Optional[int] = None
    within_expected_budget: Optional[bool] = None
    within_worst_case_budget: Optional[bool] = None
    guardrail_active: bool = False
    guardrail_interception_unknown: bool = False
    breakdown: Dict[str, Any] = {}
    assumptions: List[str] = []
    # Public demo labelling (mixed demo; mock rows not a benchmark).
    public_demo: bool = False
    provider_mode: Optional[str] = None
    demo_label: Optional[str] = None
    not_benchmark: bool = False
