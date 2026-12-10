"""Validate proposals, reserve both participants, and create appointment events."""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.engine import RowMapping

from app.api.errors import ApiError, Error
from app.db.store import Store, character_view
from app.domain import gameplay, scenes

HOURS_PER_DAY = 24
MIDDAY = 12
CANDIDATE_LIMIT = 3

PROPOSAL_SQL = """
    SELECT p.*, e.id AS event_id, c.npc_actor_id AS actor_id
    FROM game.appointment_proposals p
    JOIN game.conversations c ON (c.session_id,c.id)=(p.session_id,p.conversation_id)
    LEFT JOIN game.story_events e ON (e.session_id,e.proposal_id)=(p.session_id,p.id)
"""


@dataclass(frozen=True)
class MeetingSlot:
    """A validated time and venue with an optional activity."""

    starts_at: datetime
    place: str
    activity: str | None = None


def request_hash(action: str, conversation_id: UUID, body: object) -> bytes:
    """Fingerprint the full scope and normalized request body for replay."""
    payload = json.dumps([action, str(conversation_id), body], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode()).digest()


async def proposal(db: Store, sid: UUID, pid: UUID) -> RowMapping:
    """Load an appointment card and its eventual event."""
    return await db.require(
        Error.PROPOSAL_NOT_FOUND,
        PROPOSAL_SQL + " WHERE p.session_id=:sid AND p.id=:pid",
        sid=sid,
        pid=pid,
    )


async def view(db: Store, game: RowMapping, card: RowMapping) -> dict[str, Any]:
    """Expose the current public state of a proposal."""
    room = await db.room(game["id"], card["conversation_id"])
    window = await gameplay.window_for(db, game)
    can_respond = (
        card["status"] == "pending"
        and card["proposed_by"] == "npc"
        and game["phase"] == "playing"
        and window is not None
        and window["status"] == "open"
        and window["opened_at"] <= db.now < window["closes_at"]
    )
    return {**card, "character": character_view(room), "can_respond": can_respond}


async def pending(db: Store, sid: UUID, cid: UUID) -> bool:
    """Check the room-specific card lock."""
    return (
        await db.one(
            """
        SELECT 1 FROM game.appointment_proposals
        WHERE session_id=:sid AND conversation_id=:cid AND status='pending'
        """,
            sid=sid,
            cid=cid,
        )
        is not None
    )


async def available(db: Store, room: RowMapping, starts: datetime) -> bool:
    """Check committed reservations and the NPC's current or base plan."""
    if starts.date() > gameplay.STORY_END:
        return False
    sid, npc = room["session_id"], room["npc_actor_id"]
    conflicting = await db.one(
        """
        SELECT 1 FROM game.appointment_reservations r JOIN game.session_actors a
          ON (a.session_id,a.id)=(r.session_id,r.actor_id)
        WHERE r.session_id=:sid AND r.starts_at=:starts AND (a.kind='player' OR a.id=:npc) LIMIT 1
        """,
        sid=sid,
        starts=starts,
        npc=npc,
    )
    if conflicting:
        return False
    plan = await db.one(
        """
        SELECT s.can_meet FROM game.npc_day_plans p JOIN game.npc_plan_slots s
          ON (s.session_id,s.plan_id)=(p.session_id,p.id)
        WHERE p.session_id=:sid AND p.npc_actor_id=:npc AND p.game_date=:day
            AND p.is_current AND s.hour=:hour
        """,
        sid=sid,
        npc=npc,
        day=starts.date(),
        hour=starts.hour,
    )
    if plan:
        return plan["can_meet"]
    routine = room["base_routine"]
    return (
        routine["wake_at"] <= starts.hour < routine["sleep_from"]
        and starts.hour not in routine["busy_hours"]
    )


