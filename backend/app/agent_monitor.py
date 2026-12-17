"""Bounded, process-local telemetry for development agent calls."""

from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock
from time import monotonic, time_ns
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel

type Agent = Literal["director", "screenwriter", "staging", "actor", "analysis", "memory"]
type CallStatus = Literal["started", "succeeded", "failed"]

INPUT_SUMMARIES = {
    "plan_scene": "장면 목표와 게시 제약",
    "draft_scene": "장면 계획과 에셋 목록",
    "stage_scene": "감독 지시서와 등록된 배경·표정 목록",
    "plan_block": "장면 진행과 남은 턴",
    "write_script": "차례 목표, 등장인물 말투, 남은 턴",
    "write_utterance": "캐릭터 상태와 접근 가능한 사건",
    "analyze_choice": "확정 선택과 반응 블록",
    "embed_query": "현재 장면의 기억 검색 문맥",
    "embed_memories": "해당 캐릭터의 인덱싱 대기 기억",
}


class AgentCallEvent(BaseModel):
    """Public metadata for one model invocation, without its input or output text."""

    call_id: UUID
    session_id: UUID
    scene_id: str
    block_id: UUID | None
    agent: Agent
    purpose: str
    input_summary: str
    character_id: str | None
    attempt: int
    status: CallStatus
    started_at: datetime
    duration_ms: int | None = None
    error_code: str | None = None
    error_summary: str | None = None


@dataclass(frozen=True, slots=True)
class AgentCall:
    """The server-assigned scope and role of a model invocation."""

    session_id: UUID
    scene_id: str
    agent: Agent
    purpose: str
    block_id: UUID | None = None
    character_id: str | None = None
    attempt: int = 1


class AgentCallMonitor:
    """Publish events from model threads and replay them to development SSE clients."""

    def __init__(self, capacity: int = 1024) -> None:
        """Bound retention independently of how many clients subscribe."""
        self._events: deque[tuple[int, AgentCallEvent]] = deque(maxlen=capacity)
        self._lock = Lock()
        self._sequence = 0

    def after(self, session_id: UUID, sequence: int) -> list[tuple[int, AgentCallEvent]]:
        """Read retained events only for the selected session."""
        with self._lock:
            return [
                (index, event)
                for index, event in self._events
                if index > sequence and event.session_id == session_id
            ]

    def recent(self, limit: int = 50) -> list[AgentCallEvent]:
        """Return the latest finished calls of every session, newest first (operations log)."""
        with self._lock:
            finished = [event for _, event in self._events if event.status != "started"]
        return finished[::-1][:limit]

    @contextmanager
    def track(self, call: AgentCall) -> Iterator[None]:
        """Record a provider call and its terminal state without exposing provider errors."""
        start = AgentCallEvent(
            call_id=uuid4(),
            session_id=call.session_id,
            scene_id=call.scene_id,
            block_id=call.block_id,
            agent=call.agent,
            purpose=call.purpose,
            character_id=call.character_id,
            attempt=call.attempt,
            status="started",
            started_at=datetime.now(UTC),
            input_summary=INPUT_SUMMARIES.get(call.purpose, "에이전트 호출 문맥"),
        )
        began = monotonic()
        self._publish(start)
        try:
            yield
        except Exception:
            self._finish(start, began, "failed", error_code="MODEL_CALL_FAILED")
            raise
        else:
            self._finish(start, began, "succeeded")

    def _finish(
        self,
        event: AgentCallEvent,
        began: float,
        status: CallStatus,
        *,
        error_code: str | None = None,
    ) -> None:
        self._publish(
            event.model_copy(
                update={
                    "status": status,
                    "duration_ms": round((monotonic() - began) * 1000),
                    "error_code": error_code,
                    "error_summary": "모델 호출 또는 응답 검증에 실패했습니다."
                    if error_code
                    else None,
                }
            )
        )

    def _publish(self, event: AgentCallEvent) -> None:
        with self._lock:
            self._sequence = max(self._sequence + 1, time_ns() // 1000)
            self._events.append((self._sequence, event))
