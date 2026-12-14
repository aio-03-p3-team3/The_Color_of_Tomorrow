"""Serve owner-scoped agent call events in development."""

from asyncio import sleep
from collections.abc import AsyncIterator
from time import monotonic
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse

from app.agent_monitor import AgentCallMonitor
from app.api.auth import AccountOwner
from app.api.dependencies import Store

router = APIRouter(prefix="/api/dev", tags=["개발"])


async def stream_events(
    monitor: AgentCallMonitor,
    session_id: UUID,
    sequence: int,
) -> AsyncIterator[str]:
    """Replay retained events and keep the stream alive independently of model work."""
    heartbeat = monotonic() + 15
    while True:
        for index, event in monitor.after(session_id, sequence):
            sequence = index
            yield f"id: {index}\nevent: agent-call\ndata: {event.model_dump_json()}\n\n"
        if monotonic() >= heartbeat:
            yield ": keep-alive\n\n"
            heartbeat = monotonic() + 15
        await sleep(0.2)


@router.get("/sessions/{session_id}/agent-calls", response_class=StreamingResponse)
def agent_calls(
    session_id: UUID,
    request: Request,
    owner: AccountOwner,
    store: Store,
    last_event_id: Annotated[int | None, Header(ge=0)] = None,
) -> StreamingResponse:
    """Stream a session's calls after confirming its account owner."""
    store.read(session_id, owner)
    return StreamingResponse(
        stream_events(request.app.state.agent_monitor, session_id, last_event_id or 0),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
