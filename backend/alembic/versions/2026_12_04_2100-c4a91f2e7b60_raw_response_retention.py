"""raw-vs-delivered guardrail response retention

Adds model_responses.raw_response_text (raw pre-guardrail model output,
NULL when redacted / not generated / legacy) and raw_response_retained.
Existing rows are not backfilled: their raw text is unknown (response_text
holds the delivered text), so they stay NULL / retained=false.

Revision ID: c4a91f2e7b60
Revises: b7c4d9a21f03
Create Date: 2026-12-04 21:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision: str = "c4a91f2e7b60"
down_revision: Union[str, None] = "b7c4d9a21f03"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Idempotent for create_all drift (column may already exist).
    cols = {c["name"] for c in inspect(op.get_bind()).get_columns(
        "model_responses")}
    if "raw_response_text" not in cols:
        op.add_column("model_responses", sa.Column("raw_response_text", sa.Text(), nullable=True))
    if "raw_response_retained" not in cols:
        op.add_column(
            "model_responses",
            sa.Column(
                "raw_response_retained",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
        )


def downgrade() -> None:
    op.drop_column("model_responses", "raw_response_retained")
    op.drop_column("model_responses", "raw_response_text")
