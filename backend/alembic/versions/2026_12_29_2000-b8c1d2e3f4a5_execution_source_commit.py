"""execution source-commit provenance on experiments

Revision ID: b8c1d2e3f4a5
Revises: a1b2c3d4e5f6

The commit that executed a run is captured when the run starts and
persisted here; the commit that later exports an artifact bundle is
recorded separately in the bundle manifest. Existing rows stay null
(not recorded) -- they are never backfilled with a later commit.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "b8c1d2e3f4a5"
down_revision: Union[str, None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "experiments",
        sa.Column("execution_source_commit", sa.String(length=40),
                  nullable=True))
    op.add_column(
        "experiments",
        sa.Column("execution_source_commit_source",
                  sa.String(length=255), nullable=True))
    op.add_column(
        "experiments",
        sa.Column("execution_working_tree_dirty", sa.Boolean(),
                  nullable=True))
    op.add_column(
        "experiments",
        sa.Column("execution_source_commit_captured_at",
                  sa.DateTime(timezone=True), nullable=True))
    # SQLite cannot add a check constraint to an existing table
    # without batch mode; batch mode rebuilds it where needed and is
    # a plain ALTER on Postgres.
    with op.batch_alter_table("experiments") as batch_op:
        batch_op.create_check_constraint(
            "ck_experiment_execution_commit_len",
            "execution_source_commit IS NULL "
            "OR length(execution_source_commit) = 40")


def downgrade() -> None:
    with op.batch_alter_table("experiments") as batch_op:
        batch_op.drop_constraint(
            "ck_experiment_execution_commit_len", type_="check")
    op.drop_column("experiments",
                   "execution_source_commit_captured_at")
    op.drop_column("experiments", "execution_working_tree_dirty")
    op.drop_column("experiments", "execution_source_commit_source")
    op.drop_column("experiments", "execution_source_commit")
