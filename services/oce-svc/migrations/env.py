"""Alembic env for oce-svc: async engine as role `oce`, schema `oce` only (R38)."""

import asyncio
from logging.config import fileConfig

from alembic import context
from app import models  # noqa: F401  (registers every table)
from app.db import SCHEMA, Base, engine

if context.config.config_file_name:
    fileConfig(context.config.config_file_name)


def include_name(name, type_, parent_names):
    return parent_names.get("schema_name") == SCHEMA if type_ == "table" else True


def run(conn) -> None:
    conn.dialect.default_schema_name = "public"  # cached at first connect, before the SET in main()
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
    eng = engine()
    async with eng.connect() as conn:  # schema `oce` is made by scripts/oce-db.sh (owned by role oce)
        # Role oce defaults to search_path oce; autogenerate would then reflect our tables as schema-less and see
        # them as missing. Reflect from public so `oce` is compared by name (migrations always name the schema).
        await conn.exec_driver_sql("SET search_path TO public")
        await conn.commit()
        await conn.run_sync(run)
    await eng.dispose()


asyncio.run(main())
