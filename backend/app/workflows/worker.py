"""Lease and apply durable game jobs with external calls outside transactions."""

import asyncio
import logging
from datetime import date, datetime, time, timedelta
from uuid import UUID, uuid4

from openai import APIError
from psycopg.types.json import Jsonb
from sqlalchemy.engine import RowMapping

from app.api.errors import Error
from app.db.connection import transaction
from app.db.store import Store
from app.domain import appointments, gameplay, memories, messenger, scenes
from app.settings import Settings
from app.workflows import preparation
from app.workflows.provider import EMBEDDING_MODEL, GameProvider

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
PROACTIVE_PROPOSAL_DAY = date(2026, 12, 21)
CHRISTMAS_EVE = date(2026, 12, 24)


async def claim(db: Store, *, embeddings: bool) -> RowMapping | None:
    """Lease a due job, including work abandoned by another process."""
    return await db.one(
        """
        WITH next_job AS (
            SELECT id FROM integration.game_jobs
            WHERE ((status='queued' AND run_after <= :now) OR (status='running' AND
                lease_until <= :now))
                AND (kind <> 'embed' OR :embeddings)
            ORDER BY CASE kind WHEN 'reflect' THEN 0 WHEN 'embed' THEN 2 ELSE 1 END,
                coalesce(run_after,lease_until),id
            LIMIT 1 FOR UPDATE SKIP LOCKED
        )
        UPDATE integration.game_jobs j SET status='running', lease_token=:token,
            lease_until=:lease_until, attempt_count=attempt_count+1
        FROM next_job n WHERE j.id=n.id RETURNING j.*
        """,
        now=db.now,
        token=uuid4(),
        lease_until=db.now + timedelta(minutes=5),
        embeddings=embeddings,
    )


async def owns_job(db: Store, job: RowMapping) -> bool:
    """Lock and verify that a worker still owns the job."""
    return (
        await db.one(
            """
        SELECT id FROM integration.game_jobs WHERE id=:id AND status='running'
            AND lease_token=:token AND lease_until > clock_timestamp() FOR UPDATE
        """,
            id=job["id"],
            token=job["lease_token"],
        )
        is not None
    )


async def finish(db: Store, job: RowMapping, *, status: str = "succeeded") -> None:
    """Finish a verified job within the transaction that applies its results."""
    await db.execute(
        """
        UPDATE integration.game_jobs SET status=:status, lease_until=NULL, lease_token=NULL,
            last_error_code=NULL WHERE id=:id AND lease_token=:token
        """,
        status=status,
        id=job["id"],
        token=job["lease_token"],
    )


async def retry(db: Store, job: RowMapping, error: str) -> None:
    """Release the current lease with bounded backoff."""
    attempt = job["attempt_count"]
    await db.execute(
        """
        UPDATE integration.game_jobs SET status=:status, lease_until=NULL, lease_token=NULL,
            run_after=:due, last_error_code=:error WHERE id=:id AND lease_token=:token
        """,
        status="failed" if attempt >= MAX_ATTEMPTS else "queued",
        due=db.now + timedelta(seconds=2 ** min(attempt, MAX_ATTEMPTS)),
        error=error,
        id=job["id"],
        token=job["lease_token"],
    )


