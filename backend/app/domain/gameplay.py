"""Persist the game clock, session creation, and day transitions."""

from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from sqlalchemy.engine import RowMapping

from app.api.errors import ApiError, Error
from app.db.store import Store
from app.domain import scenes
from app.domain.memories import queue_reflection

STORY_START = date(2026, 12, 19)
STORY_END = date(2026, 12, 25)
CHAT_HOUR = 18
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


async def create_game(db: Store, request_id: UUID) -> dict[str, Any]:
    """Create the complete initial save exactly once."""
    sid = uuid4()
    created = await db.one(
        """
        INSERT INTO game.game_sessions (id, client_request_id, current_game_date, game_time, phase)
        VALUES (:sid,:key,:day,:at,'preparing')
        ON CONFLICT (client_request_id) DO NOTHING RETURNING *
        """,
        sid=sid,
        key=request_id,
        day=STORY_START,
        at=datetime.combine(STORY_START, time.min),
    )
    if created is None:
        existing = await db.require(
            Error.INTERNAL_ERROR,
            "SELECT id FROM game.game_sessions WHERE client_request_id=:key",
            key=request_id,
        )
        return await home(db, existing["id"])

    await create_day(db, sid, STORY_START)
    player = await db.insert(
        "game.session_actors", id=uuid4(), session_id=sid, kind="player", display_name="나"
    )
    for character in await db.all("SELECT * FROM game.character_definitions ORDER BY code"):
        npc = await db.insert(
            "game.session_actors",
            id=uuid4(),
            session_id=sid,
            kind="npc",
            definition_id=character["id"],
            **{
                field: character[field]
                for field in (
                    "display_name",
                    "avatar_url",
                    "profile_background_url",
                    "profile_music_title",
                    "profile_music_artist",
                    "profile_music_url",
                    "public_preferences",
                )
            },
            identity=Jsonb(character["identity"]),
            base_routine=Jsonb(character["base_routine"]),
        )
        await db.insert("game.conversations", id=uuid4(), session_id=sid, npc_actor_id=npc["id"])
        await db.insert("game.npc_states", session_id=sid, npc_actor_id=npc["id"])
        await db.insert(
            "game.npc_relationships",
            session_id=sid,
            npc_actor_id=npc["id"],
            target_actor_id=player["id"],
            trust="forming",
            closeness="acquaintance",
            intent="undecided",
        )
    await db.queue(sid, "prepare", str(STORY_START), day=str(STORY_START))
    return await session_view(db, created)


async def create_day(db: Store, sid: UUID, day: date) -> None:
    """Create one day and its authored default conversation window."""
    await db.insert("game.game_days", session_id=sid, game_date=day, status="preparing")
    await db.insert(
        "game.chat_windows",
        id=uuid4(),
        session_id=sid,
        game_date=day,
        start_hour=CHAT_HOUR,
        status="scheduled",
    )


async def window_for(db: Store, game: RowMapping) -> RowMapping | None:
    """Read the open, next scheduled, or last closed window of the day."""
    return await db.one(
        """
        SELECT * FROM game.chat_windows WHERE session_id=:sid AND game_date=:day
        ORDER BY CASE status WHEN 'open' THEN 0 WHEN 'scheduled' THEN 1 ELSE 2 END,
            CASE WHEN status='closed' THEN -start_hour ELSE start_hour END LIMIT 1
        """,
        sid=game["id"],
        day=game["current_game_date"],
    )


def window_start(window: RowMapping) -> datetime:
    """Convert an integer hour into the persisted day's game time."""
    return datetime.combine(window["game_date"], time(window["start_hour"]))


async def session_view(db: Store, game: RowMapping) -> dict[str, Any]:
    """Build the home response from authoritative dates and stored deadlines."""
    window = await window_for(db, game)
    chat = (
        None
        if window is None
        else {
            "status": window["status"],
            "game_starts_at": window_start(window),
            "game_ends_at": window_start(window) + HOUR,
            "closes_at": window["closes_at"],
        }
    )
    unread = await db.count(
        "SELECT count(*) FROM game.notifications WHERE session_id=:sid AND read_at IS NULL",
        sid=game["id"],
    )
    return {
        "id": game["id"],
        "phase": game["phase"],
        "game_date": game["current_game_date"],
        "game_time": game["game_time"],
        "server_now": db.now,
        "chat_window": chat,
        "unread_notification_count": unread,
        "active_event_id": game["active_event_id"],
    }


async def due_event(
    db: Store, sid: UUID, horizon: datetime, boundary: datetime
) -> RowMapping | None:
    """Select the next scheduled event in game-time and insertion order."""
    return await db.one(
        """
        SELECT * FROM game.story_events WHERE session_id=:sid AND status='scheduled'
            AND kind <> 'ending' AND occurs_at <= :horizon AND occurs_at < :boundary
        ORDER BY occurs_at,event_order LIMIT 1
        """,
        sid=sid,
        horizon=horizon,
        boundary=boundary,
    )


