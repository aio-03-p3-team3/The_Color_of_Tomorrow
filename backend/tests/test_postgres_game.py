"""Integration checks on a disposable, migrated PostgreSQL 17 database."""

# ruff: noqa: S101
# Pytest rewrites assertions to show the failed response or persisted row.

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from http import HTTPStatus
from secrets import token_urlsafe
from uuid import UUID, uuid4

import pytest
from httpx2 import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy.exc import DataError, IntegrityError

from app.db.connection import database_url, engine_for, transaction
from app.domain import appointments, gameplay, memories, messenger
from app.main import app
from app.settings import Settings, get_settings
from app.workflows.backfill import backfill
from app.workflows.provider import EMBEDDING_DIMENSIONS, GameProvider
from app.workflows.worker import claim, process_one, reflect

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    """Run SQLAlchemy and the ASGI app on asyncio."""
    return "asyncio"


@pytest.fixture
async def db_settings(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Settings]:
    """Connect only when a dedicated test database is supplied."""
    dsn = os.getenv("TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set TEST_DATABASE_URL to a migrated, disposable PostgreSQL 17 database")
    config = Settings(
        database_url=SecretStr(dsn),
        api_access_key=SecretStr(token_urlsafe(32)),
        jwt_secret_key=SecretStr(token_urlsafe(32)),
        openai_api_key=None,
    )

    async def override() -> Settings:
        return config

    monkeypatch.setitem(app.dependency_overrides, get_settings, override)
    try:
        yield config
    finally:
        url = database_url(config)
        assert url is not None
        await engine_for(url).dispose()


async def drain(settings: Settings, provider: GameProvider) -> None:
    """Run due work inline so assertions never depend on polling delays."""
    for _ in range(160):
        if not await process_one(settings, provider):
            return
    pytest.fail("The durable queue did not drain")


async def play_day(
    client: AsyncClient, path: str, game_date: str, settings: Settings
) -> str | None:
    """Exit a date and return the prepared following date, if any."""
    endpoint = f"{path}/days/{game_date}/end"
    result = await client.post(endpoint)
    assert result.status_code == HTTPStatus.ACCEPTED, result.text
    payload = result.json()
    if payload["status"] == "waiting_for_event":
        event_path = f"{path}/events/{payload['event_id']}"
        event = (await client.get(event_path)).json()
        assert event["place"] == "막차 종점 앞"
        choice = {"choice_id": event["choices"][0]["id"]}
        for _ in range(2):
            result = await client.post(f"{event_path}/choice", json=choice)
            assert result.status_code == HTTPStatus.OK, result.text
            assert result.json()["status"] == "resolved"
        result = await client.post(f"{event_path}/continue")
        assert result.status_code == HTTPStatus.OK, result.text
    await drain(settings, GameProvider(settings))
    result = await client.get(endpoint)
    assert result.status_code == HTTPStatus.OK, result.text
    return result.json()["next_date"]


