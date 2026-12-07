"""Erasure JSON lookup indexes

Behavior erasure (DELETE /api/v1/behaviors/{id}) selects matched
model_responses / experiments rows by JSON snapshot fields instead of
loading both tables. These indexes back those predicates:

- PostgreSQL: GIN (jsonb_path_ops) over the JSON columns cast to
  JSONB, supporting the ``@>`` containment predicates on
  model_responses.prompt_snapshot, experiments.dataset_snapshot and
  experiments.config.
- SQLite: expression indexes on the scalar json_extract paths of
  model_responses.prompt_snapshot. SQLite has no containment index
  for the experiments snapshot array / config list, so those
  predicates stay DB-side json_each EXISTS filters (the
  active-experiment check narrows via ix_experiments_status).

Expression/GIN indexes are not declared in the ORM metadata (the
expression differs per dialect). SQLite reflection skips
expression-based indexes, but PostgreSQL reflects them as textual
indexes, so ``alembic/env.py`` excludes exactly these index names
from autogenerate comparison (``include_object``) to keep
``alembic check`` clean on both dialects. Dev
SQLite databases created via create_all simply lack these indexes;
the erasure queries remain correct, just unindexed there.

Revision ID: e6b1c04d92a7
Revises: a7d3e91c4b02
Create Date: 2026-12-06 15:34:00
"""
from typing import Sequence, Union

from alembic import op

revision: str = "e6b1c04d92a7"
down_revision: Union[str, None] = "a7d3e91c4b02"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_POSTGRESQL_INDEXES = (
    (
        "ix_model_responses_prompt_snapshot_gin",
        "model_responses",
        "prompt_snapshot",
    ),
    (
        "ix_experiments_dataset_snapshot_gin",
        "experiments",
        "dataset_snapshot",
    ),
    ("ix_experiments_config_gin", "experiments", "config"),
)

_SQLITE_INDEXES = (
    (
        "ix_model_responses_snapshot_behavior_id",
        "json_extract(prompt_snapshot, '$.behavior_id')",
    ),
    (
        "ix_model_responses_snapshot_source_id",
        "json_extract(prompt_snapshot, '$.source_id')",
    ),
    (
        "ix_model_responses_snapshot_prompt_id",
        "json_extract(prompt_snapshot, '$.prompt_id')",
    ),
)


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        for name, table, column in _POSTGRESQL_INDEXES:
            op.execute(
                f"CREATE INDEX IF NOT EXISTS {name} ON {table} "
                f"USING gin (({column}::jsonb) jsonb_path_ops)"
            )
    elif dialect == "sqlite":
        for name, expression in _SQLITE_INDEXES:
            op.execute(
                f"CREATE INDEX IF NOT EXISTS {name} ON model_responses ({expression})"
            )


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        for name, _table, _column in _POSTGRESQL_INDEXES:
            op.execute(f"DROP INDEX IF EXISTS {name}")
    elif dialect == "sqlite":
        for name, _expression in _SQLITE_INDEXES:
            op.execute(f"DROP INDEX IF EXISTS {name}")