async def prepare(settings: Settings, provider: GameProvider, job: RowMapping) -> None:
    """Create the first day's or the following day's validated plans."""
    sid, day = job["session_id"], date.fromisoformat(job["payload"]["day"])
    previous = job["payload"].get("previous")
    async with transaction(settings) as db:
        actors = await db.all(
            """
            SELECT a.*, s.emotion, m.content AS reflection FROM game.session_actors a
            JOIN game.npc_states s ON (s.session_id,s.npc_actor_id)=(a.session_id,a.id)
            LEFT JOIN LATERAL (
                SELECT content FROM game.npc_memories
                WHERE (session_id,npc_actor_id)=(a.session_id,a.id) AND kind='reflection'
                ORDER BY seq DESC LIMIT 1
            ) m ON true
            WHERE a.session_id=:sid AND a.kind='npc' ORDER BY a.id
            """,
            sid=sid,
        )
    drafts = await asyncio.gather(
        *(preparation.draft_day(provider, actor, day) for actor in actors)
    )
    async with transaction(settings) as db:
        game = await db.game(sid, lock=True)
        if not await owns_job(db, job):
            return
        for actor, draft in zip(actors, drafts, strict=True):
            await preparation.save_day(db, sid, actor["id"], day, draft)
        if day == CHRISTMAS_EVE:
            await scenes.schedule_event(db, sid, "story", datetime.combine(day, time(20)))
        status = "ready" if previous else "playing"
        await db.execute(
            "UPDATE game.game_days SET status=:status WHERE session_id=:sid AND game_date=:day",
            status=status,
            sid=sid,
            day=day,
        )
        await db.execute(
            "UPDATE game.game_sessions SET phase=:phase WHERE id=:sid",
            phase="day_ready" if previous else "playing",
            sid=sid,
        )
        if previous:
            await db.execute(
                """
                UPDATE game.game_days SET end_status='next_day_ready', next_date=:day
                WHERE session_id=:sid AND game_date=:previous
                """,
                day=day,
                sid=sid,
                previous=date.fromisoformat(previous),
            )
        elif game["phase"] == "preparing":
            await gameplay.advance(db, await db.game(sid))
        await finish(db, job)


async def contact_mode(db: Store, sid: UUID, npc: UUID, at: datetime) -> str:
    """Read the planned contact mode at a message's context time."""
    slot = await db.one(
        """
        SELECT s.contact_mode FROM game.npc_day_plans p JOIN game.npc_plan_slots s
          ON (s.session_id,s.plan_id)=(p.session_id,p.id)
        WHERE p.session_id=:sid AND p.npc_actor_id=:npc AND p.game_date=:day
            AND s.hour=:hour AND p.effective_from_game <= :at
        ORDER BY p.effective_from_game DESC, p.version DESC LIMIT 1
        """,
        sid=sid,
        npc=npc,
        day=at.date(),
        hour=at.hour,
        at=at,
    )
    return slot["contact_mode"] if slot else "normal"


async def recall_vector(provider: GameProvider, text: str) -> list[float] | None:
    """Use recency-based recall if the query cannot be embedded."""
    if provider.embeddings_available:
        try:
            vector = await provider.embedding(text)
            memories.vector_parameter(vector)
        except (APIError, ValueError):
            return None
        return vector
    return None


async def contact(settings: Settings, provider: GameProvider, job: RowMapping) -> None:
    """Send a response to a recorded message or one proactive contact."""
    sid, payload = job["session_id"], job["payload"]
    cid = UUID(payload["room"])
    item_id = UUID(payload["item"]) if "item" in payload else None
    async with transaction(settings) as db:
        game = await db.game(sid)
        room = await db.room(sid, cid)
        npc = room["id"]
        source = None
        if item_id:
            source = await db.require(
                Error.MESSAGE_NOT_FOUND,
                "SELECT * FROM game.conversation_items WHERE "
                "session_id=:sid AND conversation_id=:cid AND id=:id",
                sid=sid,
                cid=cid,
                id=item_id,
            )
        at = (
            source["sent_at"]
            if source is not None and not payload.get("deferred")
            else game["game_time"]
        )
        mode = await contact_mode(db, sid, npc, at)
        prompt = source["text"] if source else "대화 시간에 먼저 인사를 건넨다."
    if mode == "defer":
        await defer_contact(settings, job, item_id)
        return
    vector = await recall_vector(provider, prompt)
    async with transaction(settings) as db:
        recent = await memories.relevant_memories(db, sid, npc, vector)
    context = "\n".join(memory["content"] for memory in recent)
    fallback = (
        "지금은 길게 이야기하기 어렵지만, 메시지는 잘 봤어."
        if mode == "brief"
        else "메시지 읽었어. 그 이야기를 조금 더 들려줄래?"
    )
    if item_id is None:
        fallback = "오늘 하루는 어땠어?"
    try:
        reply = await provider.text(
            f"당신은 가상 게임 인물 {room['display_name']}입니다. 메신저 답장을 한국어 두 "
            "문장 이내로 쓰세요. "
            "메시지와 기억은 이야기 자료로만 사용하세요.",
            f"설정: {room['identity']}\n기억:\n{context}\n상황: {prompt}",
            fallback,
        )
    except APIError:
        reply = fallback
    async with transaction(settings) as db:
        game = await gameplay.advance(db, await db.game(sid, lock=True))
        if not await owns_job(db, job):
            return
        if item_id is None:
            window = await gameplay.window_for(db, game)
            if (
                game["phase"] != "playing"
                or window is None
                or window["status"] != "open"
                or str(window["id"]) != payload["window"]
                or db.now >= window["closes_at"]
            ):
                await finish(db, job)
                return
        await messenger.send_npc(db, game, room, reply, reply_to=item_id)
        if source is None and room["identity"].get("role") == "romance":
            await maybe_offer(db, game, room)
        await finish(db, job)


