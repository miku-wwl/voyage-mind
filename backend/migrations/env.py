from __future__ import annotations

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.config.settings import settings
from app.persistence.models import Base

config = context.config
target_metadata = Base.metadata
database_connection_url = settings.database_connection_url
LANGGRAPH_CHECKPOINT_TABLES = {
    "checkpoint_blobs",
    "checkpoint_migrations",
    "checkpoint_writes",
    "checkpoints",
}


def include_object(obj, name, type_, reflected, compare_to):
    if (
        type_ == "table"
        and reflected
        and compare_to is None
        and name in LANGGRAPH_CHECKPOINT_TABLES
    ):
        return False
    return True


def run_migrations_offline() -> None:
    context.configure(
        url=database_connection_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section) or {}
    section["sqlalchemy.url"] = database_connection_url
    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
