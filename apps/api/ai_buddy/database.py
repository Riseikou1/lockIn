from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .config import Settings


def pool_for(settings: Settings) -> AsyncConnectionPool:
    return connection_pool(settings.database_url.get_secret_value(), 8)


def connection_pool(url: str, maximum: int) -> AsyncConnectionPool:
    return AsyncConnectionPool(
        url, min_size=0, max_size=maximum, timeout=5, open=False,
        kwargs={"row_factory": dict_row, "prepare_threshold": None, "connect_timeout": 5},
    )


@asynccontextmanager
async def scoped(pool: AsyncConnectionPool, owner: UUID) -> AsyncIterator[AsyncConnection]:
    async with pool.connection() as conn:
        await conn.execute("select set_config('ai_buddy.owner_id', %s, true)", (str(owner),))
        await conn.execute("set local lock_timeout = '8s'")
        await conn.execute("set local statement_timeout = '15s'")
        yield conn


async def one(conn: AsyncConnection, query: str, params: tuple = ()) -> dict | None:
    return await (await conn.execute(query, params)).fetchone()


async def many(conn: AsyncConnection, query: str, params: tuple = ()) -> list[dict]:
    return await (await conn.execute(query, params)).fetchall()