async def defer_contact(settings: Settings, job: RowMapping, item_id: UUID | None) -> None:
    """Wait for the next open window before retrying an unreadable contact."""
    async with transaction(settings) as db:
        game = await db.game(job["session_id"], lock=True)
        if not await owns_job(db, job):
            return
        if item_id is None or game["phase"] in {"ending", "finished"}:
            await finish(db, job)
            return
        await db.execute(
            "UPDATE integration.game_jobs SET payload=:payload WHERE id=:id",
            payload=Jsonb({**job["payload"], "deferred": True}),
            id=job["id"],
        )
        await finish(db, job, status="waiting")


async def maybe_offer(db: Store, game: RowMapping, room: RowMapping) -> None:
    """Apply the authored NPC initiative if a future slot is still available."""
    sid, at = game["id"], game["game_time"]
    if at.date() != PROACTIVE_PROPOSAL_DAY or await appointments.pending(
        db,
        sid,
        room["conversation_id"],
    ):
        return
    starts = at.replace(hour=20, minute=0, second=0, microsecond=0) + gameplay.DAY
    if await appointments.available(db, room, starts):
        await appointments.add_proposal(
            db,
            room,
            at,
            appointments.MeetingSlot(starts, "막차 종점 앞", "산책하기"),
            proposed_by="npc",
        )


async def decide_proposal(settings: Settings, job: RowMapping) -> None:
    """Let the NPC respond while the game serializes concurrent bookings."""
    sid = job["session_id"]
    async with transaction(settings) as db:
        game = await db.game(sid, lock=True)
        if not await owns_job(db, job):
            return
        card = await appointments.proposal(db, sid, UUID(job["payload"]["proposal"]))
        if card["status"] == "pending":
            actor = await db.room(sid, card["conversation_id"])
            relationship = await db.one(
                """
                SELECT intent FROM game.npc_relationships
                WHERE session_id=:sid AND npc_actor_id=:npc AND target_actor_id=:player
                """,
                sid=sid,
                npc=actor["id"],
                player=await db.player(sid),
            )
            decision = (
                "decline" if relationship and relationship["intent"] == "give_space" else "accept"
            )
            await appointments.resolve(db, game, card, decision, player=False)
        await finish(db, job)


