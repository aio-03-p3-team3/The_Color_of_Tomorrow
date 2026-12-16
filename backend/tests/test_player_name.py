"""Save the prologue display name on an owned game session."""

# ruff: noqa: S101

from http import HTTPStatus
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.given_names import fill_given_names
from app.scenario_content import GenerateDialogue, Narration
from app.scenarios import prologue_v11, validate_draft
from tests.test_api_contract import account_headers
from tests.test_scenario_game import ROOT, settings, start_game  # noqa: F401

pytestmark = pytest.mark.anyio


async def test_player_name_is_saved_with_default_and_validation(client: AsyncClient) -> None:
    """Blank becomes 강이준, the real name is refused, and other accounts cannot read it."""
    headers = await account_headers(client, f"{uuid4().hex}@example.com")
    session_id = (await start_game(client, headers)).json()["id"]
    url = f"{ROOT}/{session_id}/player-name"

    assert (await client.get(url, headers=headers)).json() == {"player_name": None}

    blank = await client.put(url, json={"name": "   "}, headers=headers)
    assert blank.status_code == HTTPStatus.OK, blank.text
    assert blank.json() == {"player_name": "강이준"}

    refused = await client.put(url, json={"name": "이 율"}, headers=headers)
    assert refused.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    invalid = await client.put(url, json={"name": "<script>"}, headers=headers)
    assert invalid.status_code == HTTPStatus.UNPROCESSABLE_ENTITY

    saved = await client.put(url, json={"name": "  하준  "}, headers=headers)
    assert saved.json() == {"player_name": "하준"}
    assert (await client.get(url, headers=headers)).json() == {"player_name": "하준"}

    stranger = await account_headers(client, f"{uuid4().hex}@example.com")
    hidden = await client.get(url, headers=stranger)
    assert hidden.status_code == HTTPStatus.NOT_FOUND


async def test_restored_save_keeps_the_player_name(client: AsyncClient) -> None:
    """Loading a save brings back the alias chosen before saving."""
    headers = await account_headers(client, f"{uuid4().hex}@example.com")
    view = (await start_game(client, headers)).json()
    await client.put(f"{ROOT}/{view['id']}/player-name", json={"name": "하준"}, headers=headers)
    saved = await client.post(
        f"{ROOT}/{view['id']}/snapshots", json={"revision": view["revision"]}, headers=headers
    )
    assert saved.status_code == HTTPStatus.CREATED, saved.text
    restored = await client.post(
        f"/api/game/snapshots/{saved.json()['id']}/restore",
        json={"client_request_id": str(uuid4())},
        headers=headers,
    )
    assert restored.status_code == HTTPStatus.CREATED, restored.text
    name = await client.get(f"{ROOT}/{restored.json()['id']}/player-name", headers=headers)
    assert name.json() == {"player_name": "하준"}


async def test_the_player_names_the_app_and_saves_keep_it(client: AsyncClient) -> None:
    """The app name is the player's: default when blank, kept across saves, others' refused."""
    headers = await account_headers(client, f"{uuid4().hex}@example.com")
    stranger = await account_headers(client, f"{uuid4().hex}@example.com")
    view = (await start_game(client, headers)).json()
    url = f"{ROOT}/{view['id']}/given-names"
    assert (await client.get(url, headers=headers)).json() == {"given_names": {}}
    blank = await client.put(url, json={"key": "app_name", "name": "  "}, headers=headers)
    assert blank.json() == {"given_names": {"app_name": "한자리"}}
    bad = await client.put(url, json={"key": "app_name", "name": "<b>앱</b>"}, headers=headers)
    assert bad.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    unknown = await client.put(url, json={"key": "team", "name": "모여라"}, headers=headers)
    assert unknown.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    named = await client.put(url, json={"key": "app_name", "name": " 모여라 "}, headers=headers)
    assert named.json() == {"given_names": {"app_name": "모여라"}}
    hidden = await client.put(url, json={"key": "app_name", "name": "남의앱"}, headers=stranger)
    assert hidden.status_code == HTTPStatus.NOT_FOUND
    saved = await client.post(
        f"{ROOT}/{view['id']}/snapshots", json={"revision": view["revision"]}, headers=headers
    )
    restored = await client.post(
        f"/api/game/snapshots/{saved.json()['id']}/restore",
        json={"client_request_id": str(uuid4())},
        headers=headers,
    )
    names = await client.get(f"{ROOT}/{restored.json()['id']}/given-names", headers=headers)
    assert names.json() == {"given_names": {"app_name": "모여라"}}


def test_naming_moments_wait_for_the_player() -> None:
    """The app is never named by the script: a naming line, then the player's name in objectives."""
    draft = prologue_v11()
    validate_draft(draft)
    assert "한자리" not in draft.model_dump_json()
    pitch = next(event for event in draft.events if event.name == "hanjari_pitch")
    inputs = [step.input for step in pitch.content.steps if isinstance(step, Narration)]
    assert "app_name" in inputs
    named = [step for step in pitch.content.steps if isinstance(step, GenerateDialogue)][-1]
    assert fill_given_names(named.objective, {"app_name": "모여라"}).startswith(
        "율이 지은 앱 이름은 '모여라'"
    )
    assert fill_given_names("{앱이름}", None) == "한자리"
