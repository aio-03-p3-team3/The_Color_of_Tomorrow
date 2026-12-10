"""Persist and retrieve the conversation timeline and read cursors."""

from typing import Any
from uuid import UUID

from sqlalchemy.engine import RowMapping

from app.api.errors import ApiError, Error
from app.db.store import Store, character_view
from app.domain import appointments, cursors, gameplay
from app.domain.memories import add_memory, queue_reflection


def text_view(item: RowMapping, sender: str) -> dict[str, Any]:
    """Return the message fields shared by history and the send response."""
    return {
        "kind": "text",
        "sender": sender,
        "id": item["id"],
        "sent_at": item["sent_at"],
        "text": item["text"],
    }


async def room_view(db: Store, game: RowMapping, room: RowMapping) -> dict[str, Any]:
    """Summarize the most recent activity and current input state."""
    sid, cid = game["id"], room["conversation_id"]
    pending = await appointments.pending(db, sid, cid)
    window = await gameplay.window_for(db, game)
    if game["phase"] != "playing":
        status = "unavailable"
    elif pending:
        status = "pending_proposal"
    elif window is None or window["status"] != "open" or db.now >= window["closes_at"]:
        status = "chat_window_closed"
    else:
        status = "available"
    last = await db.one(
        """
        SELECT i.*, e.title AS event_title, p.proposed_by
        FROM game.conversation_items i
        LEFT JOIN game.story_events e ON (e.session_id,e.id)=(i.session_id,i.event_id)
        LEFT JOIN game.appointment_proposals p ON (p.session_id,p.id)=(i.session_id,i.proposal_id)
        WHERE i.session_id=:sid AND i.conversation_id=:cid ORDER BY i.seq DESC LIMIT 1
        """,
        sid=sid,
        cid=cid,
    )
    summary = None
    if last is not None:
        if last["kind"] == "proposal":
            summary = (
                "약속을 제안했어요."
                if last["proposed_by"] == "player"
                else f"{room['display_name']}이 새 약속을 제안했어요."
            )
        else:
            summary = last["text"] if last["kind"] == "text" else last["event_title"]
    unread = await db.count(
        """
        SELECT count(*) FROM game.conversation_items i
        LEFT JOIN game.appointment_proposals p ON (p.session_id,p.id)=(i.session_id,i.proposal_id)
        WHERE i.session_id=:sid AND i.conversation_id=:cid AND i.seq > :seq
            AND (i.sender_actor_id=:npc OR i.kind='event' OR p.proposed_by='npc')
        """,
        sid=sid,
        cid=cid,
        seq=room["last_read_seq"] or 0,
        npc=room["npc_actor_id"],
    )
    return {
        "id": cid,
        "character": character_view(room),
        "last_item_summary": summary,
        "last_item_at": last["sent_at"] if last else None,
        "unread_count": unread,
        "input_status": status,
    }


async def conversations(db: Store, sid: UUID) -> list[dict[str, Any]]:
    """List conversations by latest activity."""
    game = await gameplay.advance(db, await db.game(sid, lock=True))
    rooms = await db.all(
        """
        SELECT c.id FROM game.conversations c LEFT JOIN game.conversation_items i
          ON (i.session_id,i.conversation_id)=(c.session_id,c.id)
        WHERE c.session_id=:sid GROUP BY c.id ORDER BY max(i.sent_at) DESC NULLS LAST,c.id
        """,
        sid=sid,
    )
    return [await room_view(db, game, await db.room(sid, row["id"])) for row in rooms]


async def profile(db: Store, sid: UUID, cid: UUID) -> dict[str, Any]:
    """Read the public, session-owned snapshot of the NPC profile."""
    await db.game(sid)
    room = await db.room(sid, cid)
    music = None
    if room["profile_music_title"]:
        music = {
            "title": room["profile_music_title"],
            "artist": room["profile_music_artist"],
            "audio_url": room["profile_music_url"],
        }
    return {
        **character_view(room),
        "background_url": room["profile_background_url"],
        "music": music,
    }