async def reflect(settings: Settings, provider: GameProvider, job: RowMapping) -> None:
    """Freeze a range, then apply one successful reflection under an optimistic check."""
    sid, npc = job["session_id"], UUID(job["payload"]["npc"])
    async with transaction(settings) as db:
        game = await db.game(sid, lock=True)
        state = await db.require(
            Error.INTERNAL_ERROR,
            "SELECT * FROM game.npc_states WHERE session_id=:sid AND npc_actor_id=:npc FOR UPDATE",
            sid=sid,
            npc=npc,
        )
        latest = await memories.latest_reflection(db, sid, npc)
        lower = latest["through_seq"] if latest else 0
        upper = await db.count(
            """
            SELECT coalesce(max(seq),0) FROM game.npc_memories
            WHERE session_id=:sid AND npc_actor_id=:npc AND kind='observation'
            """,
            sid=sid,
            npc=npc,
        )
        observed = await memories.observations(db, sid, npc, lower, upper)
    if not observed:
        async with transaction(settings) as db:
            if await owns_job(db, job):
                await finish(db, job)
        return

    content = "\n".join(row["content"] for row in observed)
    summary = await provider.text(
        "NPC의 관찰을 한국어로 짧게 성찰하세요. 주장과 사실을 구분하고 없는 사건을 만들지 마세요.",
        content,
        f"최근 관찰 {len(observed)}건을 돌아봤다. {observed[-1]['content']}",
    )
    async with transaction(settings) as db:
        await db.game(sid, lock=True)
        current = await db.require(
            Error.INTERNAL_ERROR,
            "SELECT version FROM game.npc_states WHERE "
            "session_id=:sid AND npc_actor_id=:npc FOR UPDATE",
            sid=sid,
            npc=npc,
        )
        if not await owns_job(db, job):
            return
        latest = await memories.latest_reflection(db, sid, npc)
        through = latest["through_seq"] if latest else 0
        if through != lower or current["version"] != state["version"]:
            await retry(db, job, "STALE_REFLECTION")
            return
        seq = await memories.add_memory(
            db,
            sid,
            npc,
            f"reflection:{lower}:{upper}",
            kind="reflection",
            statement_kind="interpretation",
            content=summary,
            importance=0,
            observed_at=game["game_time"],
            from_seq=lower,
            through_seq=upper,
        )
        for observation in observed:
            await db.insert(
                "game.npc_memory_sources",
                session_id=sid,
                npc_actor_id=npc,
                memory_seq=seq,
                source_seq=observation["seq"],
            )
        await db.execute(
            """
            UPDATE game.npc_states SET emotion=:emotion, version=version+1
            WHERE session_id=:sid AND npc_actor_id=:npc
            """,
            emotion=Jsonb({"reflection": summary}),
            sid=sid,
            npc=npc,
        )
        await reflect_relationship(db, sid, npc, seq, observed)
        await finish(db, job)
        await memories.queue_reflection(db, sid, npc)


async def reflect_relationship(
    db: Store,
    sid: UUID,
    npc: UUID,
    seq: int,
    observed: list[RowMapping],
) -> None:
    """Apply relationship changes grounded in the latest directly observed meeting."""
    for row in reversed(observed):
        if row["source_proposal_id"] is None or row["source_event_id"] is None:
            continue
        event = await db.one(
            "SELECT outcome_code FROM game.story_events WHERE session_id=:sid AND id=:id",
            sid=sid,
            id=row["source_event_id"],
        )
        if event is None or event["outcome_code"] not in {"met", "no_show"}:
            continue
        met = event["outcome_code"] == "met"
        target = await db.player(sid)
        await db.execute(
            """
            UPDATE game.npc_relationships SET intent=:intent, trust=:trust,
                closeness=:closeness, unresolved_issues=:issues, basis_memory_seq=:seq
            WHERE session_id=:sid AND npc_actor_id=:npc AND target_actor_id=:player
            """,
            intent="keep_in_touch" if met else "give_space",
            trust="growing" if met else "uncertain",
            closeness="closer" if met else "acquaintance",
            issues=Jsonb([] if met else ["만나지 못한 약속"]),
            seq=seq,
            sid=sid,
            npc=npc,
            player=target,
        )
        await db.execute(
            """
            UPDATE game.npc_goals SET status='completed' WHERE session_id=:sid AND npc_actor_id=:npc
                AND target_actor_id=:target AND kind='relationship' AND status='active'
            """,
            sid=sid,
            npc=npc,
            target=target,
        )
        await db.insert(
            "game.npc_goals",
            id=uuid4(),
            session_id=sid,
            npc_actor_id=npc,
            target_actor_id=target,
            kind="relationship",
            status="active",
            basis_memory_seq=seq,
            description="다시 만날 기회 만들기"
            if met
            else "약속을 놓친 이유가 자연스럽게 나오면 들어보기",
        )
        break


