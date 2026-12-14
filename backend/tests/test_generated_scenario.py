"""Publication and playback boundaries for generated dialogue steps."""

# ruff: noqa: S101

from http import HTTPStatus
from uuid import uuid4

import pytest
from httpx2 import AsyncClient
from pydantic import ValidationError
from sqlalchemy import select

from app.main import app
from app.scenario_content import GenerateDialogue, ScenarioDraft
from app.scenarios import InvalidScenarioError, register_and_publish, validate_draft
from app.schema import scenario_events, scenario_metadata
from tests.test_api_contract import account_headers

ROOT = "/api/game/sessions"


@pytest.fixture
def draft() -> ScenarioDraft:
    """Make a generated scene with an authored opening and a dialogue objective."""
    return ScenarioDraft.model_validate(
        {
            "name": "generated_test",
            "version": 1,
            "title": "카페에서",
            "start_date": "2026-12-10",
            "end_date": "2026-12-10",
            "catalog": {"backgrounds": ["cafe"], "music": [], "characters": {"heroine_a": []}},
            "events": [
                {
                    "name": "opening",
                    "game_date": "2026-12-10",
                    "event_order": 1,
                    "content": {
                        "mode": "generated",
                        "title": "겨울 카페",
                        "character_ids": ["heroine_a"],
                        "background_id": "cafe",
                        "steps": [
                            {"type": "narration", "text": "창밖에 눈이 내린다."},
                            {"type": "generate_dialogue", "objective": "다음 약속을 이야기한다."},
                        ],
                    },
                }
            ],
        }
    )


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("fixed", "generated mode requires"),
        ("no_marker", "generated mode requires"),
        ("no_cast", "requires a scene cast"),
        ("duplicate_cast", "duplicate character"),
        ("unknown_character", "unknown background, music, or character"),
        ("unknown_asset", "unknown background, music, or character"),
        ("unknown_destination", "must be a later scene"),
    ],
)
def test_publication_rejects_invalid_generated_scene(
    draft: ScenarioDraft, change: str, message: str
) -> None:
    """Apply generation-specific, catalog and branch checks before publishing."""
    content = draft.events[0].content
    match change:
        case "fixed":
            content.mode = "fixed"
        case "no_marker":
            content.steps.pop()
        case "no_cast":
            content.character_ids.clear()
        case "duplicate_cast":
            content.character_ids.append("heroine_a")
        case "unknown_character":
            content.character_ids.append("unknown_character")
        case "unknown_asset":
            content.background_id = "unknown_background"
        case "unknown_destination":
            content.jump_to = "unknown_scene"
    with pytest.raises(InvalidScenarioError, match=message):
        validate_draft(draft)


def test_generated_step_requires_an_objective() -> None:
    """An empty instruction cannot describe what a dialogue block should do."""
    with pytest.raises(ValidationError, match="objective"):
        GenerateDialogue(type="generate_dialogue", objective="  ")


@pytest.mark.anyio
@pytest.mark.parametrize("opens_with_generation", [True, False])
async def test_published_generation_step_preserves_the_last_committed_position(
    client: AsyncClient, draft: ScenarioDraft, *, opens_with_generation: bool
) -> None:
    """Persist the marker and keep it pending until an execution graph handles it."""
    if opens_with_generation:
        draft.events[0].content.steps.pop(0)
    with app.state.session_store.engine.begin() as connection:
        scenario_id = register_and_publish(connection, draft)
        status = connection.execute(
            select(scenario_metadata.c.status).where(scenario_metadata.c.id == scenario_id)
        ).scalar_one()
        content = connection.execute(
            select(scenario_events.c.content).where(scenario_events.c.scenario_id == scenario_id)
        ).scalar_one()
    assert status == "published"
    assert content["mode"] == "generated"
    assert content["steps"][-1] == {
        "type": "generate_dialogue",
        "objective": "다음 약속을 이야기한다.",
    }

    headers = await account_headers(client, "generated@example.com")
    started = await client.post(
        ROOT,
        json={"scenario_id": str(scenario_id), "client_request_id": str(uuid4())},
        headers=headers,
    )
    if opens_with_generation:
        assert started.status_code == HTTPStatus.SERVICE_UNAVAILABLE
        assert started.json()["detail"]["code"] == "GENERATED_DIALOGUE_UNAVAILABLE"
        latest = await client.get(f"{ROOT}/latest", headers=headers)
        assert latest.status_code == HTTPStatus.NOT_FOUND
        return

    assert started.status_code == HTTPStatus.CREATED
    previous = started.json()
    assert previous["scene"]["lines"][0]["text"] == "창밖에 눈이 내린다."
    session_path = f"{ROOT}/{previous['id']}"
    blocked = await client.post(
        f"{session_path}/advance", json={"revision": previous["revision"]}, headers=headers
    )
    assert blocked.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert blocked.json()["detail"]["code"] == "GENERATED_DIALOGUE_UNAVAILABLE"
    resumed = await client.get(session_path, headers=headers)
    assert resumed.json() == previous
