"""AutoHealing report: incidents and the automatic recovery rate (development only)."""

from fastapi import APIRouter

from app.api.dependencies import Store
from app.recovery import RecoverySummary

router = APIRouter(prefix="/api/dev", tags=["개발"])


@router.get("/recovery")
def recovery_summary(store: Store) -> RecoverySummary:
    """Count incidents and how many healed by a retry or by the interlude."""
    return store.recovery.summary()
