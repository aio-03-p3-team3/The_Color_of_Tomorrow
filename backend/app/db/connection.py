"""Configure request and worker transactions with SQLAlchemy."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy import URL, make_url
from sqlalchemy.exc import DisconnectionError, OperationalError
from sqlalchemy.exc import TimeoutError as DatabaseTimeout
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from app.api.errors import ApiError, Error
from app.db.store import Store
from app.settings import Settings, get_settings


def database_url(settings: Settings) -> URL | None:
    """Resolve direct and Compose connections without interpolating passwords."""
    if settings.database_url is not None:
        return make_url(settings.database_url.get_secret_value())
    if settings.db_host is None:
        return None
    return URL.create(
        "postgresql+psycopg",
        username=settings.app_db_user,
        password=settings.app_db_password.get_secret_value(),
        host=settings.db_host,
        port=settings.db_port,
        database=settings.postgres_db,
    )


@lru_cache
def engine_for(url: URL) -> AsyncEngine:
    """Share the connection pool between requests and work in the same process."""
    return create_async_engine(url, pool_pre_ping=True)


@asynccontextmanager
async def transaction(settings: Settings) -> AsyncIterator[Store]:
    """Commit one unit of work and roll it back on error."""
    url = database_url(settings)
    if url is None:
        raise ApiError(Error.SERVICE_UNAVAILABLE)
    engine = engine_for(url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions.begin() as session:
        yield Store(session)


async def request_store(
    settings: Annotated[Settings, Depends(get_settings)],
) -> AsyncIterator[Store]:
    """Provide a transactional store to authenticated game routes."""
    if database_url(settings) is None:
        yield Store(None)
        return
    try:
        async with transaction(settings) as store:
            yield store
    except (DisconnectionError, OperationalError, DatabaseTimeout) as exc:
        raise ApiError(Error.SERVICE_UNAVAILABLE) from exc


GameDB = Annotated[Store, Depends(request_store, scope="function")]