async def test_saved_game_routes_through_ending(db_settings: Settings) -> None:  # noqa: PLR0915
    """Play and resume a saved game through messenger, calendar, SNS and the final episode."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        key = db_settings.api_access_key
        assert key is not None
        token = await client.post("/api/auth/token", json={"key": key.get_secret_value()})
        client.headers["Authorization"] = f"Bearer {token.json()['access_token']}"
        command = {"client_request_id": str(uuid4())}
        created = await client.post("/api/game/sessions", json=command)
        assert created.status_code == HTTPStatus.CREATED, created.text
        path = f"/api/game/sessions/{created.json()['id']}"
        assert (await client.post("/api/game/sessions", json=command)).json()[
            "id"
        ] == created.json()["id"]
        await drain(db_settings, GameProvider(db_settings))
        home = (await client.get(path)).json()
        assert home["phase"] == "playing"
        assert home["chat_window"]["status"] == "open"
        rooms = (await client.get(f"{path}/messenger/conversations")).json()
        romance = next(room for room in rooms if room["character"]["name"] == "서윤")
        friend = next(room for room in rooms if room["character"]["name"] == "지우")
        room_path = f"{path}/messenger/conversations/{romance['id']}"
        assert (await client.get(f"{room_path}/profile")).json()["name"] == "서윤"
        message = {"client_request_id": str(uuid4()), "text": "아까 이야기한 차 좋아해?"}
        sent = await client.post(f"{room_path}/messages", json=message)
        assert sent.status_code == HTTPStatus.CREATED, sent.text
        assert (await client.post(f"{room_path}/messages", json=message)).json() == sent.json()
        changed = {**message, "text": "다른 내용"}
        assert (await client.post(f"{room_path}/messages", json=changed)).json()[
            "code"
        ] == "REQUEST_ID_REUSED"
        await drain(db_settings, GameProvider(db_settings))
        first_page = (await client.get(f"{room_path}/messages", params={"limit": 1})).json()
        assert first_page["items"][0]["sender"] == "npc"
        older = await client.get(
            f"{room_path}/messages", params={"before": first_page["next_cursor"]}
        )
        assert sent.json()["id"] in {item["id"] for item in older.json()["items"]}
        result = await client.put(
            f"{room_path}/read",
            json={"last_read_message_id": first_page["items"][0]["id"]},
        )
        assert result.status_code == HTTPStatus.NO_CONTENT
        notices = (await client.get(f"{path}/notifications")).json()["items"]
        assert any(notice["target"]["conversation_id"] == romance["id"] for notice in notices)
        assert (
            await client.put(f"{path}/notifications/{notices[0]['id']}/read")
        ).status_code == HTTPStatus.NO_CONTENT
        planner = await client.post(
            f"{path}/date-planner/candidates",
            json={
                "character_id": romance["character"]["id"],
                "preferences": "오늘 20시 막차 종점",
            },
        )
        assert planner.status_code == HTTPStatus.OK, planner.text
        card = await client.post(
            f"{room_path}/proposals",
            json={
                "client_request_id": str(uuid4()),
                "proposal": {
                    "kind": "candidate",
                    "candidate_id": planner.json()["candidates"][0]["id"],
                },
            },
        )
        assert card.status_code == HTTPStatus.CREATED, card.text
        await drain(db_settings, GameProvider(db_settings))
        game_date = home["game_date"]
        booked = (
            await client.get(f"{path}/calendar/appointments", params={"date": game_date})
        ).json()
        assert len(booked) == 1
        assert booked[0]["status"] == "confirmed"
        conflict = await client.post(
            f"{path}/messenger/conversations/{friend['id']}/proposals",
            json={
                "client_request_id": str(uuid4()),
                "proposal": {
                    "kind": "direct",
                    "starts_at": booked[0]["starts_at"],
                    "place": "골목 카페",
                },
            },
        )
        assert conflict.json()["code"] == "SCHEDULE_CONFLICT"
        following = await play_day(client, path, game_date, db_settings)
        posts = (await client.get(f"{path}/sns/posts")).json()
        assert any(post["category"] == "date" for post in posts["items"])
        while following:
            response = await client.post(f"{path}/days/{following}/start")
            assert response.status_code == HTTPStatus.OK, response.text
            following = await play_day(client, path, following, db_settings)
        ending = (await client.get(f"{path}/ending")).json()
        response = await client.post(
            f"{path}/ending/choice", json={"choice_id": ending["choices"][0]["id"]}
        )
        assert response.status_code == HTTPStatus.OK, response.text
        response = await client.post(f"{path}/ending/complete")
        assert response.status_code == HTTPStatus.OK, response.text
        assert response.json()["phase"] == "finished"


def vector(first: int, second: int) -> list[float]:
    """Build a deterministic 1,536-component fixture vector."""
    return [float(first), float(second), *([0.0] * (EMBEDDING_DIMENSIONS - 2))]


async def observation(settings: Settings, sid: UUID, npc: UUID, content: str) -> int:
    """Commit a single owned observation and its pending embedding job."""
    async with transaction(settings) as db:
        return await memories.add_memory(
            db,
            sid,
            npc,
            str(uuid4()),
            kind="observation",
            statement_kind="fact",
            content=content,
            importance=5,
            observed_at=datetime.combine(gameplay.STORY_START, datetime.min.time()),
        )


class VectorProvider(GameProvider):
    """Generate known vectors without calling a network provider."""

    @property
    def embeddings_available(self) -> bool:
        """Enable embedding work for this test."""
        return True

    async def embedding(self, text: str) -> list[float]:
        """Separate tea memories from other observations."""
        return vector(1, 0) if "차" in text else vector(0, 1)


async def test_embeddings_isolation_backfill_and_reflection(
    db_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify exact ranking, deduplication, and independence of chronological reflection."""
    async with transaction(db_settings) as db:
        created = await gameplay.create_game(db, uuid4())
        actors = await db.all(
            "SELECT npc_actor_id FROM game.npc_states WHERE session_id=:sid ORDER BY npc_actor_id",
            sid=created["id"],
        )
        other_game = await gameplay.create_game(db, uuid4())
        other = await db.one(
            "SELECT npc_actor_id FROM game.npc_states WHERE session_id=:sid LIMIT 1",
            sid=other_game["id"],
        )
    sid, npc = created["id"], actors[0]["npc_actor_id"]
    other_npc = actors[1]["npc_actor_id"]
    assert other is not None
    first = await observation(db_settings, sid, npc, "차를 마셨다.")
    second = await observation(db_settings, sid, npc, "차는 따뜻했다.")
    recent = await observation(db_settings, sid, npc, "집에 돌아왔다.")
    await observation(db_settings, sid, other_npc, "다른 인물이 차를 마셨다.")
    await observation(db_settings, other_game["id"], other["npc_actor_id"], "다른 게임의 차")
    async with transaction(db_settings) as db:
        assert (await memories.relevant_memories(db, sid, npc, vector(1, 0)))[0]["seq"] == recent
        await db.execute(
            "DELETE FROM integration.game_jobs WHERE session_id=:sid AND kind='embed'",
            sid=sid,
        )
        await memories.queue_reflection(db, sid, npc, force=True)
        job = await claim(db, embeddings=False)
        assert job is not None
        assert job["kind"] == "reflect"
    provider = GameProvider(db_settings)

    async def new_observation(_instructions: str, _content: str, fallback: str) -> str:
        await observation(db_settings, sid, npc, "성찰 도중 관찰")
        return fallback

    monkeypatch.setattr(provider, "text", new_observation)
    await reflect(db_settings, provider, job)
    async with transaction(db_settings) as db:
        result = await memories.latest_reflection(db, sid, npc)
        assert result is not None
        assert result["from_seq"] == 0
        assert result["through_seq"] == recent
        pending = await memories.observations(db, sid, npc, result["through_seq"], result["seq"])
        assert [row["content"] for row in pending] == ["성찰 도중 관찰"]
    assert await backfill(db_settings) > 0
    assert await backfill(db_settings) == 0
    await drain(db_settings, VectorProvider(db_settings))
    async with transaction(db_settings) as db:
        ranked = await memories.relevant_memories(db, sid, npc, vector(1, 0))
        assert [row["seq"] for row in ranked[:2]] == [second, first]
        assert {row["content"] for row in ranked}.isdisjoint(
            {"다른 인물이 차를 마셨다.", "다른 게임의 차"}
        )
        with pytest.raises(DataError):
            async with db.session.begin_nested():
                await db.execute("SELECT CAST('[1,2]' AS public.vector(1536))")
        with pytest.raises(IntegrityError):
            async with db.session.begin_nested():
                await db.insert(
                    "game.conversations",
                    id=uuid4(),
                    session_id=sid,
                    npc_actor_id=other["npc_actor_id"],
                )


