"""Play a published generated scene through the normal game and snapshot APIs."""

# ruff: noqa: S101

import asyncio
import os
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from http import HTTPStatus
from pathlib import Path
from secrets import token_urlsafe
from uuid import UUID, uuid4

import pytest
from httpx2 import AsyncClient, Response
from pydantic import BaseModel, SecretStr
from sqlalchemy import select

from app.agents.model import OpenAIProposalModel
from app.agents.schemas import (
    ActorInput,
    AnalysisInput,
    DialogueBlockInput,
    SceneDraftInput,
    ScenePlanInput,
)
from app.generation import configured_graph
from app.history import HistoryWriter
from app.main import app
from app.scenario_content import ScenarioDraft
from app.scenarios import register_and_publish
from app.schema import event_observers, game_events, game_sessions
from app.sessions import SessionStore
from app.settings import Settings
from tests.test_api_contract import account_headers

pytestmark = pytest.mark.anyio
ROOT = "/api/game"


class SceneModel:
    """Produce deterministic responses while using the actual graph and checkpoint APIs."""

    def __init__(self) -> None:
        """Capture calls for replay and analysis checks."""
        self.calls: list[BaseModel] = []

    def propose(
        self, _instructions: str, context: BaseModel, _schema: type[BaseModel], /
    ) -> object:
        """Produce one response appropriate to the current role."""
        self.calls.append(context)
        match context:
            case ScenePlanInput():
                return {
                    "objective": context.objective,
                    "guidance": "차분하게",
                    "required_events": [],
                    "turn_limit": context.turn_limit,
                }
            case SceneDraftInput():
                return {
                    "narration": "카페에 도착했다.",
                    "decision": {
                        "name": "pick",
                        "prompt": "무엇을 할까?",
                        "choices": [
                            {"name": "invite", "label": "초대한다."},
                            {"name": "wait", "label": "기다린다."},
                            {"name": "leave", "label": "돌아간다."},
                        ],
                    },
                }
            case DialogueBlockInput():
                return {
                    "objective": "reaction" if context.choice_id else "opening",
                    "guidance": "차분하게",
                    "participants": ["heroine_a", "heroine_b"],
                    "first_speaker": "heroine_a",
                    "max_turns": 3,
                }
            case ActorInput():
                if context.block.objective == "opening":
                    reply = {"dialogue": "밖에 눈이 와.", "end_block": True}
                elif context.character_id == "heroine_a":
                    reply = {
                        "dialogue": "좋아!",
                        "next_speaker": "heroine_b",
                        "emotion_proposal": {
                            "kind": "happy",
                            "intensity": 2,
                            "trigger_event_id": context.recent_events[-1].event_id,
                        },
                    }
                else:
                    reply = {"dialogue": "나도 갈게.", "end_block": True}
                return reply
            case AnalysisInput():
                return {
                    "choice_id": context.choice_id,
                    "event_id": context.choice_event_id,
                    "affection_delta_proposal": {},
                    "memory_importance": 0.8,
                    "reason": "약속이 성립했다.",
                }
        message = f"Unexpected model context: {type(context).__name__}"
        raise AssertionError(message)


@pytest.fixture(params=["sqlite", "postgresql"])
def settings(tmp_path: Path, request: pytest.FixtureRequest) -> Settings:
    """Use the same dialect for the game store and the generation checkpoint service."""
    if request.param == "postgresql":
        dsn = os.getenv("TEST_DATABASE_URL")
        if dsn is None:
            pytest.skip("Set TEST_DATABASE_URL to a disposable migrated PostgreSQL database")
    else:
        dsn = f"sqlite:///{tmp_path / 'game.db'}"
    return Settings(database_url=SecretStr(dsn), jwt_secret_key=SecretStr(token_urlsafe(32)))


@pytest.fixture
def install_graph(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[[SceneModel], None]]:
    """Restart the production checkpoint lifecycle with an injected model in each dialect."""
    config = settings.model_copy(
        update={"openai_api_key": SecretStr("test-only"), "openai_model": "test-model"}
    )
    with ExitStack() as scope:

        def install(model: SceneModel) -> None:
            scope.close()
            store = app.state.session_store
            monkeypatch.setattr(OpenAIProposalModel, "from_settings", lambda _settings: model)
            graph = scope.enter_context(configured_graph(config, store.engine.url))
            app.state.session_store = SessionStore(store.engine, graph)

        yield install


def _publish() -> UUID:
    fixture = Path(__file__).with_name("fixtures") / "generated_scene.json"
    draft = ScenarioDraft.model_validate_json(fixture.read_bytes())
    draft.name = f"generated_{uuid4().hex}"
    with app.state.session_store.engine.begin() as connection:
        return register_and_publish(connection, draft)


async def _start(client: AsyncClient, headers: dict[str, str]) -> dict:
    response = await client.post(
        f"{ROOT}/sessions",
        headers=headers,
        json={
            "scenario_id": str(_publish()),
            "client_request_id": str(uuid4()),
        },
    )
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()


async def _move(
    client: AsyncClient,
    headers: dict[str, str],
    step: dict,
    *,
    choice: str | None = None,
) -> dict:
    response = await _move_request(client, headers, step, choice=choice)
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()


async def _move_request(
    client: AsyncClient, headers: dict[str, str], step: dict, *, choice: str | None = None
) -> Response:
    action = "choices" if choice is not None else "advance"
    payload = {"revision": step["revision"]}
    if choice is not None:
        payload["choice_id"] = choice
    return await client.post(
        f"{ROOT}/sessions/{step['id']}/{action}", headers=headers, json=payload
    )


