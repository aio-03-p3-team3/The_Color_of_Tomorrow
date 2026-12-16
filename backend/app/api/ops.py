"""Operations log for the demo: agent calls, AutoHealing results and blocked attacks."""

from collections import defaultdict

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.agent_monitor import AgentCallEvent, AgentCallMonitor
from app.api.dependencies import Store
from app.guard import GuardSummary
from app.lifecycle import LifecycleSummary
from app.recovery import RecoverySummary

router = APIRouter(prefix="/api/ops", tags=["운영"])


class AgentStats(BaseModel):
    """Calls of one agent role kept in memory since the server started."""

    agent: str
    calls: int
    failed: int
    average_ms: int | None


class OpsSummary(BaseModel):
    """Everything the operations screen shows, without any player or model text."""

    agents: list[AgentStats]
    calls: list[AgentCallEvent]
    recovery: RecoverySummary
    guard: GuardSummary
    server: LifecycleSummary


def _stats(calls: list[AgentCallEvent]) -> list[AgentStats]:
    grouped: dict[str, list[AgentCallEvent]] = defaultdict(list)
    for call in calls:
        grouped[call.agent].append(call)
    stats = []
    for agent, items in sorted(grouped.items()):
        durations = [item.duration_ms for item in items if item.duration_ms is not None]
        stats.append(
            AgentStats(
                agent=agent,
                calls=len(items),
                failed=sum(item.status == "failed" for item in items),
                average_ms=round(sum(durations) / len(durations)) if durations else None,
            )
        )
    return stats


@router.get("/summary")
def ops_summary(request: Request, store: Store) -> OpsSummary:
    """Read the operations log: recent agent calls, the recovery rate and blocked attacks."""
    monitor: AgentCallMonitor | None = getattr(request.app.state, "agent_monitor", None)
    every = monitor.recent(limit=1000) if monitor is not None else []
    return OpsSummary(
        agents=_stats(every),
        calls=every[:50],
        recovery=store.recovery.summary(),
        guard=store.guard.summary(),
        server=store.lifecycle.summary(),
    )
