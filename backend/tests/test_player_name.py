"""Save the prologue display name on an owned game session."""

# ruff: noqa: S101

from http import HTTPStatus
from uuid import uuid4

import pytest
from httpx import AsyncClient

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
