"""Postgres checkpointer setup using the project's existing DATABASE_URL."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from config import get_settings


def saver_conninfo(url: str | None = None) -> str | None:
    """Convert the SQLAlchemy URL into the plain libpq DSN psycopg expects."""
    database_url = url if url is not None else get_settings().DATABASE_URL
    if not database_url:
        return None
    return (
        database_url.replace("postgresql+psycopg://", "postgresql://", 1)
        .replace("postgresql+asyncpg://", "postgresql://", 1)
    )


@asynccontextmanager
async def open_checkpointer() -> AsyncIterator[AsyncPostgresSaver]:
    """Open and initialize the LangGraph tables in the existing project database."""
    conninfo = saver_conninfo()
    if conninfo is None:
        raise RuntimeError("DATABASE_URL is required for the Postgres graph checkpointer.")
    async with AsyncPostgresSaver.from_conn_string(conninfo) as checkpointer:
        await checkpointer.setup()
        yield checkpointer
