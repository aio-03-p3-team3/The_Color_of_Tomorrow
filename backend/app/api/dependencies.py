"""Dependencies shared by the account and game routes."""

from typing import Annotated

from fastapi import Depends, Request

from app.api.errors import ApiError, Error
from app.sessions import SessionStore


def get_store(request: Request) -> SessionStore:
    """Return the database service started by the application lifespan."""
    store = getattr(request.app.state, "session_store", None)
    if store is None:
        raise ApiError(Error.SERVICE_UNAVAILABLE)
    return store


Store = Annotated[SessionStore, Depends(get_store)]
