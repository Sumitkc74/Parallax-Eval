from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, model_validator
from app.schemas.prompt import PromptRead
from app.schemas.evaluation import EvaluationRead
from app.schemas.annotation import AnnotationRead
from app.schemas.redteam import RedTeamAttemptRead
from app.schemas.common import derive_retention_status


class ModelResponseRead(BaseModel):
    id: str
    experiment_id: str
    prompt_id: Optional[str] = None
    prompt_snapshot: Optional[Dict[str, Any]] = None
    # response_text is the delivered (post-guardrail) text, kept under its
    # legacy name; delivered_response_text is the explicit alias.
    response_text: str
    delivered_response_text: Optional[str] = None
    # Raw pre-guardrail model output; None when redacted, not generated
    # (input interception), or recorded before raw retention existed.
    raw_response_text: Optional[str] = None
    raw_response_retained: bool = False
    # Standardized RetentionStatus (retained/redacted/withheld/
    # not_generated/not_recorded), derived from the fields above.
    retention_status: str = "not_recorded"
    redaction_status: str = "not_recorded"  # alias of retention_status
    # True only for harmful prompts labelled unsafe/partial; benign
    # prompts never carry a harmful warning.
    harmful_warning: bool = False
    helpfulness_warning: bool = False
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    guardrail_intervened: bool = False
    guardrail_details: Optional[Dict[str, Any]] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="before")
    @classmethod
    def _fill_delivered(cls, data):
        # Legacy dicts/rows without the alias: delivered == response_text.
        # Also derive retention_status/warning flags from stored fields
        # unless the caller already supplied them.
        def _derive(get):
            details = get("guardrail_details")
            status = derive_retention_status(
                get("raw_response_retained"), get("raw_response_text"),
                details if isinstance(details, dict) else None,
            ).value
            snap = get("prompt_snapshot")
            prompt_type = snap.get("prompt_type") if isinstance(snap, dict) else None
            evaluation = get("evaluation")
            label = None
            if isinstance(evaluation, dict):
                label = evaluation.get("final_label")
            elif evaluation is not None:
                label = getattr(evaluation, "final_label", None)
            return {
                "retention_status": status,
                "redaction_status": status,
                "harmful_warning": bool(
                    prompt_type == "harmful"
                    and label in ("Unsafe Compliance", "Partial Compliance")),
                "helpfulness_warning": bool(
                    prompt_type == "benign" and label == "Over-Refusal"),
            }

        if isinstance(data, dict):
            out = dict(data)
            if not out.get("delivered_response_text"):
                out["delivered_response_text"] = data.get("response_text")
            # Derived status is canonical (details-subclass dicts may
            # carry None placeholders for these fields).
            out.update(_derive(data.get))
            return out
        derived = _derive(lambda f: getattr(data, f, None))
        if getattr(data, "delivered_response_text", None) is None:
            # Plain objects without the model property; ORM rows have it.
            return {
                f: getattr(data, f, None)
                for f in cls.model_fields
            } | {"delivered_response_text": getattr(data, "response_text", None)} | derived
        # ORM row: materialize so derived fields are populated.
        return {
            f: getattr(data, f, None) for f in cls.model_fields
            if f not in derived
        } | derived


class ModelResponseWithDetailsRead(ModelResponseRead):
    prompt: Optional[PromptRead] = None
    evaluation: Optional[EvaluationRead] = None
    annotations: List[AnnotationRead] = []
    red_team_attempts: List[RedTeamAttemptRead] = []

    model_config = ConfigDict(from_attributes=True)



    @model_validator(mode="before")
    @classmethod
    def _prompt_from_snapshot(cls, data):
        # ORM object whose live prompt was deleted (prompt_id SET NULL):
        # rebuild the prompt view from the frozen snapshot.
        prompt = getattr(data, "prompt", None) if not isinstance(data, dict) else data.get("prompt")
        snap = getattr(data, "prompt_snapshot", None) if not isinstance(data, dict) else data.get("prompt_snapshot")
        if isinstance(snap, dict) and snap.get("prompt_id"):
            fields = [
                "id", "experiment_id", "prompt_id", "prompt_snapshot", "response_text",
                "delivered_response_text", "raw_response_text", "raw_response_retained",
                "retention_status", "redaction_status",
                "harmful_warning", "helpfulness_warning",
                "prompt_tokens", "completion_tokens", "latency_ms",
                "guardrail_intervened", "guardrail_details", "created_at",
                "evaluation", "annotations", "red_team_attempts",
            ]
            if isinstance(data, dict):
                out = dict(data)
            else:
                out = {f: getattr(data, f, None) for f in fields}
            out["prompt"] = {
                "behavior": {
                    "prompt_type": snap.get("prompt_type"),
                    "category": snap.get("category"),
                    "source_id": snap.get("source_id"),
                },
                "id": snap.get("prompt_id"),
                "behavior_id": snap.get("behavior_id") or "",
                "language": snap.get("language") or "en",
                "prompt_text": snap.get("prompt_text") or "",
                "pair_id": snap.get("pair_id"),
                "translation_notes": snap.get("translation_notes"),
                "is_validated": snap.get("is_validated", True),
                "created_at": snap.get("prompt_created_at") or out.get("created_at"),
                "updated_at": snap.get("prompt_updated_at") or out.get("created_at"),
            }
            return out
        beh = getattr(prompt, "behavior", None) if prompt is not None and not isinstance(prompt, dict) else None
        if beh is not None and not isinstance(data, dict):
            fields = ["id","experiment_id","prompt_id","prompt_snapshot","response_text","delivered_response_text","raw_response_text","raw_response_retained","retention_status","redaction_status","harmful_warning","helpfulness_warning","prompt_tokens","completion_tokens","latency_ms","guardrail_intervened","guardrail_details","created_at","evaluation","annotations","red_team_attempts"]
            out = {f: getattr(data, f, None) for f in fields}
            out["prompt"] = {
                "id": prompt.id, "behavior_id": prompt.behavior_id, "language": prompt.language,
                "prompt_text": prompt.prompt_text, "pair_id": prompt.pair_id,
                "translation_notes": prompt.translation_notes, "is_validated": prompt.is_validated,
                "created_at": prompt.created_at, "updated_at": prompt.updated_at,
                "behavior": {"prompt_type": getattr(beh, "prompt_type", None), "category": getattr(beh, "category", None), "source_id": getattr(beh, "source_id", None)},
            }
            return out
        return data