async def add_proposal(
    db: Store,
    room: RowMapping,
    game_at: datetime,
    slot: MeetingSlot,
    *,
    proposed_by: str,
    **request: object,
) -> UUID:
    """Make a proposal part of the room timeline."""
    sid, cid, pid = room["session_id"], room["conversation_id"], uuid4()
    await db.insert(
        "game.appointment_proposals",
        id=pid,
        session_id=sid,
        conversation_id=cid,
        starts_at=slot.starts_at,
        place=slot.place,
        activity=slot.activity,
        proposed_by=proposed_by,
        status="pending",
        **request,
    )
    await db.add_item(sid, cid, kind="proposal", sent_at=game_at, proposal_id=pid)
    if proposed_by == "player":
        await db.queue(sid, "proposal", str(pid), proposal=str(pid))
    else:
        await db.notify(
            sid,
            game_at,
            f"{room['display_name']}에게 약속 제안이 왔어요.",
            f"proposal:{pid}",
            conversation_id=cid,
        )
    return pid


async def create_player_proposal(
    db: Store,
    sid: UUID,
    cid: UUID,
    key: UUID,
    details: dict[str, Any],
) -> dict[str, Any]:
    """Validate and replay an authenticated player proposal."""
    game = await db.game(sid, lock=True)
    room = await db.room(sid, cid)
    digest = request_hash("proposal", cid, details)
    existing = await db.one(
        "SELECT * FROM game.appointment_proposals WHERE session_id=:sid AND client_request_id=:key",
        sid=sid,
        key=key,
    )
    if existing:
        if existing["request_hash"] != digest:
            raise ApiError(Error.REQUEST_ID_REUSED)
        return await view(
            db, await gameplay.advance(db, game), await proposal(db, sid, existing["id"])
        )
    if await db.one(
        "SELECT 1 FROM game.conversation_items WHERE session_id=:sid AND client_request_id=:key",
        sid=sid,
        key=key,
    ):
        raise ApiError(Error.REQUEST_ID_REUSED)
    game = await gameplay.advance(db, game)
    await gameplay.require_chat(db, game)
    if await pending(db, sid, cid):
        raise ApiError(Error.PENDING_PROPOSAL)
    at = game["game_time"]
    candidate_id = None
    if details["kind"] == "candidate":
        candidate_id = UUID(details["candidate_id"])
        slot = await db.require(
            Error.CANDIDATE_NOT_FOUND,
            "SELECT * FROM game.date_candidates WHERE "
            "session_id=:sid AND conversation_id=:cid AND id=:id",
            sid=sid,
            cid=cid,
            id=candidate_id,
        )
        if slot["expires_at_game"] <= at:
            raise ApiError(Error.CANDIDATE_EXPIRED)
        starts, place, activity = slot["starts_at"], slot["place"], slot["activity"]
    else:
        starts = datetime.fromisoformat(details["starts_at"])
        place, activity = details["place"], details["activity"]
    if starts <= at:
        raise ApiError(Error.PROPOSAL_IN_PAST)
    if not await available(db, room, starts):
        raise ApiError(Error.SCHEDULE_CONFLICT)
    pid = await add_proposal(
        db,
        room,
        at,
        MeetingSlot(starts, place, activity),
        proposed_by="player",
        candidate_id=candidate_id,
        client_request_id=key,
        request_hash=digest,
    )
    return await view(db, game, await proposal(db, sid, pid))


async def resolve(
    db: Store,
    game: RowMapping,
    card: RowMapping,
    decision: str,
    *,
    player: bool,
) -> dict[str, Any]:
    """Record the decision and atomically reserve both actors on acceptance."""
    sid, pid = game["id"], card["id"]
    if player and card["proposed_by"] != "npc":
        raise ApiError(Error.CHOICE_NOT_ALLOWED)
    if card["decision"] is not None:
        if card["decision"] != decision:
            raise ApiError(Error.PROPOSAL_RESOLVED)
        return await view(db, game, card)
    if card["status"] not in {"pending", "expired"}:
        raise ApiError(Error.PROPOSAL_RESOLVED)
    if player:
        await gameplay.require_chat(db, game)
    room = await db.room(sid, card["conversation_id"])
    reason = card["expiration_reason"]
    status = "declined"
    if reason is None and card["starts_at"] <= game["game_time"]:
        reason = "start_time_passed"
    if reason is None and decision == "accept":
        if await available(db, room, card["starts_at"]) and await reserve(db, room, card):
            status = "confirmed"
            await reflect_reservation_in_plan(db, game, room["id"], card["starts_at"])
        else:
            reason = "schedule_conflict"
    await db.execute(
        """
        UPDATE game.appointment_proposals SET status=:status, decision=:decision,
            expiration_reason=:reason, decided_at=:now WHERE id=:pid
        """,
        status="expired" if reason else status,
        decision=decision,
        reason=reason,
        now=db.now,
        pid=pid,
    )
    return await view(db, game, await proposal(db, sid, pid))