def _line(step: dict) -> str:
    (line,) = step["scene"]["lines"]
    return line["text"]


async def _pending(client: AsyncClient, headers: dict[str, str]) -> dict:
    first = await _start(client, headers)
    intro = await _move(client, headers, first)
    opening = await _move(client, headers, intro)
    pending = await _move(client, headers, opening)
    assert [_line(step) for step in (first, intro, opening, pending)] == [
        "눈길을 걸었다.",
        "카페에 도착했다.",
        "밖에 눈이 와.",
        "무엇을 할까?",
    ]
    assert pending["status"] == "awaiting_choice"
    return pending


def _committed(step: dict) -> tuple[dict, list]:
    session_id = UUID(step["id"])
    with app.state.session_store.engine.connect() as connection:
        cursor = connection.execute(
            select(game_sessions.c.state).where(game_sessions.c.id == session_id)
        ).scalar_one()
        events = connection.execute(
            select(game_events)
            .where(game_events.c.session_id == session_id)
            .order_by(game_events.c.sequence)
        ).all()
    return cursor, events


async def test_restart_choice_and_snapshot_fork(
    client: AsyncClient,
    install_graph: Callable[[SceneModel], None],
) -> None:
    """Restart from a persisted choice, enforce the revision and fork the saved scene."""
    model = SceneModel()
    install_graph(model)
    headers = await account_headers(client, f"{uuid4().hex}@example.com")
    pending = await _pending(client, headers)
    pending_cursor, _ = _committed(pending)
    snapshot = await client.post(
        f"{ROOT}/sessions/{pending['id']}/snapshots",
        headers=headers,
        json={"revision": pending["revision"]},
    )
    assert snapshot.status_code == HTTPStatus.CREATED, snapshot.text
    install_graph(model)
    latest = await client.get(f"{ROOT}/sessions/latest", headers=headers)
    assert latest.json() == pending
    invalid = await _move_request(client, headers, pending, choice="missing")
    assert invalid.status_code == HTTPStatus.UNPROCESSABLE_ENTITY

    left, right = await asyncio.gather(
        *[_move_request(client, headers, pending, choice="invite") for _ in range(2)]
    )
    assert {left.status_code, right.status_code} == {HTTPStatus.OK, HTTPStatus.CONFLICT}
    first_reaction = (left if left.status_code == HTTPStatus.OK else right).json()
    second = await _move(client, headers, first_reaction)
    ending = await _move(client, headers, second)
    assert [_line(step) for step in (first_reaction, second, ending)] == [
        "좋아!",
        "나도 갈게.",
        "함께 길을 걸었다.",
    ]
    assert ending["status"] == "ended"

    fork_response = await client.post(
        f"{ROOT}/snapshots/{snapshot.json()['id']}/restore",
        headers=headers,
        json={"client_request_id": str(uuid4())},
    )
    assert fork_response.status_code == HTTPStatus.CREATED, fork_response.text
    fork = fork_response.json()
    assert fork["scene"] == pending["scene"]
    fork_cursor, fork_events = _committed(fork)
    source_cursor, source_events = _committed(ending)
    assert source_cursor["generated"] is None
    assert [row.payload["status"] for row in source_events if row.type == "choice_analysis"] == [
        "accepted"
    ]
    assert fork_cursor["generated"]["thread_id"] != pending_cursor["generated"]["thread_id"]
    assert not {row.id for row in fork_events} & {row.id for row in source_events}
    assert fork_cursor["generated"]["progress"]["opening"]["turns"][0]["event_id"] in {
        str(row.id) for row in fork_events
    }
    moved_fork = await _move(client, headers, fork, choice="wait")
    assert _line(moved_fork) == "좋아!"
    _, after = _committed(moved_fork)
    assert [row.payload["choice_name"] for row in after if row.type == "choice_confirmed"] == [
        "wait"
    ]
    assert [
        row.payload["choice_name"] for row in source_events if row.type == "choice_confirmed"
    ] == ["invite"]
    assert sum(isinstance(call, AnalysisInput) for call in model.calls) == 1


async def test_ready_checkpoint_survives_game_transaction_failure(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    install_graph: Callable[[SceneModel], None],
) -> None:
    """Retry a durable ready result without calling the model or duplicating confirmed history."""
    model = SceneModel()
    install_graph(model)
    headers = await account_headers(client, f"{uuid4().hex}@example.com")
    beginning = await _start(client, headers)

    def fail_after_history(self: HistoryWriter, *args: object) -> None:
        original(self, *args)
        message = "commit interrupted"
        raise RuntimeError(message)

    original = HistoryWriter.record_generated
    with monkeypatch.context() as patch:
        patch.setattr(HistoryWriter, "record_generated", fail_after_history)
        with pytest.raises(RuntimeError, match="commit interrupted"):
            await _move(client, headers, beginning)

    assert [row.payload["text"] for row in _committed(beginning)[1]] == ["눈길을 걸었다."]
    calls = len(model.calls)
    install_graph(model)
    intro = await _move(client, headers, beginning)
    assert _line(intro) == "카페에 도착했다."
    assert len(model.calls) == calls
    opening = await _move(client, headers, intro)
    with app.state.session_store.engine.connect() as connection:
        observers = connection.execute(
            select(event_observers).where(event_observers.c.session_id == UUID(opening["id"]))
        ).all()
    assert {row.observation_type for row in observers} == {"experienced", "witnessed"}
