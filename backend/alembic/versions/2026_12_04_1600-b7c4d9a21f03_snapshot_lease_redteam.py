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


def _tables():
    return set(inspect(op.get_bind()).get_table_names())


def _columns(table):
    if table not in _tables():
        return set()
    return {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def _indexes(table):
    if table not in _tables():
        return set()
    return {ix["name"] for ix in inspect(op.get_bind()).get_indexes(table)
            if ix.get("name")}


def _add_column(table, column):
    # Idempotent: create_all drift may have added it already.
    if column.name not in _columns(table):
        op.add_column(table, column)


def _create_index(name, table, columns):
    if name not in _indexes(table):
        op.create_index(op.f(name), table, columns, unique=False)


def upgrade() -> None:
    # Idempotent throughout: a DB stamped at the initial revision may
    # already carry some of these (create_all drift, e.g. pair_id
    # present without dataset_hash). Add only what is missing so
    # existing rows/values are preserved.
    _add_column("prompts", sa.Column("pair_id", sa.String(length=50), nullable=True))
    _create_index("ix_prompts_pair_id", "prompts", ["pair_id"])

    _add_column("experiments", sa.Column("dataset_hash", sa.String(length=64), nullable=True))
    _create_index("ix_experiments_dataset_hash", "experiments", ["dataset_hash"])
    _add_column("experiments", sa.Column("dataset_snapshot", sa.JSON(), nullable=True))
    _add_column("experiments", sa.Column("lease_owner", sa.String(length=100), nullable=True))
    _add_column("experiments", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True))
    _add_column(
        "experiments",
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
    )

    _add_column(
        "model_responses",
        sa.Column("guardrail_intervened", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    _add_column("model_responses", sa.Column("guardrail_details", sa.JSON(), nullable=True))
    _add_column("model_responses", sa.Column("prompt_snapshot", sa.JSON(), nullable=True))

    insp = inspect(op.get_bind())
    prompt_col = next(
        (c for c in insp.get_columns("model_responses")
         if c["name"] == "prompt_id"), None)
    prompt_fk = next(
        (fk for fk in insp.get_foreign_keys("model_responses")
         if fk.get("constrained_columns") == ["prompt_id"]), None)
    fk_ok = bool(prompt_fk) and         (prompt_fk.get("options") or {}).get("ondelete") == "SET NULL"
    unique_ok = any(
        set(uq.get("column_names") or []) == {"experiment_id", "prompt_id"}
        for uq in insp.get_unique_constraints("model_responses"))
    if prompt_col is not None and (
            not prompt_col["nullable"] or not fk_ok or not unique_ok):
        with op.batch_alter_table("model_responses") as batch:
            if not prompt_col["nullable"]:
                batch.alter_column(
                    "prompt_id", existing_type=sa.String(length=36),
                    nullable=True)
            if not fk_ok:
                if prompt_fk and prompt_fk.get("name"):
                    batch.drop_constraint(
                        prompt_fk["name"], type_="foreignkey")
                batch.create_foreign_key(
                    "fk_model_responses_prompt_id_prompts",
                    "prompts",
                    ["prompt_id"],
                    ["id"],
                    ondelete="SET NULL",
                )
            if not unique_ok:
                batch.create_unique_constraint(
                    "uq_model_responses_experiment_prompt",
                    ["experiment_id", "prompt_id"])

    if "red_team_attempts" not in _tables():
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
    _create_index(
        "ix_red_team_attempts_response_id", "red_team_attempts",
        ["response_id"])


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
