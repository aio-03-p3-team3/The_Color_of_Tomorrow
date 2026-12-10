"""Session-scoped home notification and public SNS feeds."""

from datetime import datetime
from typing import Any
from uuid import UUID

from app.api.errors import ApiError, Error
from app.db.store import Store
from app.domain import cursors


def feed_position(cursor: str | None, scope: str) -> dict[str, object]:
    """Validate a cursor's time and ID for a keyset query."""
    if cursor is None:
        return {"at": None, "id": None}
    field, identifier = cursors.decode(cursor, scope, 2)
    try:
        timestamp = datetime.fromisoformat(field)
        if timestamp.tzinfo is not None:
            raise ApiError(Error.INVALID_CURSOR)
        return {"at": timestamp, "id": UUID(identifier)}
    except ValueError as exc:
        raise ApiError(Error.INVALID_CURSOR) from exc


async def notifications(db: Store, sid: UUID, cursor: str | None, limit: int) -> dict[str, Any]:
    """List home notifications without altering their read state."""
    await db.game(sid)
    scope = f"home:{sid}"
    position = feed_position(cursor, scope)
    rows = await db.all(
        """
        SELECT n.*, e.conversation_id AS event_room FROM game.notifications n
        LEFT JOIN game.story_events e ON (e.session_id,e.id)=(n.session_id,n.event_id)
        WHERE n.session_id=:sid AND (CAST(:at AS timestamp) IS NULL
            OR (n.occurred_at,n.id)<(:at,:id))
        ORDER BY n.occurred_at DESC,n.id DESC LIMIT :limit
        """,
        sid=sid,
        limit=limit + 1,
        **position,
    )
    items = []
    for row in rows[:limit]:
        target = (
            {
                "kind": "event",
                "event_id": row["event_id"],
                "conversation_id": row["event_room"],
            }
            if row["event_id"]
            else {"kind": "conversation", "conversation_id": row["conversation_id"]}
        )
        items.append({**row, "target": target, "is_read": row["read_at"] is not None})
    next_cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        next_cursor = cursors.encode(scope, last["occurred_at"], last["id"])
    return {"items": items, "next_cursor": next_cursor}


async def mark_notification(db: Store, sid: UUID, nid: UUID) -> None:
    """Mark the owned notification read without moving the conversation cursor."""
    await db.game(sid)
    await db.require(
        Error.NOTIFICATION_NOT_FOUND,
        """
        UPDATE game.notifications SET read_at=coalesce(read_at,:now)
        WHERE session_id=:sid AND id=:id RETURNING id
        """,
        now=db.now,
        sid=sid,
        id=nid,
    )


async def posts(db: Store, sid: UUID, cursor: str | None, limit: int) -> dict[str, Any]:
    """Read published posts only, ordered by game time and stable ID."""
    game = await db.game(sid)
    scope = f"sns:{sid}"
    position = feed_position(cursor, scope)
    rows = await db.all(
        """
        SELECT p.*, a.display_name, a.avatar_url FROM game.sns_posts p JOIN game.session_actors a
          ON (a.session_id,a.id)=(p.session_id,p.author_actor_id)
        WHERE p.session_id=:sid AND p.published_at <= :game_time
            AND (CAST(:at AS timestamp) IS NULL OR (p.published_at,p.id)<(:at,:id))
        ORDER BY p.published_at DESC,p.id DESC LIMIT :limit
        """,
        sid=sid,
        game_time=game["game_time"],
        limit=limit + 1,
        **position,
    )
    items = [
        {
            **row,
            "author": {
                "id": row["author_actor_id"],
                "name": row["display_name"],
                "avatar_url": row["avatar_url"],
            },
        }
        for row in rows[:limit]
    ]
    next_cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        next_cursor = cursors.encode(scope, last["published_at"], last["id"])
    return {"items": items, "next_cursor": next_cursor}
