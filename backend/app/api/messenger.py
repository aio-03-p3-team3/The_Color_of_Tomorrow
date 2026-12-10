"""Contracts for conversations, profiles, message history, and read receipts."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import status
from pydantic import BaseModel, Field, StringConstraints

from app.api.appointments import ProposalView
from app.api.contracts import (
    CharacterView,
    Command,
    Cursor,
    GameDateTime,
    PageSize,
    RequestBody,
    game_error_responses,
    game_router,
)
from app.api.errors import Error
from app.db.connection import GameDB
from app.domain import messenger

router = game_router("/game/sessions/{session_id}/messenger/conversations", "메신저")


class ConversationView(BaseModel):
    """Conversation state needed by the list and chat views."""

    id: UUID
    character: CharacterView
    last_item_summary: str | None = None
    last_item_at: GameDateTime | None = None
    unread_count: int
    input_status: Literal["available", "chat_window_closed", "pending_proposal", "unavailable"]


class ProfileMusicView(BaseModel):
    """The track shown on a character's public profile."""

    title: str
    artist: str
    audio_url: str | None = Field(
        default=None,
        description="재생 가능한 음원 URL. null이면 곡 정보만 표시합니다.",
    )


class ConversationProfileView(CharacterView):
    """The public profile of the NPC in the requested conversation."""

    background_url: str | None = Field(
        default=None,
        description="공개 배경 이미지 URL. null이면 기본 배경을 사용합니다.",
    )
    music: ProfileMusicView | None = Field(
        default=None,
        description="프로필 음악. null이면 곡 정보와 재생 조작을 숨깁니다.",
    )


class TextMessageView(BaseModel):
    """A player or NPC message in the conversation timeline."""

    kind: Literal["text"]
    id: UUID
    sent_at: GameDateTime
    sender: Literal["player", "npc"]
    text: str


class ProposalMessageView(BaseModel):
    """An appointment proposal in the conversation timeline."""

    kind: Literal["proposal"]
    id: UUID
    sent_at: GameDateTime
    proposal: ProposalView


class EventMessageView(BaseModel):
    """A link to the event being played in the conversation."""

    kind: Literal["event"]
    id: UUID
    sent_at: GameDateTime
    event_id: UUID
    title: str


class HistoryView(BaseModel):
    """One page of the conversation in chronological order."""

    conversation: ConversationView
    items: list[
        Annotated[
            TextMessageView | ProposalMessageView | EventMessageView, Field(discriminator="kind")
        ]
    ]
    next_cursor: str | None = None


class SendMessage(Command):
    """A natural-language message entered by the player."""

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class ReadMessages(RequestBody):
    """Mark the conversation read up to a specific timeline item."""

    last_read_message_id: UUID


@router.get(
    "",
    summary="대화 목록 조회",
    responses=game_error_responses(Error.SESSION_NOT_FOUND),
)
async def list_conversations(session_id: UUID, db: GameDB) -> list[ConversationView]:
    """최근 활동 순으로 대화 목록을 조회합니다. 대화 구간 밖에서도 열람할 수 있습니다."""
    return [
        ConversationView.model_validate(row)
        for row in await messenger.conversations(db, session_id)
    ]


@router.get(
    "/{conversation_id}/profile",
    summary="대화 상대 공개 프로필 조회",
    responses=game_error_responses(Error.SESSION_NOT_FOUND, Error.CONVERSATION_NOT_FOUND),
)
async def get_conversation_profile(
    session_id: UUID, conversation_id: UUID, db: GameDB
) -> ConversationProfileView:
    """
    요청한 세션의 대화 상대가 공개한 이름, 프로필 사진, 배경과 음악을 조회합니다.

    대화 구간 밖에서도 조회할 수 있습니다. 메시지 읽음 처리는 별도 API로 요청합니다.
    """
    return ConversationProfileView.model_validate(
        await messenger.profile(db, session_id, conversation_id)
    )


@router.get(
    "/{conversation_id}/messages",
    summary="대화 내역 조회",
    responses=game_error_responses(
        Error.SESSION_NOT_FOUND,
        Error.CONVERSATION_NOT_FOUND,
        Error.INVALID_CURSOR,
    ),
)
async def list_messages(
    session_id: UUID, conversation_id: UUID, db: GameDB, before: Cursor = None, limit: PageSize = 30
) -> HistoryView:
    """
    기본 요청은 최신 페이지를 반환합니다. 이전 내역은 next_cursor를 before로 보냅니다.

    각 페이지 내 항목은 오래된 순서이며, 조회만으로 읽음 처리하지 않습니다.
    """
    return HistoryView.model_validate(
        await messenger.history(db, session_id, conversation_id, before, limit)
    )


@router.post(
    "/{conversation_id}/messages",
    summary="메시지 전송",
    status_code=status.HTTP_201_CREATED,
    responses=game_error_responses(
        Error.SESSION_NOT_FOUND,
        Error.CONVERSATION_NOT_FOUND,
        Error.SESSION_NOT_PLAYABLE,
        Error.CHAT_WINDOW_CLOSED,
        Error.PENDING_PROPOSAL,
        Error.REQUEST_ID_REUSED,
    ),
)
async def send_message(
    session_id: UUID, conversation_id: UUID, request: SendMessage, db: GameDB
) -> TextMessageView:
    """
    마감 전에 서버에서 접수한 메시지를 저장합니다. 해당 대화의 미결 카드는 입력을 막습니다.

    NPC 응답은 마감 뒤에도 내역에 추가될 수 있습니다. 같은 client_request_id로 재시도하면
    저장했던 메시지를 반환합니다.
    """
    item = await messenger.send(
        db, session_id, conversation_id, request.client_request_id, request.text
    )
    return TextMessageView.model_validate(item)


@router.put(
    "/{conversation_id}/read",
    summary="대화 읽음 처리",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=game_error_responses(
        Error.SESSION_NOT_FOUND,
        Error.CONVERSATION_NOT_FOUND,
        Error.MESSAGE_NOT_FOUND,
    ),
)
async def mark_messages_read(
    session_id: UUID, conversation_id: UUID, request: ReadMessages, db: GameDB
) -> None:
    """해당 항목까지 읽음 처리합니다. 기존 읽음 위치보다 뒤로 이동하지 않습니다."""
    await messenger.mark_read(db, session_id, conversation_id, request.last_read_message_id)
