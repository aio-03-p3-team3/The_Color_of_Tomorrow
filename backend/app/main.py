"""FastAPI application entry point."""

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
from app.settings import get_settings

app = FastAPI(
    title=get_settings().app_name,
    version="0.1.0",
    description=(
        "P0 게임 API 계약입니다. 인증 탭에서 고정 키로 JWT를 발급받고 Authorize에 입력하세요."
        " 게임 로직 연결 전에는 유효한 게임 요청이 501 FEATURE_NOT_IMPLEMENTED를 반환합니다."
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