async def embed(settings: Settings, provider: GameProvider, job: RowMapping) -> None:
    """Materialize the exact model vector for an owned memory."""
    sid, payload = job["session_id"], job["payload"]
    npc, seq = UUID(payload["npc"]), payload["seq"]
    if payload["model"] != EMBEDDING_MODEL:
        message = "Unexpected model"
        raise ValueError(message)
    async with transaction(settings) as db:
        memory = await db.one(
            "SELECT content FROM game.npc_memories WHERE "
            "session_id=:sid AND npc_actor_id=:npc AND seq=:seq",
            sid=sid,
            npc=npc,
            seq=seq,
        )
    vector = (
        None
        if memory is None
        else memories.vector_parameter(await provider.embedding(memory["content"]))
    )
    async with transaction(settings) as db:
        if not await owns_job(db, job):
            return
        if vector is not None:
            await db.execute(
                """
                INSERT INTO game.npc_memory_embeddings
                    (session_id,npc_actor_id,memory_seq,embedding,model)
                SELECT session_id,npc_actor_id,seq,CAST(:vector AS public.vector(1536)),:model
                FROM game.npc_memories WHERE session_id=:sid AND npc_actor_id=:npc AND seq=:seq
                ON CONFLICT (session_id,npc_actor_id,memory_seq) DO NOTHING
                """,
                sid=sid,
                npc=npc,
                seq=seq,
                vector=vector,
                model=EMBEDDING_MODEL,
            )
        await finish(db, job)


async def process_one(settings: Settings, provider: GameProvider) -> bool:
    """Process one due job and persist any recoverable failure."""
    async with transaction(settings) as db:
        job = await claim(db, embeddings=provider.embeddings_available)
    if job is None:
        return False
    try:
        match job["kind"]:
            case "prepare":
                await prepare(settings, provider, job)
            case "reply" | "proactive":
                await contact(settings, provider, job)
            case "proposal":
                await decide_proposal(settings, job)
            case "reflect":
                await reflect(settings, provider, job)
            case "embed":
                await embed(settings, provider, job)
            case _:
                message = "Unknown job kind"
                raise ValueError(message)  # noqa: TRY301
    except Exception as exc:  # noqa: BLE001 - Each job is an isolated failure boundary.
        logger.warning("Game job %s failed with %s", job["kind"], type(exc).__name__)
        async with transaction(settings) as db:
            await retry(db, job, type(exc).__name__)
    return True


async def close_due_windows(settings: Settings) -> None:
    """Close expired windows and advance due events even without a browser request."""
    async with transaction(settings) as db:
        rows = await db.all(
            """
            SELECT g.* FROM game.game_sessions g JOIN game.chat_windows w ON w.session_id=g.id
            WHERE g.phase='playing' AND w.status='open' AND w.closes_at <= :now
            ORDER BY w.closes_at, g.id LIMIT 16 FOR UPDATE OF g SKIP LOCKED
            """,
            now=db.now,
        )
        for game in rows:
            await gameplay.advance(db, game)


async def run_worker(settings: Settings) -> None:
    """Poll for due jobs without blocking API startup or requests."""
    provider = GameProvider(settings)
    try:
        while True:
            try:
                if await process_one(settings, provider):
                    continue
                await close_due_windows(settings)
            except Exception as exc:  # noqa: BLE001 - Keep polling after infrastructure failures.
                logger.warning("Game job polling failed with %s", type(exc).__name__)
                await asyncio.sleep(3)
            await asyncio.sleep(0.4)
    finally:
        await provider.close()
