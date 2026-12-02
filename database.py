"""Shared PostgreSQL connection setup."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from pgvector.psycopg import register_vector_async
from psycopg import AsyncConnection


@asynccontextmanager
async def connect_database(dsn: str) -> AsyncGenerator[AsyncConnection]:
    """Open an autocommit connection with pgvector support."""
    async with await AsyncConnection.connect(dsn, autocommit=True) as connection:
        await register_vector_async(connection)
        yield connection
