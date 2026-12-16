"""Request-local graph services kept out of saved game state."""

from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from uuid import UUID

from app.agent_monitor import Agent, AgentCall, AgentCallMonitor
from app.agents.schemas import KnownEvent

type Recall = Callable[[SceneRuntime, str, str], list[KnownEvent]]


@dataclass(frozen=True, slots=True)
class SceneRuntime:
    """Scope memories and telemetry to the server-selected game session."""

    session_id: UUID
    scene_id: str
    monitor: AgentCallMonitor | None = None
    recall: Recall | None = None
    # Leave the choice analysis to the server's background pool (see GenerationService).
    defer_analysis: bool = False

    def track(
        self,
        agent: Agent,
        purpose: str,
        *,
        attempt: int = 1,
        block_id: UUID | None = None,
        character_id: str | None = None,
    ) -> AbstractContextManager[None]:
        """Time a single invocation when development telemetry is enabled."""
        if self.monitor is None:
            return nullcontext()
        return self.monitor.track(
            AgentCall(
                session_id=self.session_id,
                scene_id=self.scene_id,
                agent=agent,
                purpose=purpose,
                attempt=attempt,
                block_id=block_id,
                character_id=character_id,
            )
        )
