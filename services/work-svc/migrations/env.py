"""Alembic env: async engine, schema `work`, metadata from app.models."""

import asyncio
from logging.config import fileConfig

from alembic import context
from app import models  # noqa: F401  (registers every table)
from app.db import Base, engine
from app.models import SCHEMA
from sqlalchemy import text

if context.config.config_file_name:
    fileConfig(context.config.config_file_name)


def include_name(name, type_, parent_names):
    return parent_names.get("schema_name") == SCHEMA if type_ == "table" else True


def run(conn) -> None:
    context.configure(
        connection=conn,
        target_metadata=Base.metadata,
        include_schemas=True,
        include_name=include_name,
        version_table_schema=SCHEMA,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def main() -> None:
    async with engine.connect() as conn:
        await conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
        await conn.commit()
        await conn.run_sync(run)
    await engine.dispose()


asyncio.run(main())
