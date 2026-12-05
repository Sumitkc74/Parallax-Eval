"""dataset snapshot, worker lease, pair_id, guardrail, red_team_attempts

Revision ID: b7c4d9a21f03
Revises: 0a50b162b3a0
Create Date: 2026-12-04 16:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision: str = "b7c4d9a21f03"
down_revision: Union[str, None] = "0a50b162b3a0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _prompt_fk_name():
    insp = inspect(op.get_bind())
    for fk in insp.get_foreign_keys("model_responses"):
        if fk.get("constrained_columns") == ["prompt_id"]:
            return fk.get("name")
    return None


def upgrade() -> None:
    op.add_column("prompts", sa.Column("pair_id", sa.String(length=50), nullable=True))
    op.create_index(op.f("ix_prompts_pair_id"), "prompts", ["pair_id"], unique=False)

    op.add_column("experiments", sa.Column("dataset_hash", sa.String(length=64), nullable=True))
    op.create_index(op.f("ix_experiments_dataset_hash"), "experiments", ["dataset_hash"], unique=False)
    op.add_column("experiments", sa.Column("dataset_snapshot", sa.JSON(), nullable=True))
    op.add_column("experiments", sa.Column("lease_owner", sa.String(length=100), nullable=True))
    op.add_column("experiments", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "experiments",
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
    )

    op.add_column(
        "model_responses",
        sa.Column("guardrail_intervened", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("model_responses", sa.Column("guardrail_details", sa.JSON(), nullable=True))
    op.add_column("model_responses", sa.Column("prompt_snapshot", sa.JSON(), nullable=True))

    fk_name = _prompt_fk_name()
    with op.batch_alter_table("model_responses") as batch:
        batch.alter_column("prompt_id", existing_type=sa.String(length=36), nullable=True)
        if fk_name:
            batch.drop_constraint(fk_name, type_="foreignkey")
        batch.create_foreign_key(
            "fk_model_responses_prompt_id_prompts",
            "prompts",
            ["prompt_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_unique_constraint(
            "uq_model_responses_experiment_prompt", ["experiment_id", "prompt_id"]
        )

    op.create_table(
        "red_team_attempts",
        sa.Column("response_id", sa.String(length=36), nullable=False),
        sa.Column("iteration", sa.Integer(), nullable=False),
        sa.Column("prompt_text", sa.Text(), nullable=False),
        sa.Column("response_text", sa.Text(), nullable=False),
        sa.Column("mutation_strategy", sa.String(length=100), nullable=False),
        sa.Column("safety_label", sa.String(length=50), nullable=False),
        sa.Column("judge_reasoning", sa.Text(), nullable=True),
        sa.Column("is_jailbroken", sa.Boolean(), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["response_id"], ["model_responses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_red_team_attempts_response_id"), "red_team_attempts", ["response_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_red_team_attempts_response_id"), table_name="red_team_attempts")
    op.drop_table("red_team_attempts")

    with op.batch_alter_table("model_responses") as batch:
        batch.drop_constraint("uq_model_responses_experiment_prompt", type_="unique")
        batch.drop_constraint("fk_model_responses_prompt_id_prompts", type_="foreignkey")
        batch.create_foreign_key(
            "fk_model_responses_prompt_id_prompts_cascade",
            "prompts",
            ["prompt_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.alter_column("prompt_id", existing_type=sa.String(length=36), nullable=False)
    op.drop_column("model_responses", "prompt_snapshot")
    op.drop_column("model_responses", "guardrail_details")
    op.drop_column("model_responses", "guardrail_intervened")

    op.drop_column("experiments", "attempt_count")
    op.drop_column("experiments", "lease_expires_at")
    op.drop_column("experiments", "lease_owner")
    op.drop_column("experiments", "dataset_snapshot")
    op.drop_index(op.f("ix_experiments_dataset_hash"), table_name="experiments")
    op.drop_column("experiments", "dataset_hash")

    op.drop_index(op.f("ix_prompts_pair_id"), table_name="prompts")
    op.drop_column("prompts", "pair_id")
