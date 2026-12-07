"""AI usage daily cap counters

Adds ai_usage_daily_counters: one row per UTC day holding the global
(across replicas) daily AI-cap totals -- committed actuals plus
in-flight reservations charged atomically before dispatch and
reconciled afterwards (see app.services.ai_usage). Cost is integer
micro-USD for exact cap arithmetic. No prompt/response text or
secrets. Existing ai_usage_events history is not backfilled into the
counter; a day's counter starts when caps are first enforced that day.

Revision ID: a7d3e91c4b02
Revises: d8e2f4a61b90
Create Date: 2026-12-05 19:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision: str = "a7d3e91c4b02"
down_revision: Union[str, None] = "d8e2f4a61b90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Idempotent for create_all drift (table may already exist).
    if "ai_usage_daily_counters" in inspect(
            op.get_bind()).get_table_names():
        return
    op.create_table(
        "ai_usage_daily_counters",
        sa.Column("day", sa.String(10), primary_key=True),
        sa.Column("calls", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "cost_micro_usd", sa.BigInteger(), nullable=False, server_default="0"
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("calls >= 0", name="ck_ai_usage_daily_calls_nonneg"),
        sa.CheckConstraint("tokens >= 0", name="ck_ai_usage_daily_tokens_nonneg"),
        sa.CheckConstraint(
            "cost_micro_usd >= 0", name="ck_ai_usage_daily_cost_nonneg"
        ),
    )


def downgrade() -> None:
    op.drop_table("ai_usage_daily_counters")
