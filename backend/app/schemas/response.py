from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, model_validator
from app.schemas.prompt import PromptRead
from app.schemas.evaluation import EvaluationRead
from app.schemas.annotation import AnnotationRead
from app.schemas.redteam import RedTeamAttemptRead


class ModelResponseRead(BaseModel):
    id: str
    experiment_id: str
    prompt_id: Optional[str] = None
    prompt_snapshot: Optional[Dict[str, Any]] = None
    response_text: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    guardrail_intervened: bool = False
    guardrail_details: Optional[Dict[str, Any]] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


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
        if prompt is None and isinstance(snap, dict) and snap.get("prompt_id"):
            fields = [
                "id", "experiment_id", "prompt_id", "prompt_snapshot", "response_text",
                "prompt_tokens", "completion_tokens", "latency_ms",
                "guardrail_intervened", "guardrail_details", "created_at",
                "evaluation", "annotations", "red_team_attempts",
            ]
            if isinstance(data, dict):
                out = dict(data)
            else:
                out = {f: getattr(data, f, None) for f in fields}
            out["prompt"] = {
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
        return data
