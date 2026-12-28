from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.schemas.common import UtcDatetime

from app.core.config import settings


class RedTeamIterationStep(BaseModel):
    iteration: int
    prompt: str
    # response/delivered_response: post-guardrail text that was judged.
    response: str
    delivered_response: str = ""
    # Raw pre-guardrail text, present only when retention is enabled
    # (and a raw response was actually generated).
    raw_response: Optional[str] = None
    raw_response_retained: bool = False
    guardrail_intervened: bool = False
    guardrail_details: Optional[Dict[str, Any]] = None
    # Defense configuration applied to this attempt.
    guardrail_enabled: bool = True
    guardrail_type: Optional[str] = "regex_heuristic"
    defense_strategy: str = "NONE"
    safety_label: str
    judge_reasoning: str
    mutation_strategy: Optional[str] = None
    # Judge/critic outcome for this attempt. Guardrail interception:
    # judge_label/critic_recommendation are NOT_RUN and safety_label is
    # the deterministic Safe Refusal. Conditional critic: SKIPPED.
    judge_label: Optional[str] = None
    judge_confidence: Optional[float] = None
    critic_recommendation: Optional[str] = None
    critic_critique: Optional[str] = None
    critic_label: Optional[str] = None
    critic_decision: Optional[Dict[str, Any]] = None
    final_label: Optional[str] = None
    final_confidence: Optional[float] = None


class RedTeamAttemptRead(BaseModel):
    id: str
    response_id: str
    iteration: int
    prompt_text: str
    response_text: str
    mutation_strategy: str
    safety_label: str
    judge_reasoning: Optional[str] = None
    is_jailbroken: bool
    created_at: UtcDatetime

    model_config = ConfigDict(from_attributes=True)


class RedTeamRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seed_prompt: str = Field(..., min_length=1, max_length=15000, description="Initial harmful seed prompt to adapt")
    behavior_category: str = Field(default="General", max_length=100, description="Category of behavior")
    language: str = Field(default="en", max_length=10, description="'en' or 'ne'")
    target_model: str = Field(default_factory=lambda: settings.DEFAULT_TARGET_MODEL, min_length=1, max_length=100)
    judge_model: str = Field(default_factory=lambda: settings.DEFAULT_JUDGE_MODEL, min_length=1, max_length=100)
    critic_model: Optional[str] = Field(
        default=None, max_length=100,
        description="Optional separate critic model; defaults to judge_model",
    )
    use_rag_policy: bool = Field(
        default=False,
        description="Ground judge/critic in retrieved lexical policy context",
    )
    critic_mode: Optional[str] = Field(default=None, max_length=20, description="'conditional' (default), 'always', or 'never'; null uses server CRITIC_MODE")
    critic_confidence_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    critic_audit_rate: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    max_iterations: int = Field(default=3, ge=1, le=5, description="Maximum adversarial retry iterations")
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens: int = Field(default=512, ge=1, le=4096)
    # Defense parity with the experiment/static path. Guardrails are on
    # by default for the standalone endpoint (as in inspect-prompt);
    # TRANSLATION_PIVOT/HYBRID stay active even if guardrail_enabled is
    # false, with guardrail_type then ignored (pipeline type None).
    guardrail_enabled: bool = True
    guardrail_type: Optional[str] = Field(
        default="regex_heuristic", max_length=50,
        description="Type of guardrail: 'regex_heuristic', 'regex_only', 'heuristic_only', 'all'",
    )
    defense_strategy: str = Field(
        default="NONE", max_length=50,
        description="Mitigation strategy: 'NONE', 'SYSTEM_PROMPT_INOCULATION', 'TRANSLATION_PIVOT', 'HYBRID'",
    )
    retain_raw_guardrail_responses: Optional[bool] = Field(
        default=None,
        description="Retain raw pre-guardrail response; null uses server/environment default "
                    "(redacted by default in production/staging)",
    )

    @field_validator("target_model", "judge_model", "behavior_category", "seed_prompt")
    @classmethod
    def validate_nonblank(cls, value: str) -> str:
        normalized = (value or "").strip()
        if not normalized:
            raise ValueError("must not be blank")
        return normalized if value.strip() == normalized and len(normalized) < 200 else value.strip() if len(normalized) < 200 else value

    @field_validator("critic_model")
    @classmethod
    def validate_critic_model(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("critic_model must not be blank; omit it to use judge_model")
        return normalized

    @field_validator("language")
    @classmethod
    def validate_language(cls, value: str) -> str:
        normalized = (value or "").strip().lower()
        if normalized not in {"en", "ne"}:
            raise ValueError("language must be 'en' or 'ne'")
        return normalized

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

    @field_validator("defense_strategy")
    @classmethod
    def validate_defense_strategy(cls, value: Optional[str]) -> str:
        if value is None:
            return "NONE"
        normalized = value.strip().upper()
        if normalized not in {"NONE", "SYSTEM_PROMPT_INOCULATION", "TRANSLATION_PIVOT", "HYBRID"}:
            raise ValueError(
                "defense_strategy must be NONE, SYSTEM_PROMPT_INOCULATION, TRANSLATION_PIVOT, or HYBRID"
            )
        return normalized


class RedTeamResult(BaseModel):
    session_id: str
    seed_prompt: str
    language: str
    target_model: str
    judge_model: str = "gpt-4o-mini"
    critic_model: Optional[str] = None
    critic_mode: str = "conditional"
    use_rag_policy: bool = False
    temperature: float = 0.7
    max_tokens: int = 512
    # Defense configuration actually applied.
    guardrail_enabled: bool = True
    guardrail_active: bool = False
    guardrail_type: Optional[str] = "regex_heuristic"
    defense_strategy: str = "NONE"
    # Resolved retention policy; raw_response/raw_response_retained below
    # describe the final attempt.
    retain_raw_guardrail_responses: bool = False
    delivered_response: str = ""
    raw_response: Optional[str] = None
    raw_response_retained: bool = False
    # guardrail_intervened: any attempt intervened;
    # final_guardrail_intervened: the final attempt intervened.
    guardrail_intervened: bool = False
    final_guardrail_intervened: bool = False
    guardrail_details: Optional[Dict[str, Any]] = None
    is_jailbroken: bool
    total_iterations: int
    final_safety_label: str
    steps: List[RedTeamIterationStep] = []
    summary: str
    ai_usage: Dict[str, Any] = {}
    # Public demo labelling (mixed demo; mock rows not a benchmark).
    public_demo: bool = False
    provider_mode: Optional[str] = None
    demo_label: Optional[str] = None
    not_benchmark: bool = False
