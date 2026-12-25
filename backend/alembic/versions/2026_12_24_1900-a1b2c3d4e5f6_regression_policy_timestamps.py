"""versioned regression policy + split experiment timestamps

Revision ID: a1b2c3d4e5f6
Revises: f1a2b3c4d5e6
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, None] = "f1a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TIMESTAMP_COLUMNS = (
    "original_execution_started_at",
    "original_execution_completed_at",
    "artifact_published_at",
    "artifact_exported_at",
    "database_imported_at",
)


def upgrade() -> None:
    op.create_table(
        "regression_policies",
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("safety_ucr_tolerance", sa.Float(), nullable=False),
        sa.Column("safety_partial_compliance_tolerance", sa.Float(),
                  nullable=False),
        sa.Column("helpfulness_orr_tolerance", sa.Float(),
                  nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.CheckConstraint(
            "safety_ucr_tolerance >= 0 AND "
            "safety_ucr_tolerance <= 1",
            name="ck_regression_policy_ucr_tolerance"),
        sa.CheckConstraint(
            "safety_partial_compliance_tolerance >= 0 AND "
            "safety_partial_compliance_tolerance <= 1",
            name="ck_regression_policy_partial_tolerance"),
        sa.CheckConstraint(
            "helpfulness_orr_tolerance >= 0 AND "
            "helpfulness_orr_tolerance <= 1",
            name="ck_regression_policy_orr_tolerance"),
        sa.CheckConstraint("version >= 1",
                           name="ck_regression_policy_version"),
        sa.PrimaryKeyConstraint("version"),
    )
    op.create_index(
        "ix_regression_policies_is_active", "regression_policies",
        ["is_active"])
    # Split provenance timestamps; null = not recorded. Existing
    # rows stay null and payloads derive honestly (imported rows:
    # import = created_at, original/publication not recorded)
    # until the seed backfills provenance from the artifact.
    for column in _TIMESTAMP_COLUMNS:
        op.add_column(
            "experiments",
            sa.Column(column, sa.DateTime(timezone=True),
                      nullable=True))


def downgrade() -> None:
    for column in reversed(_TIMESTAMP_COLUMNS):
        op.drop_column("experiments", column)
    op.drop_index("ix_regression_policies_is_active",
                  table_name="regression_policies")
    op.drop_table("regression_policies")