async def test_midnight_boundary_persists(db_settings: Settings) -> None:
    """Accept the last instant before the real cutoff and retain the date at midnight."""
    async with transaction(db_settings) as db:
        created = await gameplay.create_game(db, uuid4())
        sid = UUID(str(created["id"]))
        await db.execute(
            "UPDATE game.chat_windows SET start_hour=23 WHERE session_id=:sid",
            sid=sid,
        )
    await drain(db_settings, GameProvider(db_settings))
    async with transaction(db_settings) as db:
        current = await db.game(sid, lock=True)
        window = await gameplay.window_for(db, current)
        assert window is not None
        db.now = window["closes_at"] - timedelta(microseconds=1)
        assert (await gameplay.require_chat(db, current))["id"] == window["id"]
        expires = window["closes_at"]
    async with transaction(db_settings) as db:
        db.now = expires
        home = await gameplay.home(db, sid)
        assert home["chat_window"]["status"] == "closed"
        assert home["game_date"] == gameplay.STORY_START
        assert home["game_time"].date() == gameplay.STORY_START + gameplay.DAY


async def test_concurrent_bookings_and_late_reply(db_settings: Settings) -> None:
    """Serialize competing approvals and retain replies to messages already accepted."""
    provider = GameProvider(db_settings)
    async with transaction(db_settings) as db:
        game = await gameplay.create_game(db, uuid4())
        sid = game["id"]
        rooms = await db.all("SELECT id FROM game.conversations WHERE session_id=:sid", sid=sid)
    await drain(db_settings, provider)

    async def propose(cid: UUID) -> UUID:
        async with transaction(db_settings) as db:
            card = await appointments.create_player_proposal(
                db,
                sid,
                cid,
                uuid4(),
                {
                    "kind": "direct",
                    "starts_at": f"{gameplay.STORY_START}T20:00:00",
                    "place": "막차 종점 앞",
                    "activity": None,
                },
            )
            return card["id"]

    first, second = await asyncio.gather(*(propose(room["id"]) for room in rooms))
    await asyncio.gather(*(process_one(db_settings, provider) for _ in rooms))
    async with transaction(db_settings) as db:
        cards = [await appointments.proposal(db, sid, pid) for pid in (first, second)]
        assert {card["status"] for card in cards} == {"confirmed", "expired"}
        assert (
            await db.count(
                "SELECT count(*) FROM game.appointment_reservations WHERE session_id=:sid",
                sid=sid,
            )
        ) == len(rooms)
        cutoff = db.now - timedelta(minutes=1)
        await db.execute(
            "UPDATE game.chat_windows SET opened_at=:opened, closes_at=:cutoff "
            "WHERE session_id=:sid",
            opened=cutoff - gameplay.HOUR,
            cutoff=cutoff,
            sid=sid,
        )
        db.now = cutoff - timedelta(microseconds=1)
        sent = await messenger.send(db, sid, rooms[0]["id"], uuid4(), "나중에 답장해도 괜찮아.")
    await drain(db_settings, provider)
    async with transaction(db_settings) as db:
        window = await db.one("SELECT status FROM game.chat_windows WHERE session_id=:sid", sid=sid)
        assert window is not None
        assert window["status"] == "closed"
        reply = await db.one(
            "SELECT id FROM game.conversation_items WHERE session_id=:sid AND reply_to_item_id=:id",
            sid=sid,
            id=sent["id"],
        )
        assert reply is not None
