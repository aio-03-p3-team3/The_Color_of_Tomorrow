"""Regression checks for publishing and playing the fixed scenario."""

# ruff: noqa: S101

import os
from http import HTTPStatus
from pathlib import Path
from secrets import token_urlsafe
from uuid import UUID, uuid4

import pytest
from httpx2 import AsyncClient, Response
from pydantic import SecretStr

from app.scenarios import InvalidScenarioError, prologue_v1, validate_draft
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
