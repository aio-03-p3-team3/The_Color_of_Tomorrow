"""Health check route for the API service."""

from fastapi import APIRouter

from app.api.errors import Error, error_responses

router = APIRouter(tags=["서비스 상태"])


@router.get("/health", summary="API 상태 확인", responses=error_responses(Error.INTERNAL_ERROR))
async def health() -> dict[str, str]:
    """Return the API's liveness status."""
    return {"status": "ok"}