async def history(
    db: Store, sid: UUID, cid: UUID, before: str | None, limit: int
) -> dict[str, Any]:
    """Page backwards while displaying messages in chronological order."""
    game = await gameplay.advance(db, await db.game(sid, lock=True))
    room = await db.room(sid, cid)
    scope = f"messages:{sid}:{cid}"
    position = None
    if before:
        try:
            position = int(cursors.decode(before, scope, 1)[0])
        except ValueError as exc:
            raise ApiError(Error.INVALID_CURSOR) from exc
        if not 0 < position <= 2**63 - 1:
            raise ApiError(Error.INVALID_CURSOR)
    rows = await db.all(
        """
        SELECT i.*, e.title AS event_title FROM game.conversation_items i
        LEFT JOIN game.story_events e ON (e.session_id,e.id)=(i.session_id,i.event_id)
        WHERE i.session_id=:sid AND i.conversation_id=:cid
            AND (CAST(:position AS bigint) IS NULL OR i.seq < :position)
        ORDER BY i.seq DESC LIMIT :limit
        """,
        sid=sid,
        cid=cid,
        position=position,
        limit=limit + 1,
    )
    items = []
    for row in reversed(rows[:limit]):
        if row["kind"] == "text":
            items.append(
                text_view(row, "npc" if row["sender_actor_id"] == room["id"] else "player")
            )
        elif row["kind"] == "proposal":
            card = await appointments.proposal(db, sid, row["proposal_id"])
            items.append({**row, "proposal": await appointments.view(db, game, card)})
        else:
            items.append({**row, "title": row["event_title"]})
    return {
        "conversation": await room_view(db, game, room),
        "items": items,
        "next_cursor": cursors.encode(scope, rows[limit - 1]["seq"]) if len(rows) > limit else None,
    }


async def send(db: Store, sid: UUID, cid: UUID, key: UUID, text: str) -> dict[str, Any]:
    """Persist a player message and NPC observation before queuing a reply."""
    game = await db.game(sid, lock=True)
    room = await db.room(sid, cid)
    digest = appointments.request_hash("message", cid, text)
    existing = await db.one(
        "SELECT * FROM game.conversation_items WHERE session_id=:sid AND client_request_id=:key",
        sid=sid,
        key=key,
    )
    if existing:
        if existing["request_hash"] != digest:
            raise ApiError(Error.REQUEST_ID_REUSED)
        return text_view(existing, "player")
    if await db.one(
        "SELECT 1 FROM game.appointment_proposals WHERE session_id=:sid AND client_request_id=:key",
        sid=sid,
        key=key,
    ):
        raise ApiError(Error.REQUEST_ID_REUSED)
    game = await gameplay.advance(db, game)
    window = await gameplay.require_chat(db, game)
    if await appointments.pending(db, sid, cid):
        raise ApiError(Error.PENDING_PROPOSAL)
    player = await db.player(sid)
    item = await db.add_item(
        sid,
        cid,
        kind="text",
        sent_at=game["game_time"],
        sender_actor_id=player,
        text=text,
        chat_window_id=window["id"],
        received_at=db.now,
        client_request_id=key,
        request_hash=digest,
    )
    npc = room["npc_actor_id"]
    await add_memory(
        db,
        sid,
        npc,
        f"received:{item['id']}",
        kind="observation",
        statement_kind="fact",
        content="플레이어에게 메시지를 받았다.",
        importance=1,
        observed_at=item["sent_at"],
        source_item_id=item["id"],
    )
    await add_memory(
        db,
        sid,
        npc,
        f"claim:{item['id']}",
        kind="observation",
        statement_kind="reported_claim",
        content=text,
        importance=5,
        observed_at=item["sent_at"],
        source_item_id=item["id"],
    )
    await db.queue(sid, "reply", str(item["id"]), room=str(cid), item=str(item["id"]))
    await queue_reflection(db, sid, npc)
    return text_view(item, "player")


async def mark_read(db: Store, sid: UUID, cid: UUID, message_id: UUID) -> None:
    """Move the room's read cursor forwards."""
    await db.game(sid, lock=True)
    await db.room(sid, cid)
    row = await db.require(
        Error.MESSAGE_NOT_FOUND,
        "SELECT seq FROM game.conversation_items WHERE "
        "session_id=:sid AND conversation_id=:cid AND id=:id",
        sid=sid,
        cid=cid,
        id=message_id,
    )
    await db.execute(
        "UPDATE game.conversations SET last_read_seq=greatest(last_read_seq,:seq) WHERE id=:cid",
        seq=row["seq"],
        cid=cid,
    )


async def send_npc(
    db: Store,
    game: RowMapping,
    room: RowMapping,
    text: str,
    *,
    reply_to: UUID | None,
) -> None:
    """Append an NPC reply and a home notification in one transaction."""
    sid, at = game["id"], game["game_time"]
    cid = room["conversation_id"]
    item = await db.add_item(
        sid,
        cid,
        kind="text",
        sent_at=at,
        sender_actor_id=room["id"],
        text=text,
        reply_to_item_id=reply_to,
    )
    await db.notify(
        sid,
        at,
        f"{room['display_name']}에게 새 메시지가 왔어요.",
        f"message:{item['id']}",
        conversation_id=cid,
    )
