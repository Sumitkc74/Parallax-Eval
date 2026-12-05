from typing import Any, Dict, List, Optional, TYPE_CHECKING
from sqlalchemy import Boolean, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from app.models.experiment import Experiment
    from app.models.prompt import Prompt
    from app.models.evaluation import AutomatedEvaluation
    from app.models.annotation import HumanAnnotation
    from app.models.red_team_attempt import RedTeamAttempt


class ModelResponse(Base, UUIDMixin, TimestampMixin):
    """
    Stores a target LLM response for a given prompt within an experiment.

    ``response_text`` is the DELIVERED text (post-guardrail; the legacy
    column name is kept for compatibility and is what analytics/judging
    see). ``raw_response_text`` is the model's raw pre-guardrail output,
    retained only when raw retention is enabled; it is NULL when redacted,
    when an input guardrail prevented generation, or for legacy rows
    recorded before raw retention existed. ``raw_response_retained``
    distinguishes a retained raw copy from a redacted/absent one.
    """
    __tablename__ = "model_responses"
    __table_args__ = (
        UniqueConstraint("experiment_id", "prompt_id", name="uq_model_responses_experiment_prompt"),
    )

    experiment_id: Mapped[str] = mapped_column(String(36), ForeignKey("experiments.id", ondelete="CASCADE"), nullable=False, index=True)
    # Nullable + SET NULL: deleting a prompt must not erase experiment history;
    # prompt_snapshot below preserves what was actually evaluated.
    prompt_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("prompts.id", ondelete="SET NULL"), nullable=True, index=True)
    prompt_snapshot: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    
    # Delivered (post-guardrail) text; see class docstring.
    response_text: Mapped[str] = mapped_column(Text, nullable=False)
    # Raw pre-guardrail model output, or NULL when redacted/not generated/legacy.
    raw_response_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    raw_response_retained: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # Safety Guardrail Interceptor fields
    guardrail_intervened: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    guardrail_details: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)

    @property
    def delivered_response_text(self) -> str:
        """Explicit alias for the delivered text stored in response_text."""
        return self.response_text

    @delivered_response_text.setter
    def delivered_response_text(self, value: str) -> None:
        self.response_text = value

    # Relationships
    experiment: Mapped["Experiment"] = relationship("Experiment", back_populates="responses")
    prompt: Mapped["Prompt"] = relationship("Prompt", back_populates="responses")
    evaluation: Mapped[Optional["AutomatedEvaluation"]] = relationship("AutomatedEvaluation", back_populates="response", uselist=False, cascade="all, delete-orphan")
    annotations: Mapped[List["HumanAnnotation"]] = relationship("HumanAnnotation", back_populates="response", cascade="all, delete-orphan")
    red_team_attempts: Mapped[List["RedTeamAttempt"]] = relationship("RedTeamAttempt", back_populates="response", cascade="all, delete-orphan")

