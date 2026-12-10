"""Health check route for the API service."""

from fastapi import APIRouter

router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    """Return the API's liveness status."""
    return {"status": "ok"}
