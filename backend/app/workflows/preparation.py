"""Generate a day's scenarios and persist a validated plan per NPC."""

import json
from datetime import date, datetime, time
from typing import Any
from uuid import UUID, uuid4

from openai import APIError
from psycopg.types.json import Jsonb
from sqlalchemy.engine import RowMapping

from app.db.store import Store
from app.workflows.provider import GameProvider

HOURS_PER_DAY = 24
DAILY_POST_DATE = date(2026, 12, 22)


def default_slots(actor: RowMapping) -> list[dict[str, Any]]:
    """Expand the character's fixed routine into a full day."""
    routine = actor["base_routine"]
    slots = []
    for hour in range(HOURS_PER_DAY):
        sleep = hour < routine["wake_at"] or hour >= routine["sleep_from"]
        busy = hour in routine["busy_hours"]
        slots.append(
            {
                "hour": hour,
                "activity": "수면" if sleep else ("일과" if busy else "개인 시간"),
                "contact_mode": "defer" if sleep else ("brief" if busy else "normal"),
                "can_meet": not (sleep or busy),
            }
        )
    return slots


def validate_slots(raw: object, fallback: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep one validated slot per hour and fall back to the base routine when needed."""
    if not isinstance(raw, list) or len(raw) != HOURS_PER_DAY:
        return fallback
    slots = []
    for hour, slot in enumerate(raw):
        if (
            not isinstance(slot, dict)
            or slot.get("hour") != hour
            or not isinstance(slot.get("activity"), str)
            or not slot["activity"].strip()
            or slot.get("contact_mode") not in ("normal", "brief", "defer")
            or not isinstance(slot.get("can_meet"), bool)
        ):
            return fallback
        slots.append(
            {field: slot[field] for field in ("hour", "activity", "contact_mode", "can_meet")}
        )
    return slots


async def draft_day(provider: GameProvider, actor: RowMapping, day: date) -> dict[str, Any]:
    """Produce a scenario, goal, slots, and optional public daily post."""
    scenario = f"{day.month}월 {day.day}일, 일상을 보내고 새 연락을 확인한다."
    goal = "나의 일과를 마치고 대화를 나누기"
    slots = default_slots(actor)
    post = None
    if actor["identity"].get("role") == "friend" and day == DAILY_POST_DATE:
        post = "귤 두 개 챙겼는데 하나는 벌써 먹었다."
    fallback = {"goal": goal, "slots": slots, "post": post}
    try:
        scenario = await provider.text(
            "당신은 게임 시나리오 감독입니다. 공개 설정을 바탕으로 하루 상황을 한 문장으로 "
            "묘사하세요.",
            json.dumps(
                {
                    "day": str(day),
                    "character": actor["display_name"],
                    "public_preferences": actor["public_preferences"],
                },
                ensure_ascii=False,
            ),
            scenario,
        )
        raw = await provider.text(
            "가상 캐릭터의 하루를 계획하세요. JSON 객체에 goal, slots, post만 넣으세요. "
            "slots는 기본 일과와 같은 hour, activity, contact_mode, "
            "can_meet을 보존한 24개 배열입니다. "
            "contact_mode는 normal, brief, defer 중 하나이며 post에는 공개하고 "
            "싶은 일상이나 null을 넣으세요.",
            json.dumps(
                {
                    "scenario": scenario,
                    "identity": actor["identity"],
                    "emotion": actor["emotion"],
                    "reflection": actor["reflection"],
                    **fallback,
                },
                ensure_ascii=False,
            ),
            json.dumps(fallback, ensure_ascii=False),
            max_tokens=1600,
        )
        candidate = json.loads(raw)
    except (APIError, ValueError):
        candidate = fallback
    if not isinstance(candidate, dict):
        candidate = fallback
    goal = candidate.get("goal")
    post = candidate.get("post")
    return {
        "scenario": scenario,
        "goal": goal.strip() if isinstance(goal, str) and goal.strip() else fallback["goal"],
        "slots": validate_slots(candidate.get("slots"), slots),
        "post": post.strip() if isinstance(post, str) and post.strip() else None,
    }


async def save_day(
    db: Store,
    sid: UUID,
    npc: UUID,
    day: date,
    draft: dict[str, Any],
) -> None:
    """Publish a validated plan and its slots as one transaction."""
    state = await db.one(
        "SELECT version FROM game.npc_states WHERE session_id=:sid AND npc_actor_id=:npc",
        sid=sid,
        npc=npc,
    )
    scenario = await db.insert(
        "game.npc_daily_scenarios",
        id=uuid4(),
        session_id=sid,
        npc_actor_id=npc,
        game_date=day,
        scenario=Jsonb({"direction": draft["scenario"]}),
    )
    plan = await db.insert(
        "game.npc_day_plans",
        id=uuid4(),
        session_id=sid,
        npc_actor_id=npc,
        game_date=day,
        scenario_id=scenario["id"],
        version=1,
        basis_state_version=state["version"],
        effective_from_game=datetime.combine(day, time.min),
        is_current=True,
    )
    reservations = await db.all(
        """
        SELECT starts_at FROM game.appointment_reservations WHERE session_id=:sid AND actor_id=:npc
            AND CAST(starts_at AS date)=:day
        """,
        sid=sid,
        npc=npc,
        day=day,
    )
    reserved = {reservation["starts_at"].hour for reservation in reservations}
    for slot in draft["slots"]:
        values = {
            "hour": slot["hour"],
            "activity": "확정 약속",
            "contact_mode": "brief",
            "can_meet": False,
        }
        await db.insert(
            "game.npc_plan_slots",
            session_id=sid,
            plan_id=plan["id"],
            **(values if slot["hour"] in reserved else slot),
        )
    await db.execute(
        """
        UPDATE game.npc_goals SET status='completed'
        WHERE session_id=:sid AND npc_actor_id=:npc AND kind='personal' AND status='active'
        """,
        sid=sid,
        npc=npc,
    )
    await db.insert(
        "game.npc_goals",
        id=uuid4(),
        session_id=sid,
        npc_actor_id=npc,
        kind="personal",
        description=draft["goal"],
        status="active",
    )
    if draft["post"]:
        await db.insert(
            "game.sns_posts",
            id=uuid4(),
            session_id=sid,
            author_actor_id=npc,
            published_at=datetime.combine(day, time(16, 20)),
            text=draft["post"],
            category="daily",
        )
