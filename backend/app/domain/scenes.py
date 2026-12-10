"""Store scenes, actual participation, decisions, and public event views."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from sqlalchemy.engine import RowMapping

from app.api.errors import ApiError, Error
from app.db.store import Store
from app.domain.memories import add_memory, queue_reflection

MEET_CHOICES = ("약속 장소에 간다", "오늘은 가지 않는다")
ENDING_CHOICES = ("다시 만나자고 말한다", "오늘의 인사로 마무리한다")
STORY_CHOICES = ("잠깐 멈춰 겨울 풍경을 바라본다", "따뜻한 곳으로 돌아간다")


async def record_scene(
    db: Store,
    event: RowMapping,
    number: int,
    narration: str,
    dialogue: list[dict[str, str]] | None = None,
) -> None:
    """Save the exact scene that can be replayed."""
    await db.insert(
        "game.event_scenes",
        session_id=event["session_id"],
        event_id=event["id"],
        scene_no=number,
        title=event["title"],
        narration=narration,
        dialogue=Jsonb(dialogue or []),
    )


async def schedule_event(
    db: Store,
    sid: UUID,
    kind: str,
    starts: datetime,
    *,
    appointment: RowMapping | None = None,
) -> RowMapping:
    """Schedule a scene while the enclosing session is locked."""
    order = await db.count(
        "SELECT coalesce(max(event_order),0)+1 FROM game.story_events WHERE session_id=:sid",
        sid=sid,
    )
    actor = None
    room = None
    title = "마지막 연락" if kind == "ending" else "크리스마스이브의 첫눈"
    if appointment is not None:
        room = appointment["conversation_id"]
        actor = await db.room(sid, room)
        title = f"{actor['display_name']}와 만나기"
    event = await db.insert(
        "game.story_events",
        id=uuid4(),
        session_id=sid,
        kind=kind,
        title=title,
        place="막차 종점 앞" if kind == "story" else None,
        occurs_at=starts,
        event_order=order,
        status="scheduled",
        requires_player_interaction=True,
        presentation="messenger" if room else "scene",
        conversation_id=room,
        proposal_id=appointment["id"] if appointment is not None else None,
    )
    if actor is not None:
        for participant in (await db.player(sid), actor["id"]):
            await db.insert(
                "game.event_participants",
                session_id=sid,
                event_id=event["id"],
                actor_id=participant,
                attendance="expected",
            )
    return event


async def activate(db: Store, event: RowMapping) -> bool:
    """Open a scheduled scene and indicate whether progress must pause."""
    sid, eid = event["session_id"], event["id"]
    narration = "지나온 겨울의 이야기를 떠올리며 마지막으로 말을 건넨다."
    if event["kind"] == "story":
        narration = "정류장 가로등 아래에 크리스마스이브의 눈이 내리기 시작한다."
    dialogue = None
    if event["proposal_id"]:
        proposal = await db.require(
            Error.INTERNAL_ERROR,
            "SELECT * FROM game.appointment_proposals WHERE id=:id",
            id=event["proposal_id"],
        )
        narration = f"{proposal['place']}에 약속 시간이 다가왔다."
        actor = await db.room(sid, event["conversation_id"])
        dialogue = [{"speaker_name": actor["display_name"], "text": "나 먼저 도착했어. 천천히 와."}]
        await db.execute(
            "UPDATE game.appointment_proposals SET status='in_progress' WHERE id=:id",
            id=proposal["id"],
        )
    await record_scene(db, event, 1, narration, dialogue)
    if not event["requires_player_interaction"]:
        await db.execute(
            """
            UPDATE game.story_events SET status='completed', current_scene_no=1,
                result_scene_no=1, outcome_code='resolved' WHERE id=:id
            """,
            id=eid,
        )
        return False

    labels = {"ending": ENDING_CHOICES, "appointment": MEET_CHOICES, "story": STORY_CHOICES}[
        event["kind"]
    ]
    for position, label in enumerate(labels, 1):
        await db.insert(
            "game.event_choices",
            id=uuid4(),
            session_id=sid,
            event_id=eid,
            scene_no=1,
            display_order=position,
            label=label,
        )
    await db.execute(
        "UPDATE game.story_events SET status='awaiting_choice', current_scene_no=1 WHERE id=:id",
        id=eid,
    )
    await db.execute(
        "UPDATE game.game_sessions SET phase=:phase, "
        "active_event_id=:eid, game_time=:at WHERE id=:sid",
        phase="ending" if event["kind"] == "ending" else "event",
        eid=eid,
        at=event["occurs_at"],
        sid=sid,
    )
    if event["conversation_id"]:
        await db.add_item(
            sid,
            event["conversation_id"],
            kind="event",
            sent_at=event["occurs_at"],
            event_id=eid,
        )
    if event["kind"] != "ending":
        await db.notify(sid, event["occurs_at"], event["title"], f"event:{eid}", event_id=eid)
    return True


async def event_row(db: Store, sid: UUID, eid: UUID) -> RowMapping:
    """Load an event owned by the session."""
    return await db.require(
        Error.EVENT_NOT_FOUND,
        "SELECT * FROM game.story_events WHERE session_id=:sid AND id=:eid",
        sid=sid,
        eid=eid,
    )


async def event_view(db: Store, event: RowMapping) -> dict[str, Any]:
    """Return only public scene, choice, and result data."""
    sid, eid = event["session_id"], event["id"]
    scenes = await db.all(
        "SELECT * FROM game.event_scenes WHERE session_id=:sid AND event_id=:eid",
        sid=sid,
        eid=eid,
    )
    by_number = {scene["scene_no"]: scene for scene in scenes}
    choices = []
    if event["status"] == "awaiting_choice":
        choices = await db.all(
            """
            SELECT id,label FROM game.event_choices WHERE session_id=:sid AND event_id=:eid
                AND scene_no=:scene ORDER BY display_order
            """,
            sid=sid,
            eid=eid,
            scene=event["current_scene_no"],
        )
    place = event["place"]
    if event["proposal_id"]:
        proposal = await db.require(
            Error.INTERNAL_ERROR,
            "SELECT place FROM game.appointment_proposals WHERE session_id=:sid AND id=:id",
            sid=sid,
            id=event["proposal_id"],
        )
        place = proposal["place"]
    return {
        "id": eid,
        "title": event["title"],
        "occurs_at": event["occurs_at"],
        "place": place,
        "status": event["status"],
        "presentation": event["presentation"],
        "conversation_id": event["conversation_id"],
        "scene": by_number.get(event["current_scene_no"]),
        "choices": choices,
        "result": by_number.get(event["result_scene_no"]),
    }


async def choose(
    db: Store, session: RowMapping, event: RowMapping, choice_id: UUID
) -> dict[str, Any]:
    """Resolve the choice exactly once under the game session lock."""
    sid, eid = event["session_id"], event["id"]
    decision = await db.one(
        """
        SELECT choice_id FROM game.event_decisions WHERE session_id=:sid AND event_id=:eid
        """,
        sid=sid,
        eid=eid,
    )
    if decision:
        if decision["choice_id"] == choice_id:
            return await event_view(db, event)
        raise ApiError(Error.CHOICE_ALREADY_SUBMITTED)
    if session["active_event_id"] != eid or event["status"] != "awaiting_choice":
        error = Error.ENDING_NOT_READY if event["kind"] == "ending" else Error.EVENT_NOT_ACTIVE
        raise ApiError(error)
    choice = await db.require(
        Error.INVALID_CHOICE,
        """
        SELECT * FROM game.event_choices WHERE session_id=:sid AND event_id=:eid
            AND scene_no=:scene AND id=:id
        """,
        sid=sid,
        eid=eid,
        scene=event["current_scene_no"],
        id=choice_id,
    )
    await db.insert(
        "game.event_decisions",
        session_id=sid,
        event_id=eid,
        scene_no=choice["scene_no"],
        choice_id=choice_id,
        submitted_at=db.now,
    )
    accepted = choice["display_order"] == 1
    if event["kind"] == "ending":
        meetings = await db.count(
            "SELECT count(*) FROM game.story_events WHERE session_id=:sid AND outcome_code='met'",
            sid=sid,
        )
        interest = await db.count(
            """
            SELECT count(*) FROM game.npc_relationships r JOIN game.session_actors a
              ON (a.session_id,a.id)=(r.session_id,r.npc_actor_id)
            WHERE r.session_id=:sid AND r.intent='keep_in_touch'
                AND a.identity->>'role'='romance' AND r.target_actor_id=:player
            """,
            sid=sid,
            player=await db.player(sid),
        )
        outcome = "reconnect" if accepted and (meetings or interest) else "farewell"
        narration = (
            "서윤이 미소 짓는다. 다음에 또 함께 걷기로 했다."
            if outcome == "reconnect"
            else "서로의 겨울 이야기를 기억하며 마지막 인사를 나눈다."
        )
    elif event["proposal_id"]:
        outcome = "met" if accepted else "no_show"
        narration = await record_meeting(db, event, met=accepted)
    else:
        outcome = "participated" if accepted else "skipped"
        narration = "이야기에 참여했다." if accepted else "조용히 다음 이야기를 기다렸다."
    await record_scene(db, event, 2, narration)
    await db.execute(
        """
        UPDATE game.story_events SET status='resolved', result_scene_no=2, outcome_code=:outcome
        WHERE id=:eid
        """,
        outcome=outcome,
        eid=eid,
    )
    return await event_view(db, await event_row(db, sid, eid))


async def record_meeting(db: Store, event: RowMapping, *, met: bool) -> str:
    """Preserve actual attendance and the NPC's own observation of the outcome."""
    sid, eid = event["session_id"], event["id"]
    npc = await db.room(sid, event["conversation_id"])
    await db.execute(
        """
        UPDATE game.event_participants SET attendance=CASE
            WHEN actor_id=:player AND NOT :met THEN 'absent' ELSE 'attended' END
        WHERE session_id=:sid AND event_id=:eid
        """,
        player=await db.player(sid),
        met=met,
        sid=sid,
        eid=eid,
    )
    narration = (
        "약속 장소에서 만나 함께 이야기를 나눴다." if met else "약속 장소에서 끝내 만나지 못했다."
    )
    seq = await add_memory(
        db,
        sid,
        npc["id"],
        f"event:{eid}",
        kind="observation",
        statement_kind="fact",
        content=narration,
        observed_at=event["occurs_at"],
        importance=30,
        source_event_id=eid,
        source_proposal_id=event["proposal_id"],
    )
    if npc["identity"].get("share_date"):
        await db.insert(
            "game.sns_posts",
            id=uuid4(),
            session_id=sid,
            author_actor_id=npc["id"],
            source_memory_seq=seq,
            proposal_id=event["proposal_id"],
            published_at=event["occurs_at"],
            text="오늘은 한 정거장 더 걷고 싶었다." if met else "오늘은 막차만 보고 돌아갔다.",
            category="date",
        )
    await queue_reflection(db, sid, npc["id"], force=True)
    return narration