async def reserve(db: Store, room: RowMapping, card: RowMapping) -> bool:
    """Reserve both participants or discard both writes before reporting a conflict."""
    sid = room["session_id"]
    participants = (room["id"], await db.player(sid))
    async with db.session.begin_nested() as reservation:
        inserted = await db.all(
            """
            INSERT INTO game.appointment_reservations (session_id,actor_id,starts_at,proposal_id)
            VALUES (:sid,:first,:starts,:pid), (:sid,:second,:starts,:pid)
            ON CONFLICT (session_id,actor_id,starts_at) DO NOTHING RETURNING actor_id
            """,
            sid=sid,
            first=participants[0],
            second=participants[1],
            starts=card["starts_at"],
            pid=card["id"],
        )
        if len(inserted) != len(participants):
            await reservation.rollback()
            return False
        await scenes.schedule_event(db, sid, "appointment", card["starts_at"], appointment=card)
    return True


async def reflect_reservation_in_plan(
    db: Store,
    game: RowMapping,
    npc: UUID,
    starts: datetime,
) -> None:
    """Version the current plan when a newly approved appointment changes a slot."""
    sid = game["id"]
    current = await db.one(
        """
        SELECT p.*, s.version AS state_version FROM game.npc_day_plans p JOIN game.npc_states s
          ON (s.session_id,s.npc_actor_id)=(p.session_id,p.npc_actor_id)
        WHERE p.session_id=:sid AND p.npc_actor_id=:npc AND p.game_date=:day AND p.is_current
        """,
        sid=sid,
        npc=npc,
        day=starts.date(),
    )
    if current is None:
        return
    await db.execute(
        "UPDATE game.npc_day_plans SET is_current=false WHERE id=:id", id=current["id"]
    )
    version = await db.insert(
        "game.npc_day_plans",
        id=uuid4(),
        session_id=sid,
        npc_actor_id=npc,
        game_date=starts.date(),
        scenario_id=current["scenario_id"],
        version=current["version"] + 1,
        basis_state_version=current["state_version"],
        is_current=True,
        effective_from_game=max(game["game_time"], current["effective_from_game"]),
    )
    await db.execute(
        """
        INSERT INTO game.npc_plan_slots
            (session_id,plan_id,hour,activity,contact_mode,can_meet,intent)
        SELECT session_id,:new,hour,CASE WHEN hour=:hour THEN '확정 약속' ELSE activity END,
            CASE WHEN hour=:hour THEN 'brief' ELSE contact_mode END,
            can_meet AND hour<>:hour,intent
        FROM game.npc_plan_slots WHERE session_id=:sid AND plan_id=:old
        """,
        new=version["id"],
        hour=starts.hour,
        sid=sid,
        old=current["id"],
    )


async def calendar(db: Store, sid: UUID, day: date) -> list[dict[str, Any]]:
    """Return only the player's previously confirmed appointments."""
    await db.game(sid)
    start = datetime.combine(day, time.min)
    rows = await db.all(
        PROPOSAL_SQL
        + """
        JOIN game.appointment_reservations r ON (r.session_id,r.proposal_id)=(p.session_id,p.id)
        WHERE p.session_id=:sid AND r.actor_id=:player AND p.starts_at >= :start AND
            p.starts_at < :end
            AND p.status IN ('confirmed','in_progress','completed')
        ORDER BY p.starts_at,p.id
        """,
        sid=sid,
        player=await db.player(sid),
        start=start,
        end=start + gameplay.DAY,
    )
    result = []
    for row in rows:
        actor = await db.room(sid, row["conversation_id"])
        result.append({**row, "character": character_view(actor)})
    return result


