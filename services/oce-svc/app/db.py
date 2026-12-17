"""Async engine and session for schema `oce` (R38). Tables come from Alembic (`make oce-migrate`), never at startup."""

from functools import lru_cache

from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from .config import settings

SCHEMA = "oce"


class Base(DeclarativeBase):
    metadata = MetaData(schema=SCHEMA)
    # Server defaults (created_at, updated_at, ids) come back with RETURNING, so reading a row after a commit
    # never needs a lazy load (impossible under asyncio).
    __mapper_args__ = {"eager_defaults": True}


@lru_cache
def engine() -> AsyncEngine:
    return create_async_engine(settings().database_url, pool_pre_ping=True, pool_size=5, max_overflow=10)


@lru_cache
def _maker() -> async_sessionmaker:
    return async_sessionmaker(engine(), expire_on_commit=False)


def Session():  # noqa: N802  (reads like the sessionmaker it wraps)
    return _maker()()
