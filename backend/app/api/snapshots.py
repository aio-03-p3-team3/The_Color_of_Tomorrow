"""Manual save and restore endpoints for the authenticated account."""

from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.api.auth import AccountOwner
from app.api.dependencies import Store
from app.api.errors import Error, error_responses
from app.snapshots import SnapshotStore, SnapshotView
from app.story import SessionView

router = APIRouter(
    prefix="/api/game",
    tags=["스냅샷"],
    responses=error_responses(
        Error.AUTH_REQUIRED,
        Error.INVALID_TOKEN,
        Error.TOKEN_EXPIRED,
        Error.AUTH_NOT_CONFIGURED,
        Error.ACCOUNT_REQUIRED,
    ),
)


class SaveSnapshot(BaseModel):
    """The revision shown when the player requests a manual save."""

    model_config = ConfigDict(extra="forbid")
    revision: Annotated[int, Field(ge=0, strict=True)]


class RestoreSnapshot(BaseModel):
    """A stable request key for retries that create a restored session."""

    model_config = ConfigDict(extra="forbid")
    client_request_id: UUID


@router.post("/sessions/{session_id}/snapshots", status_code=HTTPStatus.CREATED)
def save_snapshot(
    session_id: UUID, command: SaveSnapshot, owner: AccountOwner, store: Store
) -> SnapshotView:
    """Save the session's committed position and private history."""
    return SnapshotStore(store.engine).save(session_id, command.revision, owner)


@router.get("/snapshots")
def list_snapshots(owner: AccountOwner, store: Store) -> list[SnapshotView]:
    """List snapshot metadata for the current account."""
    return SnapshotStore(store.engine).list(owner)


@router.post("/snapshots/{snapshot_id}/restore", status_code=HTTPStatus.CREATED)
def restore_snapshot(
    snapshot_id: UUID, command: RestoreSnapshot, owner: AccountOwner, store: Store
) -> SessionView:
    """Resume a snapshot in a fresh session belonging to the current account."""
    return SnapshotStore(store.engine).restore(snapshot_id, command.client_request_id, owner)


@router.delete("/snapshots/{snapshot_id}", status_code=HTTPStatus.NO_CONTENT)
def delete_snapshot(snapshot_id: UUID, owner: AccountOwner, store: Store) -> None:
    """Delete one of the current account's saves."""
    SnapshotStore(store.engine).delete(snapshot_id, owner)
