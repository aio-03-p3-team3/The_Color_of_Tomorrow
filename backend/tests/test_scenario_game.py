"""Regression checks for publishing and playing the fixed scenario."""

# ruff: noqa: S101

import asyncio
import os
from http import HTTPStatus
from pathlib import Path
from secrets import token_urlsafe
from uuid import UUID, uuid4

import pytest
from httpx2 import AsyncClient, Response
from pydantic import SecretStr
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.main import app
from app.scenarios import InvalidScenarioError, prologue_v1, validate_draft
from app.schema import (
    character_memories,
    character_states,
    event_observers,
    game_events,
    scene_runs,
)
from app.settings import Settings
from tests.test_api_contract import account_headers

pytestmark = pytest.mark.anyio
ROOT = "/api/game/sessions"
MAX_STEPS = 160


@pytest.fixture(params=["sqlite", "postgresql"])
def settings(tmp_path: Path, request: pytest.FixtureRequest) -> Settings:
    """Run this suite on SQLite and an optional migrated PostgreSQL 17 database."""
    if request.param == "postgresql":
        dsn = os.getenv("TEST_DATABASE_URL")
        if dsn is None:
            pytest.skip("Set TEST_DATABASE_URL to the disposable PostgreSQL test database")
    else:
        dsn = f"sqlite:///{tmp_path / 'game.db'}"
    return Settings(
        database_url=SecretStr(dsn),
        jwt_secret_key=SecretStr(token_urlsafe(32)),
    )


async def start_game(client: AsyncClient, headers: dict[str, str]) -> Response:
    """Start a published game with a fresh request key."""
    created = await client.post(ROOT, json={"client_request_id": str(uuid4())}, headers=headers)
    assert created.status_code == HTTPStatus.CREATED, created.text
    UUID(created.json()["scenario_id"])
    return created


async def play_to_stop(
    client: AsyncClient, headers: dict[str, str], response: Response
) -> tuple[Response, set[str]]:
    """Advance until the next decision or ending and collect traversed scenes."""
    scene_names = set()
    for _ in range(MAX_STEPS):
        view = response.json()
        scene_names.add(view["scene"]["id"])
        if view["status"] != "reading":
            return response, scene_names
        response = await client.post(
            f"{ROOT}/{view['id']}/advance", json={"revision": view["revision"]}, headers=headers
        )
        assert response.status_code == HTTPStatus.OK, response.text
    pytest.fail("Story did not reach the next choice or ending")


async def choose(client: AsyncClient, headers: dict[str, str], at: Response, name: str) -> Response:
    """Apply a choice using the revision at which it was presented."""
    saved = at.json()
    return await client.post(
        f"{ROOT}/{saved['id']}/choices",
        json={"revision": saved["revision"], "choice_id": name},
        headers=headers,
    )


@pytest.mark.parametrize("letter", ["a", "b", "c"])
async def test_prologue_fixed_branches(client: AsyncClient, letter: str) -> None:
    """Play only the selected reaction and date, then the common Christmas scene."""
    headers = await account_headers(client, f"{uuid4().hex}@example.com")
    start = await start_game(client, headers)
    assert start.json()["scene"]["id"] == "cafe_opening"
    assert start.json()["scene"]["lines"][0]["text"].startswith("궁 담장을 따라")
    invitation, scenes = await play_to_stop(client, headers, start)
    assert scenes == {"cafe_opening", "cafe_invitation"}
    assert invitation.json()["status"] == "awaiting_choice"

    before = invitation.json()
    blocked = await client.post(
        f"{ROOT}/{before['id']}/advance", headers=headers, json={"revision": before["revision"]}
    )
    assert blocked.status_code == HTTPStatus.CONFLICT
    choice = f"invite_heroine_{letter}"
    confirmed = await choose(client, headers, invitation, choice)
    assert confirmed.status_code == HTTPStatus.OK, confirmed.text
    stale = await choose(client, headers, invitation, choice)
    assert stale.status_code == HTTPStatus.CONFLICT
    assert stale.json()["detail"]["code"] == "STALE_REVISION"

    confession, scenes = await play_to_stop(client, headers, confirmed)
    assert scenes == {f"cafe_reaction_{letter}", f"date_{letter}", "christmas_confession"}
    assert confession.json()["scene"]["date"] == "12-25"
    final = await choose(client, headers, confession, f"confess_heroine_{letter}")
    assert final.status_code == HTTPStatus.OK, final.text
    assert final.json()["ending"] == {"outcome": "couple", "target_id": f"heroine_{letter}"}


