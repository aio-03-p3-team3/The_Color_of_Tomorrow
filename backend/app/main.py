"""FastAPI application entry point."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI

from app.api import (
    appointments,
    auth,
    calendar,
    date_planner,
    ending,
    events,
    game,
    health,
    messenger,
    notifications,
    sns,
)
from app.api.errors import register_error_handlers
from app.db.connection import database_url, engine_for
from app.settings import get_settings
from app.workflows.worker import run_worker


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Run the durable game worker alongside the configured API."""
    settings = get_settings()
    url = database_url(settings)
    if url is None:
        yield
        return
    worker = asyncio.create_task(run_worker(settings))
    try:
        yield
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker
        await engine_for(url).dispose()


app = FastAPI(
    title=get_settings().app_name,
    version="0.1.0",
    lifespan=lifespan,
    description=(
        "P0 게임 API 계약입니다. 인증 탭에서 고정 키로 JWT를 발급받고 Authorize에 입력하세요."
        " 오류 본문의 code로 분기하고 message를 표시할 수 있습니다."
    ),
)
register_error_handlers(app)

for router in (
    health.router,
    auth.router,
    game.router,
    messenger.router,
    appointments.router,
    date_planner.router,
    calendar.router,
    sns.router,
    notifications.router,
    game.day_router,
    events.router,
    ending.router,
):
    app.include_router(router, prefix="/api")