async def expire_proposals(db: Store, sid: UUID, at: datetime) -> None:
    """Expire unanswered proposals before their conversation is used again."""
    await db.execute(
        """
        UPDATE game.appointment_proposals SET status='expired',
            expiration_reason='start_time_passed'
        WHERE session_id=:sid AND status='pending' AND starts_at <= :at
        """,
        sid=sid,
        at=at,
    )


async def advance(db: Store, game: RowMapping) -> RowMapping:
    """Advance through the current window and the following same-day events."""
    if game["phase"] != "playing":
        return game
    sid = game["id"]
    boundary = datetime.combine(game["current_game_date"] + DAY, time.min)
    while True:
        window = await window_for(db, game)
        scheduled = window is not None and window["status"] == "scheduled"
        opened = window is not None and window["status"] == "open"
        target = window_target(db.now, window, boundary)
        event = await due_event(db, sid, target, boundary)
        if event is not None:
            await expire_proposals(db, sid, event["occurs_at"])
            if await scenes.activate(db, event):
                return await db.game(sid)
            continue
        if scheduled:
            opened_at = db.now
            await db.execute(
                """
                UPDATE game.chat_windows SET status='open', opened_at=:now, closes_at=:ends
                    WHERE id=:id
                """,
                now=opened_at,
                ends=opened_at + HOUR,
                id=window["id"],
            )
            await on_open(db, sid, window["id"])
        closed_now = opened and db.now >= window["closes_at"]
        if closed_now:
            await db.execute(
                "UPDATE game.chat_windows SET status='closed' WHERE id=:id", id=window["id"]
            )
        if scheduled or opened:
            await db.execute(
                "UPDATE game.game_sessions SET game_time=greatest(game_time,:at) WHERE id=:id",
                at=target,
                id=sid,
            )
            await expire_proposals(db, sid, target)
        game = await db.game(sid)
        if not closed_now:
            return game


def window_target(now: datetime, window: RowMapping | None, boundary: datetime) -> datetime:
    """Calculate the furthest reachable game time in the current window."""
    if window is None or window["status"] == "closed":
        return boundary
    start = window_start(window)
    if window["status"] == "scheduled":
        return start
    return start + min(HOUR, max(timedelta(), now - window["opened_at"]))


async def on_open(db: Store, sid: UUID, window: UUID) -> None:
    """Wake deferred replies and schedule one proactive contact per NPC."""
    await db.execute(
        """
        UPDATE integration.game_jobs SET status='queued', run_after=:now
        WHERE session_id=:sid AND kind='reply' AND status='waiting'
        """,
        now=db.now,
        sid=sid,
    )
    for row in await db.all("SELECT id FROM game.conversations WHERE session_id=:sid", sid=sid):
        await db.queue(
            sid,
            "proactive",
            f"{window}:{row['id']}",
            room=str(row["id"]),
            window=str(window),
        )


async def home(db: Store, sid: UUID) -> dict[str, Any]:
    """Advance due state and return the latest home view."""
    return await session_view(db, await advance(db, await db.game(sid, lock=True)))


async def require_chat(db: Store, game: RowMapping) -> RowMapping:
    """Validate that the request was received inside a playing window."""
    if game["phase"] != "playing":
        raise ApiError(Error.SESSION_NOT_PLAYABLE)
    window = await window_for(db, game)
    if (
        window
        and window["status"] == "open"
        and window["opened_at"] <= db.now < window["closes_at"]
    ):
        return window
    raise ApiError(Error.CHAT_WINDOW_CLOSED)


async def day_view(db: Store, sid: UUID, day: date) -> dict[str, Any]:
    """Read the stored outcome of a day-end request."""
    row = await db.require(
        Error.DAY_MISMATCH,
        """
        SELECT * FROM game.game_days WHERE session_id=:sid AND game_date=:day AND end_status
            IS NOT NULL
        """,
        sid=sid,
        day=day,
    )
    return {
        "game_date": day,
        "status": row["end_status"],
        "event_id": row["blocking_event_id"],
        "next_date": row["next_date"],
    }


async def end_day(db: Store, sid: UUID, day: date) -> dict[str, Any]:
    """Record day closure and advance to an event or the next preparation step."""
    game = await db.game(sid, lock=True)
    row = await db.require(
        Error.DAY_MISMATCH,
        "SELECT * FROM game.game_days WHERE session_id=:sid AND game_date=:day",
        sid=sid,
        day=day,
    )
    if row["end_status"] is not None:
        return await day_view(db, sid, day)
    if day != game["current_game_date"]:
        raise ApiError(Error.DAY_MISMATCH)
    if game["phase"] not in {"playing", "event"}:
        raise ApiError(Error.SESSION_NOT_PLAYABLE)
    await db.execute(
        "UPDATE game.chat_windows SET status='closed' WHERE session_id=:sid AND status='open'",
        sid=sid,
    )
    if game["active_event_id"]:
        await block_day(db, sid, day, game["active_event_id"])
    else:
        await finish_day(db, sid, day)
    return await day_view(db, sid, day)


