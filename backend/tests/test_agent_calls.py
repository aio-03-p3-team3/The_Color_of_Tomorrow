"""Authorize development SSE and keep monitored payloads free of model text."""

# ruff: noqa: S101

import json
from collections.abc import AsyncIterator
from http import HTTPStatus
from pathlib import Path
from secrets import token_urlsafe
from uuid import UUID, uuid4

import pytest
from httpx2 import ASGITransport, AsyncClient
from pydantic import BaseModel, SecretStr

from app.agent_monitor import AgentCall, AgentCallMonitor
from app.agents.model import InvalidModelResponseError, request_proposal
from app.agents.runtime import SceneRuntime
from app.agents.schemas import ActorProposal
from app.api import agent_calls
from app.main import create_app
from app.settings import Settings
from tests.test_api_contract import account_headers


class BrokenModel:
    """Return private-looking text that cannot be parsed as an Actor proposal."""

    def propose(
        self, _instructions: str, _context: BaseModel, _schema: type[BaseModel], /
    ) -> object:
        """Provide an invalid structured reply."""
        return {"dialogue": "", "private_fact": "private response text"}


@pytest.mark.anyio
async def test_call_outcomes_and_resumed_stream_never_include_model_text() -> None:
    """Pair start and failure events and resume the feed after a cursor."""
    monitor = AgentCallMonitor()
    session_id = uuid4()
    runtime = SceneRuntime(session_id=session_id, scene_id="cafe", monitor=monitor)
    with pytest.raises(InvalidModelResponseError):
        request_proposal(
            BrokenModel(),
            instructions="private system prompt",
            context=ActorProposal(dialogue="private actor data"),
            schema=ActorProposal,
            trace=runtime.track("actor", "write_utterance", attempt=2, block_id=uuid4()),
        )
    with monitor.track(
        AgentCall(session_id=uuid4(), scene_id="other", agent="director", purpose="plan_scene")
    ):
        pass
    (first, started), (last, failed) = monitor.after(session_id, 0)
    assert last > first
    assert started.call_id == failed.call_id
    assert started.status == "started"
    assert failed.status == "failed"
    assert failed.duration_ms is not None
    assert failed.error_code == "MODEL_CALL_FAILED"

    events = agent_calls.stream_events(monitor, session_id, first)
    frame = await anext(events)
    await events.aclose()
    assert frame.startswith(f"id: {last}\nevent: agent-call\n")
    assert "private" not in frame
    assert '"attempt":2' in frame


@pytest.mark.anyio
async def test_development_stream_requires_the_session_owner(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Register only on an explicit development app and authorize before streaming."""
    settings = Settings(
        app_env="development",
        database_url=SecretStr(f"sqlite:///{tmp_path / 'monitor.db'}"),
        jwt_secret_key=SecretStr(token_urlsafe(32)),
        openai_api_key=None,
        openai_model=None,
    )
    development = create_app(settings)
    production = create_app(settings.model_copy(update={"app_env": "production"}))
    route = "/api/dev/sessions/{session_id}/agent-calls"
    assert route in development.openapi()["paths"]
    assert route not in production.openapi()["paths"]

    live_stream = agent_calls.stream_events

    async def one_event(
        monitor: AgentCallMonitor, session_id: UUID, sequence: int
    ) -> AsyncIterator[str]:
        events = live_stream(monitor, session_id, sequence)
        try:
            yield await anext(events)
        finally:
            await events.aclose()

    monkeypatch.setattr(agent_calls, "stream_events", one_event)
    async with (
        development.router.lifespan_context(development),
        AsyncClient(
            transport=ASGITransport(app=development), base_url="http://testserver"
        ) as client,
    ):
        owner = await account_headers(client, "monitor-owner@example.com")
        other = await account_headers(client, "monitor-other@example.com")
        session = await client.post(
            "/api/game/sessions", headers=owner, json={"client_request_id": str(uuid4())}
        )
        assert session.status_code == HTTPStatus.CREATED
        session_id = UUID(session.json()["id"])
        monitor = development.state.agent_monitor
        with monitor.track(
            AgentCall(
                session_id=session_id, scene_id="opening", agent="director", purpose="plan_scene"
            )
        ):
            pass
        (started_id, _), (_, succeeded) = monitor.after(session_id, 0)
        path = route.format(session_id=session_id)
        assert (await client.get(path)).status_code == HTTPStatus.UNAUTHORIZED
        assert (await client.get(path, headers=other)).status_code == HTTPStatus.NOT_FOUND
        authorized = await client.get(path, headers={**owner, "Last-Event-ID": str(started_id)})
        assert authorized.status_code == HTTPStatus.OK
        assert authorized.headers["content-type"].startswith("text/event-stream")
        data = next(
            line.removeprefix("data: ")
            for line in authorized.text.splitlines()
            if line.startswith("data: ")
        )
        assert json.loads(data) == succeeded.model_dump(mode="json")