@pytest.mark.parametrize("field", ["asset", "required", "jump"])
def test_publication_validates_version_references(field: str) -> None:
    """Reject content whose media, choice prerequisite or destination is missing."""
    draft = prologue_v1()
    opening, invitation, reaction, *_ = draft.events
    match field:
        case "asset":
            opening.content.background_id = "missing_background"
        case "required":
            assert reaction.required is not None
            reaction.required.choice_name = "missing_choice"
        case "jump":
            opening.content.jump_to = "missing_scene"
    assert invitation.name == "cafe_invitation"
    with pytest.raises(InvalidScenarioError):
        validate_draft(draft)


def _memory_rows(session_id: UUID) -> dict[str, tuple]:
    with app.state.session_store.engine.connect() as connection:
        rows = connection.execute(
            select(
                character_states.c.name,
                event_observers.c.observation_type,
                event_observers.c.event_id,
                character_memories.c.known_fact,
                character_memories.c.interpretation,
                game_events.c.reported_event_id,
                character_states.c.hidden_affection,
            )
            .select_from(
                character_memories.join(event_observers)
                .join(
                    character_states, event_observers.c.character_state_id == character_states.c.id
                )
                .join(game_events, event_observers.c.event_id == game_events.c.id)
            )
            .where(event_observers.c.session_id == session_id)
        ).all()
        return {row.name: row for row in rows}


async def test_private_memory_and_concurrent_retry(client: AsyncClient) -> None:
    """Record the promise once for A and B and give C a later source event."""
    headers = await account_headers(client, f"{uuid4().hex}@example.com")
    started = await start_game(client, headers)
    session_id = UUID(started.json()["id"])
    invitation, _ = await play_to_stop(client, headers, started)
    left, right = await asyncio.gather(
        choose(client, headers, invitation, "invite_heroine_a"),
        choose(client, headers, invitation, "invite_heroine_a"),
    )
    assert {left.status_code, right.status_code} == {HTTPStatus.OK, HTTPStatus.CONFLICT}
    next_step = left if left.status_code == HTTPStatus.OK else right
    for _ in range(MAX_STEPS):
        view = next_step.json()
        if view["scene"]["id"] == "date_a":
            break
        next_step = await client.post(
            f"{ROOT}/{session_id}/advance", headers=headers, json={"revision": view["revision"]}
        )
        assert next_step.status_code == HTTPStatus.OK, next_step.text
    assert next_step.json()["scene"]["id"] == "date_a"
    before = _memory_rows(session_id)
    assert set(before) == {"heroine_a", "heroine_b"}
    a, b = before["heroine_a"], before["heroine_b"]
    assert a.event_id == b.event_id
    assert a.known_fact == b.known_fact
    assert a.interpretation != b.interpretation
    assert (a.observation_type, b.observation_type) == ("experienced", "witnessed")
    assert a.hidden_affection is None

    await play_to_stop(client, headers, next_step)
    after = _memory_rows(session_id)
    assert set(after) == {"heroine_a", "heroine_b", "heroine_c"}
    c = after["heroine_c"]
    assert c.observation_type == "told"
    assert c.event_id != a.event_id
    assert c.reported_event_id == a.event_id
    assert c.known_fact != a.known_fact
    engine = app.state.session_store.engine
    with engine.connect() as connection:
        confirmed = (
            connection.execute(
                select(game_events.c.id).where(
                    game_events.c.session_id == session_id, game_events.c.type == "choice_confirmed"
                )
            )
            .scalars()
            .all()
        )
        a_state = connection.execute(
            select(character_states).where(
                character_states.c.session_id == session_id, character_states.c.name == "heroine_a"
            )
        ).one()
    assert len(confirmed) == 1
    assert a_state.trigger_event_id == a.event_id
    assert (a_state.emotion_kind, a_state.emotion_intensity) == ("joy", 1)


async def test_history_rejects_cross_session_references(client: AsyncClient) -> None:
    """Reject an event referencing a scene run owned by another session."""
    headers = await account_headers(client, f"{uuid4().hex}@example.com")
    first = UUID((await start_game(client, headers)).json()["id"])
    second = UUID((await start_game(client, headers)).json()["id"])
    engine = app.state.session_store.engine
    with engine.connect() as connection:
        foreign_run = connection.execute(
            select(scene_runs.c.id).where(scene_runs.c.session_id == second)
        ).scalar_one()
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            update(game_events)
            .where(game_events.c.session_id == first)
            .values(scene_run_id=foreign_run)
        )