async def block_day(db: Store, sid: UUID, day: date, event: UUID) -> None:
    """Tie a day-end operation to the scene currently holding it."""
    await db.execute(
        """
        UPDATE game.game_days SET end_status='waiting_for_event', blocking_event_id=:event
        WHERE session_id=:sid AND game_date=:day
        """,
        event=event,
        sid=sid,
        day=day,
    )


async def finish_day(db: Store, sid: UUID, day: date) -> None:
    """Resolve remaining same-day events and schedule preparation or the ending."""
    boundary = datetime.combine(day + DAY, time.min)
    event = await due_event(db, sid, boundary, boundary)
    while event is not None:
        if await scenes.activate(db, event):
            await block_day(db, sid, day, event["id"])
            return
        event = await due_event(db, sid, boundary, boundary)
    await expire_proposals(db, sid, boundary)
    for npc in await db.all(
        "SELECT npc_actor_id FROM game.npc_states WHERE session_id=:sid", sid=sid
    ):
        await queue_reflection(db, sid, npc["npc_actor_id"], force=True)
    await db.execute(
        """
        UPDATE game.game_days SET status='closed', end_status='processing', blocking_event_id=NULL
        WHERE session_id=:sid AND game_date=:day
        """,
        sid=sid,
        day=day,
    )
    await db.execute(
        "UPDATE game.game_sessions SET phase='ending_day', active_event_id=NULL WHERE id=:sid",
        sid=sid,
    )
    if day >= STORY_END:
        current = await db.game(sid)
        ending = await scenes.schedule_event(
            db,
            sid,
            "ending",
            max(current["game_time"], boundary - timedelta(seconds=1)),
        )
        await scenes.activate(db, ending)
        await db.execute(
            "UPDATE game.game_days SET end_status='ending_ready' "
            "WHERE session_id=:sid AND game_date=:day",
            sid=sid,
            day=day,
        )
    else:
        next_day = day + DAY
        await create_day(db, sid, next_day)
        await db.queue(sid, "prepare", str(next_day), day=str(next_day), previous=str(day))


async def start_day(db: Store, sid: UUID, day: date) -> dict[str, Any]:
    """Enter a prepared day once and resume its game clock."""
    game = await db.game(sid, lock=True)
    row = await db.require(
        Error.DAY_NOT_READY,
        "SELECT * FROM game.game_days WHERE session_id=:sid AND game_date=:day",
        sid=sid,
        day=day,
    )
    if day <= game["current_game_date"] and row["status"] in {"playing", "closed"}:
        return await session_view(db, await advance(db, game))
    if (
        game["phase"] != "day_ready"
        or row["status"] != "ready"
        or day != game["current_game_date"] + DAY
    ):
        raise ApiError(Error.DAY_NOT_READY)
    await db.execute(
        "UPDATE game.game_days SET status='playing' WHERE session_id=:sid AND game_date=:day",
        sid=sid,
        day=day,
    )
    await db.execute(
        """
        UPDATE game.game_sessions SET phase='playing', current_game_date=:day, game_time=:at
        WHERE id=:sid
        """,
        sid=sid,
        day=day,
        at=datetime.combine(day, time.min),
    )
    return await session_view(db, await advance(db, await db.game(sid)))


async def continue_event(
    db: Store, sid: UUID, eid: UUID, *, ending: bool = False
) -> dict[str, Any]:
    """Complete a resolved event and resume the appropriate progression."""
    game = await db.game(sid, lock=True)
    event = await scenes.event_row(db, sid, eid)
    if (event["kind"] == "ending") != ending:
        raise ApiError(Error.EVENT_NOT_FOUND)
    if event["status"] == "completed":
        return await session_view(db, game)
    if event["status"] != "resolved" or game["active_event_id"] != eid:
        raise ApiError(Error.ENDING_NOT_READY if ending else Error.EVENT_RESULT_NOT_READY)
    await db.execute("UPDATE game.story_events SET status='completed' WHERE id=:id", id=eid)
    if event["proposal_id"]:
        await db.execute(
            "UPDATE game.appointment_proposals SET status='completed' WHERE id=:id",
            id=event["proposal_id"],
        )
    await db.execute(
        "UPDATE game.game_sessions SET phase=:phase, active_event_id=NULL WHERE id=:sid",
        phase="finished" if ending else "playing",
        sid=sid,
    )
    day = game["current_game_date"]
    waiting = await db.one(
        "SELECT 1 FROM game.game_days WHERE session_id=:sid AND "
        "game_date=:day AND blocking_event_id=:eid",
        sid=sid,
        day=day,
        eid=eid,
    )
    if waiting:
        await finish_day(db, sid, day)
    return await session_view(db, await advance(db, await db.game(sid)))


async def ending_row(db: Store, sid: UUID) -> RowMapping:
    """Find the one final episode for a session."""
    return await db.require(
        Error.ENDING_NOT_FOUND,
        "SELECT * FROM game.story_events WHERE session_id=:sid "
        "AND kind='ending' AND status <> 'scheduled'",
        sid=sid,
    )
