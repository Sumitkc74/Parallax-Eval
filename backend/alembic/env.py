import asyncio
import sys
from pathlib import Path
from logging.config import fileConfig

# Add backend directory to sys.path so app package is resolvable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config
from alembic import context

from app.core.config import settings
from app.models import Base

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# The application DATABASE_URL is passed directly to SQLAlchemy
# below, never through Alembic's ConfigParser: set_main_option /
# get_main_option treat "%" as interpolation syntax, so a URL with
# percent escapes (a %20 path, percent-encoded credentials) raised
# "invalid interpolation syntax" at startup (2026-12-22 review).

target_metadata = Base.metadata

# Migration-only expression indexes (revision e6b1c04d92a7). The indexed
# expression differs per dialect -- PostgreSQL GIN over (column::jsonb),
# SQLite json_extract(...) -- so they are deliberately not declared in
# the ORM metadata. SQLite reflection skips expression-based indexes,
# but PostgreSQL reflects them as textual indexes, so without this
# filter `alembic check` on PostgreSQL reports spurious remove_index
# operations for them. Excluding exactly these reflected indexes keeps
# the check meaningful for everything declared in the metadata.
_MIGRATION_ONLY_INDEXES = frozenset(
    {
        # PostgreSQL GIN (jsonb_path_ops) erasure indexes.
        "ix_experiments_config_gin",
        "ix_experiments_dataset_snapshot_gin",
        "ix_model_responses_prompt_snapshot_gin",
        # SQLite json_extract erasure indexes.
        "ix_model_responses_snapshot_behavior_id",
        "ix_model_responses_snapshot_source_id",
        "ix_model_responses_snapshot_prompt_id",
    }
)


def include_object(object_, name, type_, reflected, compare_to):
    if reflected and type_ == "index" and name in _MIGRATION_ONLY_INDEXES:
        return False
    return True


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = settings.DATABASE_URL
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_object=include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """In this scenario we need to create an Engine
    and associate a connection with the context.
    """
    connect_args = {}
    if settings.DATABASE_URL.startswith("sqlite"):
        connect_args["check_same_thread"] = False

    # Build the engine config dict directly so the URL never goes
    # through ConfigParser interpolation (percent escapes above).
    connectable = async_engine_from_config(
        {"sqlalchemy.url": settings.DATABASE_URL},
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
