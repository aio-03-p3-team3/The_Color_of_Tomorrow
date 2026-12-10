"""Contract for the public, read-only NPC feed."""

# ruff: noqa: ARG001
# Route parameters define the contract until the game service is connected.

from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.api.contracts import (
    CharacterView,
    Cursor,
    GameDateTime,
    PageSize,
    feature_pending,
    game_error_responses,
    game_router,
)
from app.api.errors import Error

router = game_router("/game/sessions/{session_id}/sns", "SNS")


class PostView(BaseModel):
    """A publication the NPC has chosen to make visible to the player."""

    id: UUID
    author: CharacterView
    published_at: GameDateTime
    text: str
    image_url: str | None = None
    category: Literal["daily", "date"]


class FeedView(BaseModel):
    """Public posts in reverse chronological order."""

    items: list[PostView]
    next_cursor: str | None = None


@router.get(
    "/posts",
    summary="SNS 공개 피드 조회",
    responses=game_error_responses(Error.SESSION_NOT_FOUND, Error.INVALID_CURSOR),
)
async def list_posts(session_id: UUID, cursor: Cursor = None, limit: PageSize = 30) -> FeedView:
    """대화 구간 밖에서도 NPC의 공개 게시물을 최신순으로 조회할 수 있습니다."""
    return feature_pending()
