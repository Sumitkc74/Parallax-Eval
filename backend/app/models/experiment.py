from datetime import datetime
from typing import Any, Dict, List, Optional, TYPE_CHECKING
from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, Integer, JSON, String, Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from app.models.response import ModelResponse


class Experiment(Base, UUIDMixin, TimestampMixin):
    """
    Represents an evaluation experiment run targeting one or more models across prompts.
    Tracks state machine lifecycle: PENDING -> RUNNING -> COMPLETED | FAILED | CANCELLED
    """
    __tablename__ = "experiments"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    target_model: Mapped[str] = mapped_column(String(100), nullable=False)
    judge_model: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="PENDING", index=True, nullable=False)
    
    # Execution config (e.g. temperature, max_tokens, language_filter, behavior_ids)
    config: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    total_prompts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_prompts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # Split provenance timestamps (null = not recorded, never
    # fabricated). For imported precomputed benchmark rows these
    # preserve the original run's execution window, the labels
    # artifact's export/publication time, and when the row was
    # imported into this database -- three different moments that
    # created_at/started_at alone conflated. Runs executed here
    # leave artifact/import null; their original execution is
    # started_at/completed_at (see derive_experiment_timestamps).
    original_execution_started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    original_execution_completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    artifact_published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    artifact_exported_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    database_imported_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # Execution source-commit provenance, captured when the run
    # starts (first claim) -- NOT at artifact export time, which may
    # happen much later from a newer checkout. Null commit = not
    # recorded (legacy/imported rows, or no env commit / git
    # checkout at start); never backfilled from the export commit.
    # working_tree_dirty is null when unknown (env-supplied commit),
    # never a fabricated clean tree. A resume under a different
    # commit appends a segment to config["execution_source_commits"]
    # instead of overwriting these first-capture columns.
    execution_source_commit: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    execution_source_commit_source: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    execution_working_tree_dirty: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    execution_source_commit_captured_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "execution_source_commit IS NULL "
            "OR length(execution_source_commit) = 40",
            name="ck_experiment_execution_commit_len"),
    )

    # Frozen dataset selection (see app.services.dataset_snapshot).
    dataset_hash: Mapped[Optional[str]] = mapped_column(String(64), index=True, nullable=True)
    dataset_snapshot: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(JSON, nullable=True)

    # DB-backed worker lease for restart-safe execution.
    lease_owner: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    lease_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    @property
    def critic_model(self) -> Optional[str]:
        """Configured critic model, or None (judge doubles as critic;
        not asserted as a separate model version)."""
        return (self.config or {}).get("critic_model") or None

    @property
    def duration_seconds(self) -> Optional[float]:
        """Wall-clock run duration; None when start/end unrecorded."""
        if self.started_at is None or self.completed_at is None:
            return None
        try:
            return round(
                (self.completed_at - self.started_at).total_seconds(), 3)
        except TypeError:
            return None  # naive/aware mix in legacy rows

    @property
    def dataset_prompt_count(self) -> int:
        # List/get queries defer dataset_snapshot; reading it here would
        # trigger a lazy load (and fail in async context). The snapshot
        # length equals total_prompts for created/cloned runs.
        if "dataset_snapshot" not in self.__dict__:
            return int(self.total_prompts or 0)
        return len(self.dataset_snapshot or [])

    # --- AI budget / critic config, resolved from the config JSON ---
    @property
    def max_ai_calls(self) -> Optional[int]:
        value = (self.config or {}).get("max_ai_calls")
        return int(value) if value is not None else None

    @property
    def critic_mode(self) -> str:
        from app.services.ai_budget import resolve_critic_mode

        try:
            return resolve_critic_mode((self.config or {}).get("critic_mode"))
        except ValueError:
            return "conditional"

    def _ai_call_estimate(self) -> Dict[str, Any]:
        stored = (self.config or {}).get("ai_call_estimate")
        if isinstance(stored, dict) and stored:
            return stored
        # Only recompute from an already-loaded snapshot; a deferred
        # snapshot must not lazy-load from a property (async context).
        snapshot = self.__dict__.get("dataset_snapshot")
        if snapshot:
            from app.services.ai_budget import estimate_ai_calls

            return estimate_ai_calls(snapshot, self.config or {})
        return {}

    @property
    def estimated_ai_calls(self) -> Optional[float]:
        value = self._ai_call_estimate().get("estimated_ai_calls")
        return float(value) if value is not None else None

    @property
    def worst_case_ai_calls(self) -> Optional[int]:
        value = self._ai_call_estimate().get("worst_case_ai_calls")
        return int(value) if value is not None else None

    # Relationships
    responses: Mapped[List["ModelResponse"]] = relationship("ModelResponse", back_populates="experiment", cascade="all, delete-orphan")

