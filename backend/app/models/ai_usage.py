from typing import Optional

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Float, ForeignKey, Index,
    Integer, String,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDMixin


class AIUsageEvent(Base, UUIDMixin, TimestampMixin):
    """One dispatched logical AI request (generate or embeddings).

    Privacy: deliberately contains no prompt/response text, API key,
    endpoint URL, or provider error body -- only bounded operational
    labels and numeric usage. ``experiment_id`` is NULL for standalone
    calls (inspector, translate, retrieval, ...).
    """

    __tablename__ = "ai_usage_events"
    __table_args__ = (
        Index("ix_ai_usage_experiment_created", "experiment_id", "created_at"),
        Index("ix_ai_usage_created_role", "created_at", "role"),
        Index("ix_ai_usage_provider_model", "provider", "model"),
    )

    experiment_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("experiments.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # target | judge | critic | mutator | translate | embedding_* | unknown
    role: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    # generate | embedding
    operation: Mapped[str] = mapped_column(String(20), nullable=False)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    model: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    # success | error | quota | blocked | empty | budget_blocked | limit_blocked
    status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    input_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    usage_estimated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cost_estimated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Exception class name only; never the message (may echo provider data).
    error_type: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)


class AIUsageDailyCounter(Base, TimestampMixin):
    """Global daily AI-cap counter: one row per UTC day, all replicas.

    ``calls``/``tokens``/``cost_micro_usd`` hold committed actuals plus
    in-flight reservations (conservative estimates charged atomically
    before dispatch, reconciled to actuals afterwards; see
    ``app.services.ai_usage``). Cost is integer micro-USD so cap
    arithmetic is exact on PostgreSQL and SQLite. Rows are never
    updated after their UTC day except by a late reconcile of a
    reservation made that day; old rows are kept for audit and may be
    pruned by operators.
    """

    __tablename__ = "ai_usage_daily_counters"
    __table_args__ = (
        CheckConstraint("calls >= 0", name="ck_ai_usage_daily_calls_nonneg"),
        CheckConstraint("tokens >= 0", name="ck_ai_usage_daily_tokens_nonneg"),
        CheckConstraint(
            "cost_micro_usd >= 0", name="ck_ai_usage_daily_cost_nonneg"
        ),
    )

    # UTC calendar day, ISO format (YYYY-MM-DD).
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    calls: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    cost_micro_usd: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0
    )
