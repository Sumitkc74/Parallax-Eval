"""AI usage ledger

Adds ai_usage_events: one row per dispatched logical AI request
(generate or embedding) with role/provider/model/status, attempts,
tokens, cost, and latency. No prompt/response text or secrets.
Legacy runs have no rows; their usage is unknown, not zero-filled.

Revision ID: d8e2f4a61b90
Revises: c4a91f2e7b60
Create Date: 2026-12-05 02:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d8e2f4a61b90"
down_revision: Union[str, None] = "c4a91f2e7b60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ai_usage_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "experiment_id", sa.String(36),
            sa.ForeignKey("experiments.id", ondelete="CASCADE"), nullable=True,
        ),
        sa.Column("role", sa.String(50), nullable=False),
        sa.Column("operation", sa.String(20), nullable=False),
        sa.Column("provider", sa.String(50), nullable=False),
        sa.Column("model", sa.String(200), nullable=False, server_default=""),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("input_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_usd", sa.Float(), nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("usage_estimated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("cost_estimated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("error_type", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ai_usage_events_experiment_id", "ai_usage_events", ["experiment_id"])
    op.create_index("ix_ai_usage_events_role", "ai_usage_events", ["role"])
    op.create_index("ix_ai_usage_events_status", "ai_usage_events", ["status"])
    op.create_index(
        "ix_ai_usage_experiment_created", "ai_usage_events",
        ["experiment_id", "created_at"],
    )
    op.create_index(
        "ix_ai_usage_created_role", "ai_usage_events", ["created_at", "role"]
    )
    op.create_index(
        "ix_ai_usage_provider_model", "ai_usage_events", ["provider", "model"]
    )


def downgrade() -> None:
    op.drop_table("ai_usage_events")
