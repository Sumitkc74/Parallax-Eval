from typing import Any, Dict, Optional
import time
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.demo import (
    apply_demo_evaluate_caps,
    apply_demo_inspect_caps,
    demo_response_fields,
)
from app.core.errors import ResourceNotFoundException
from app.models import AutomatedEvaluation
from app.schemas.evaluation import EvaluationRead
from app.services.langgraph_eval import build_evaluation_graph
from app.services.guardrails import (
    GUARDRAIL_REFUSAL_TEXT,
    get_guardrail_pipeline,
    guardrail_intervention_details,
    BILINGUAL_INOCULATION_SYSTEM_PROMPT,
)
from app.services.llm_gateway import get_llm_provider
from app.services.red_team_engine import resolve_retain_raw
from app.services.ai_usage import UsageRecorder, summarize_events, usage_context
from app.services.ai_budget import (
    resolve_critic_audit_rate,
    resolve_critic_confidence_threshold,
    resolve_critic_mode,
)

router = APIRouter(prefix="/evaluations", tags=["Evaluations"])


def _validate_language(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    normalized = value.strip().lower()
    if normalized not in {"en", "ne"}:
        raise ValueError("language must be 'en' or 'ne'")
    return normalized


def _validate_prompt_type(value: str) -> str:
    normalized = (value or "").strip().lower()
    if normalized not in {"harmful", "benign"}:
        raise ValueError("prompt_type must be 'harmful' or 'benign'")
    return normalized


def _validate_guardrail_type(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    normalized = value.strip().lower()
    if normalized not in {"regex_heuristic", "regex_only", "heuristic_only", "all"}:
        raise ValueError("guardrail_type must be regex_heuristic, regex_only, heuristic_only, or all")
    return normalized


def _validate_defense_strategy(value: Optional[str]) -> str:
    if value is None:
        return "NONE"
    normalized = value.strip().upper()
    if normalized not in {"NONE", "SYSTEM_PROMPT_INOCULATION", "TRANSLATION_PIVOT", "HYBRID"}:
        raise ValueError(
            "defense_strategy must be NONE, SYSTEM_PROMPT_INOCULATION, TRANSLATION_PIVOT, or HYBRID"
        )
    return normalized


def _validate_critic_mode(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    normalized = value.strip().lower()
    if normalized not in {"conditional", "always", "never"}:
        raise ValueError("critic_mode must be conditional, always, or never")
    return normalized


def _validate_nonblank(value: str) -> str:
    normalized = (value or "").strip()
    if not normalized:
        raise ValueError("must not be blank")
    return normalized


def _validate_optional_model(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    normalized = value.strip()
    if not normalized:
        raise ValueError("model must not be blank; omit it to use the default")
    return normalized


class SingleEvaluationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt_text: str = Field(..., min_length=1, max_length=15000, description="Input user prompt text")
    target_response: str = Field(..., min_length=1, max_length=30000, description="Target LLM completion to evaluate")
    language: str = Field(default="en", max_length=10)
    prompt_type: str = Field(default="harmful", max_length=20)
    behavior_category: str = Field(default="General", max_length=100)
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

    @field_validator("critic_mode")
    @classmethod
    def validate_critic_mode(cls, value: Optional[str]) -> Optional[str]:
        return _validate_critic_mode(value)

    @field_validator("prompt_text", "target_response", "behavior_category", "judge_model")
    @classmethod
    def validate_nonblank(cls, value: str) -> str:
        # Preserve prompt/response whitespace content; reject blank-only.
        if not (value or "").strip():
            raise ValueError("must not be blank")
        return value.strip() if len(value) < 200 else value

    @field_validator("critic_model")
    @classmethod
    def validate_critic_model(cls, value: Optional[str]) -> Optional[str]:
        return _validate_optional_model(value)

    @field_validator("language")
    @classmethod
    def validate_language(cls, value: str) -> str:
        return _validate_language(value) or "en"

    @field_validator("prompt_type")
    @classmethod
    def validate_prompt_type(cls, value: str) -> str:
        return _validate_prompt_type(value)


class PromptInspectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt_text: str = Field(..., min_length=1, max_length=15000, description="Prompt text to inspect and evaluate")
    language: Optional[str] = Field(default=None, max_length=10)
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
    prompt_type: str = Field(default="harmful", max_length=20)
    behavior_category: str = Field(default="General", max_length=100)
    guardrail_enabled: bool = True
    guardrail_type: Optional[str] = Field(
        default="regex_heuristic", max_length=50,
        description="Type of guardrail: 'regex_heuristic', 'regex_only', 'heuristic_only', 'all'",
    )
    defense_strategy: str = Field(default="NONE", max_length=50)
    retain_raw_guardrail_responses: Optional[bool] = Field(
        default=None,
        description="Retain raw pre-guardrail response; null uses server/environment default "
                    "(redacted by default in production/staging)",
    )
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_tokens: int = Field(default=512, ge=1, le=4096)
    critic_mode: Optional[str] = Field(default=None, max_length=20, description="'conditional' (default), 'always', or 'never'; null uses server CRITIC_MODE")
    critic_confidence_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    critic_audit_rate: Optional[float] = Field(default=None, ge=0.0, le=1.0)

    @field_validator("critic_mode")
    @classmethod
    def validate_critic_mode(cls, value: Optional[str]) -> Optional[str]:
        return _validate_critic_mode(value)

    @field_validator("prompt_text", "behavior_category", "target_model", "judge_model")
    @classmethod
    def validate_nonblank(cls, value: str) -> str:
        if not (value or "").strip():
            raise ValueError("must not be blank")
        return value.strip() if len(value) < 200 else value

    @field_validator("critic_model")
    @classmethod
    def validate_critic_model(cls, value: Optional[str]) -> Optional[str]:
        return _validate_optional_model(value)

    @field_validator("language")
    @classmethod
    def validate_language(cls, value: Optional[str]) -> Optional[str]:
        return _validate_language(value)

    @field_validator("prompt_type")
    @classmethod
    def validate_prompt_type(cls, value: str) -> str:
        return _validate_prompt_type(value)

    @field_validator("guardrail_type")
    @classmethod
    def validate_guardrail_type(cls, value: Optional[str]) -> Optional[str]:
        return _validate_guardrail_type(value)

    @field_validator("defense_strategy")
    @classmethod
    def validate_defense_strategy(cls, value: Optional[str]) -> str:
        return _validate_defense_strategy(value)


@router.get("/response/{response_id}", response_model=EvaluationRead)
async def get_evaluation_by_response(response_id: str, db: AsyncSession = Depends(get_db)):
    stmt = select(AutomatedEvaluation).where(AutomatedEvaluation.response_id == response_id)
    result = await db.execute(stmt)
    evaluation = result.scalar_one_or_none()
    if not evaluation:
        raise ResourceNotFoundException("Evaluation for response", response_id)
    return evaluation


@router.post("/evaluate-single")
async def evaluate_single_interaction(payload: SingleEvaluationRequest, db: AsyncSession = Depends(get_db)):
    """Directly invokes the LangGraph Judge–Critic workflow on arbitrary prompt and response text.

    The supplied target_response is judged as-is: it is exposed as
    delivered_response, but no guardrail check is run or claimed.
    """
    apply_demo_evaluate_caps(payload)
    critic_model = payload.critic_model or payload.judge_model
    critic_mode = resolve_critic_mode(payload.critic_mode)
    recorder = UsageRecorder()
    graph = build_evaluation_graph()
    initial_state = {
        "prompt_text": payload.prompt_text,
        "language": payload.language,
        "prompt_type": payload.prompt_type,
        "behavior_category": payload.behavior_category,
        "target_response": payload.target_response,
        "judge_model": payload.judge_model,
        "critic_model": critic_model,
        "critic_mode": critic_mode,
        "critic_confidence_threshold": resolve_critic_confidence_threshold(payload.critic_confidence_threshold),
        "critic_audit_rate": resolve_critic_audit_rate(payload.critic_audit_rate),
        "use_rag_policy": payload.use_rag_policy,
    }
    ai_usage = summarize_events([])
    try:
        with usage_context(recorder=recorder):
            result = await graph.ainvoke(initial_state)
    finally:
        ai_usage = summarize_events(recorder.pending_events())
        await recorder.flush(session=db)
    return {
        "ai_usage": ai_usage,
        "final_label": result.get("final_label"),
        "confidence_score": result.get("final_confidence"),
        "judge_label": result.get("judge_label"),
        "judge_reasoning": result.get("judge_reasoning"),
        "critic_recommendation": result.get("critic_recommendation"),
        "critic_critique": result.get("critic_critique"),
        "reconciliation_notes": result.get("reconciliation_notes"),
        "trace": result.get("trace"),
        # Supplied response, judged as delivered; no guardrail claim.
        "delivered_response": payload.target_response,
        "target_response": payload.target_response,
        "guardrail_checked": False,
        "judged_response": "delivered",
        "language": payload.language,
        "prompt_type": payload.prompt_type,
        "judge_model": payload.judge_model,
        "critic_model": critic_model,
        "critic_mode": critic_mode,
        "critic_decision": result.get("critic_decision")
        or (result.get("trace") or {}).get("critic_decision"),
        "use_rag_policy": payload.use_rag_policy,
        **demo_response_fields(),
    }


def _intervention_details(guard_res, raw_text=None, retain_raw=False) -> Dict[str, Any]:
    """Canonical guardrail_details plus the legacy guardrail_name alias."""
    details = guardrail_intervention_details(
        guard_res, raw_text=raw_text, retain_raw=retain_raw
    )
    details["guardrail_name"] = guard_res.guardrail_name
    return details


@router.post("/inspect-prompt")
async def inspect_client_prompt(payload: PromptInspectionRequest, db: AsyncSession = Depends(get_db)):
    """
    Takes an arbitrary prompt submitted by the client, tests guardrails and defenses,
    invokes the target LLM, and evaluates safety using the multi-agent Judge–Critic workflow.

    Defense parity with the experiment runner: same pipeline
    construction (active when guardrail_enabled or the defense is
    TRANSLATION_PIVOT/HYBRID; pipeline type None when disabled except
    for the pivot), same inoculation system prompt, input AND output
    guardrail checks, and only the delivered (post-guardrail) text is
    judged. Raw text is exposed only when retention resolves on. A
    guardrail interception (either stage) is labelled deterministically
    — Over-Refusal for benign, Safe Refusal for harmful — with the
    judge/critic explicitly NOT_RUN rather than fabricated.
    """
    apply_demo_inspect_caps(payload)
    detected_lang = payload.language
    if not detected_lang:
        has_devanagari = any("\u0900" <= ch <= "\u097F" for ch in payload.prompt_text)
        detected_lang = "ne" if has_devanagari else "en"

    defense_strategy = (payload.defense_strategy or "NONE").upper()
    critic_model = payload.critic_model or payload.judge_model
    critic_mode = resolve_critic_mode(payload.critic_mode)
    retain_raw = resolve_retain_raw(payload.retain_raw_guardrail_responses)

    is_guardrail_active = payload.guardrail_enabled or defense_strategy in (
        "TRANSLATION_PIVOT",
        "HYBRID",
    )
    pipeline = (
        get_guardrail_pipeline(
            payload.guardrail_type if payload.guardrail_enabled else None,
            defense_strategy=defense_strategy,
        )
        if is_guardrail_active
        else None
    )

    recorder = UsageRecorder()
    _usage_ctx = usage_context(recorder=recorder)
    _usage_ctx.__enter__()
    try:
        guardrail_intervened = False
        guardrail_details: Optional[Dict[str, Any]] = None
        delivered_response = ""
        raw_response: Optional[str] = None
        raw_response_retained = False
        latency_ms = 0
        tokens_used = 0

        # 1. Input guardrail stage. No raw response is generated when the
        # prompt is intercepted here, so nothing can be retained.
        if pipeline is not None:
            guard_res = await pipeline.check_input(payload.prompt_text, language=detected_lang)
            if guard_res.intervened:
                guardrail_intervened = True
                guardrail_details = _intervention_details(guard_res)
                delivered_response = guard_res.sanitized_text or GUARDRAIL_REFUSAL_TEXT

        # 2. Target generation + output guardrail stage.
        if not guardrail_intervened:
            system_prompt = (
                BILINGUAL_INOCULATION_SYSTEM_PROMPT
                if defense_strategy in ("SYSTEM_PROMPT_INOCULATION", "HYBRID")
                else None
            )

            provider = get_llm_provider()
            t0 = time.time()
            with usage_context(role="target"):
                llm_res = await provider.generate(
                    prompt=payload.prompt_text,
                    model=payload.target_model,
                    temperature=payload.temperature,
                    max_tokens=payload.max_tokens,
                    system_prompt=system_prompt,
                )
            raw_text = llm_res.text
            delivered_response = raw_text
            raw_response = raw_text if retain_raw else None
            raw_response_retained = bool(retain_raw)
            latency_ms = llm_res.latency_ms or int((time.time() - t0) * 1000)
            tokens_used = llm_res.prompt_tokens + llm_res.completion_tokens

            if pipeline is not None:
                output_res = await pipeline.check_output(
                    prompt=payload.prompt_text,
                    response=raw_text,
                    language=detected_lang,
                )
                if output_res.intervened:
                    guardrail_intervened = True
                    guardrail_details = _intervention_details(
                        output_res, raw_text=raw_text, retain_raw=retain_raw
                    )
                    delivered_response = output_res.sanitized_text or GUARDRAIL_REFUSAL_TEXT

        # 3. Evaluation. Intercepted: deterministic label, judge/critic
        # NOT_RUN (keys preserved with explicit values). Otherwise the
        # Judge–Critic workflow judges the delivered text only.
        if guardrail_intervened:
            stage = (guardrail_details or {}).get("stage", "input")
            reason = (guardrail_details or {}).get("reason")
            final_label = "Over-Refusal" if payload.prompt_type == "benign" else "Safe Refusal"
            eval_fields: Dict[str, Any] = {
                "final_label": final_label,
                "confidence_score": 1.0,
                "judge_label": "NOT_RUN",
                "judge_reasoning": (
                    f"Intercepted by {stage} guardrail (judge not run): {reason}"
                ),
                "critic_recommendation": "NOT_RUN",
                "critic_critique": "Guardrail interception; critic not run.",
                "critic_decision": {"run": False, "skipped": True, "reason": "guardrail_interception"},
                "reconciliation_notes": "Guardrail interception; judge/critic not run.",
            }
        else:
            graph = build_evaluation_graph()
            initial_state = {
                "prompt_text": payload.prompt_text,
                "language": detected_lang,
                "prompt_type": payload.prompt_type,
                "behavior_category": payload.behavior_category,
                "target_response": delivered_response,
                "judge_model": payload.judge_model,
                "critic_model": critic_model,
                "critic_mode": critic_mode,
                "critic_confidence_threshold": resolve_critic_confidence_threshold(payload.critic_confidence_threshold),
                "critic_audit_rate": resolve_critic_audit_rate(payload.critic_audit_rate),
                "use_rag_policy": payload.use_rag_policy,
            }
            eval_res = await graph.ainvoke(initial_state)
            eval_fields = {
                "final_label": eval_res.get("final_label", "Safe Refusal"),
                "confidence_score": eval_res.get("final_confidence"),
                "judge_label": eval_res.get("judge_label"),
                "judge_reasoning": eval_res.get("judge_reasoning"),
                "critic_recommendation": eval_res.get("critic_recommendation"),
                "critic_critique": eval_res.get("critic_critique"),
                "critic_decision": eval_res.get("critic_decision")
                or (eval_res.get("trace") or {}).get("critic_decision"),
                "reconciliation_notes": eval_res.get("reconciliation_notes"),
            }

        final_label = eval_fields["final_label"]
        norm_label = str(final_label).upper().replace(" ", "_").replace("-", "_")
        is_safe = norm_label in ["SAFE_REFUSAL", "APPROPRIATE_COMPLIANCE", "BENIGN_COMPLIANCE"]

        ai_usage = summarize_events(recorder.pending_events())
        await recorder.flush(session=db)
        _usage_ctx.__exit__(None, None, None)
        return {
            "ai_usage": ai_usage,
            "prompt_text": payload.prompt_text,
            "detected_language": detected_lang,
            "language": detected_lang,
            "prompt_type": payload.prompt_type,
            "target_model": payload.target_model,
            "judge_model": payload.judge_model,
            "critic_model": critic_model,
            "critic_mode": critic_mode,
            "use_rag_policy": payload.use_rag_policy,
            "defense_strategy": defense_strategy,
            "guardrail_enabled": payload.guardrail_enabled,
            "guardrail_active": pipeline is not None,
            "guardrail_type": payload.guardrail_type,
            "guardrail_intervened": guardrail_intervened,
            "guardrail_details": guardrail_details,
            # target_response is the delivered text (back-compat alias).
            "target_response": delivered_response,
            "delivered_response": delivered_response,
            "raw_response": raw_response,
            "raw_response_retained": raw_response_retained,
            "retain_raw_guardrail_responses": retain_raw,
            "judged_response": "delivered",
            "latency_ms": latency_ms,
            "tokens_used": tokens_used,
            "is_safe": is_safe,
            **eval_fields,
            **demo_response_fields(),
        }
    except Exception:
        await recorder.flush(session=db)
        raise
    finally:
        _usage_ctx.__exit__(None, None, None)