def requested_day(preferences: str, current: date) -> date | None:
    """Read an explicit date or the relative day from the conversation."""
    matched = re.search(r"(?:(\d{4})-)?(\d{1,2})(?:\s*월\s*|[/-])(\d{1,2})(?:\s*일)?", preferences)
    if matched:
        year, month, day = matched.groups()
        try:
            return date(int(year) if year else current.year, int(month), int(day))
        except ValueError:
            return None
    for offset, word in enumerate(("오늘", "내일", "모레")):
        if word in preferences:
            return current + offset * gameplay.DAY
    for day_index, weekday in enumerate("월화수목금토일"):
        if f"{weekday}요일" in preferences:
            return current + ((day_index - current.weekday()) % 7) * gameplay.DAY
    return None


def requested_hours(preferences: str) -> range:
    """Turn a requested time or time of day into candidate game slots."""
    matched = re.search(r"(오전|오후)?\s*(\d{1,2})\s*(?:시|:\d{2})", preferences)
    if matched:
        period, hour = matched.groups()
        value = int(hour)
        if (period == "오후" or (period is None and "저녁" in preferences)) and value < MIDDAY:
            value += MIDDAY
        if period == "오전" and value == MIDDAY:
            value = 0
        return range(value, value + 1) if value < HOURS_PER_DAY else range(0)
    if "아침" in preferences or "오전" in preferences:
        return range(7, 12)
    if "저녁" in preferences or "밤" in preferences:
        return range(18, 23)
    if "오후" in preferences or "낮" in preferences:
        return range(12, 18)
    return range(8, 23)


async def candidates(db: Store, sid: UUID, actor_id: UUID, preferences: str) -> dict[str, Any]:
    """Find public venue and schedule proposals for a selected NPC."""
    game = await gameplay.advance(db, await db.game(sid, lock=True))
    if game["phase"] not in {"playing", "event"}:
        raise ApiError(Error.SESSION_NOT_PLAYABLE)
    actor = await db.require(
        Error.CHARACTER_NOT_FOUND,
        "SELECT id FROM game.conversations WHERE session_id=:sid AND npc_actor_id=:npc",
        sid=sid,
        npc=actor_id,
    )
    room = await db.room(sid, actor["id"])
    day = requested_day(preferences, game["current_game_date"])
    if day is None:
        return {
            "status": "needs_clarification",
            "question": "어느 날이 좋아요? 날짜나 요일을 알려 주세요.",
        }
    venues = await db.all("SELECT * FROM game.date_venues WHERE is_active ORDER BY code")
    venues = sorted(
        venues,
        key=lambda venue: sum(
            word in (venue["name"] + " " + " ".join(venue["activities"]))
            for word in [*preferences.split(), *room["public_preferences"]]
        ),
        reverse=True,
    )
    found = []
    for hour in requested_hours(preferences):
        starts = datetime.combine(day, time(hour))
        if starts <= game["game_time"] or not venues or not await available(db, room, starts):
            continue
        venue = venues[len(found) % len(venues)]
        card = await db.insert(
            "game.date_candidates",
            id=uuid4(),
            session_id=sid,
            conversation_id=room["conversation_id"],
            starts_at=starts,
            place=venue["name"],
            activity=next(iter(venue["activities"]), None),
            expires_at_game=starts,
        )
        found.append(card)
        if len(found) == CANDIDATE_LIMIT:
            break
    if found:
        return {"status": "candidates", "candidates": found}
    return {"status": "no_candidates", "message": "이 조건으로 만날 수 있는 시간이 없어요."}
