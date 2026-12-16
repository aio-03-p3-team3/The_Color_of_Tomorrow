"""Save a consistent game history and restore it into a new owned session."""

from datetime import UTC, date, datetime
from decimal import Decimal
from http import HTTPStatus
from uuid import UUID, uuid4, uuid5

from pydantic import BaseModel
from sqlalchemy import Connection, Numeric, Row, Table, Uuid, delete, insert, select, update
from sqlalchemy.engine import Engine

from app.agents.scene_state import GeneratedPosition
from app.history import HistoryWriter, ensure_history
from app.scenario_runtime import Cursor, Timeline
from app.schema import (
    character_memories,
    character_states,
    event_observers,
    game_events,
    game_sessions,
    save_snapshots,
    scene_runs,
)
from app.sessions import (
    SavedSession,
    insert_session,
    lock_session,
    session_error,
    session_request,
    session_view,
)
from app.story import SessionView

HISTORY_TABLES = (
    (scene_runs, ()),
    (game_events, ("scene_run_id", "decision_event_id", "reported_event_id")),
    (character_states, ("trigger_event_id",)),
    (event_observers, ("event_id", "character_state_id")),
    (character_memories, ("observer_id",)),
)


class SnapshotView(BaseModel):
    """The snapshot details a player can use to choose a save."""

    id: UUID
    session_id: UUID
    scenario_id: UUID
    source_revision: int
    saved_at: datetime
    game_date: date
    scene_name: str
    scene_title: str


def _history_payload(connection: Connection, session_id: UUID) -> dict[str, list[dict]]:
    history = {}
    for table, _ in HISTORY_TABLES:
        statement = select(table)
        if table is character_memories:
            statement = statement.join(event_observers).where(
                event_observers.c.session_id == session_id
            )
        else:
            statement = statement.where(table.c.session_id == session_id)
        if table is game_events:
            statement = statement.order_by(game_events.c.sequence)
        history[table.name] = [
            {
                key: str(value) if isinstance(value, (UUID, Decimal)) else value
                for key, value in row.items()
            }
            for row in connection.execute(statement).mappings()
        ]
    return history


def _restore_rows(
    table: Table, rows: list[dict], refs: tuple[str, ...], ids: dict[str, UUID], session_id: UUID
) -> list[dict]:
    copies = []
    for source in rows:
        row = {**source, "id": ids[source["id"]]}
        if table is game_events and row["type"] == "choice_analysis":
            row["payload"] = _rewrite_event_refs(row["payload"], ids)
        if "session_id" in row:
            row["session_id"] = session_id
        for ref in refs:
            if source[ref] is not None:
                row[ref] = ids[source[ref]]
        for column in table.columns:
            value = row[column.name]
            if isinstance(value, str) and isinstance(column.type, Uuid):
                row[column.name] = UUID(value)
            elif isinstance(value, str) and isinstance(column.type, Numeric):
                row[column.name] = Decimal(value)
        copies.append(row)
    return copies


snapshot_source = save_snapshots.join(
    game_sessions, save_snapshots.c.session_id == game_sessions.c.id
)


def _restore_generation(
    cursor: Cursor, session_id: UUID, ids: dict[str, UUID]
) -> GeneratedPosition | None:
    generated = cursor.generated
    if generated is None:
        return None
    thread_id = uuid5(session_id, f"{cursor.event_id}:{cursor.step_index}")
    mapping = {**ids, str(generated.progress.run_id): thread_id}
    for phase, block in (
        ("opening", generated.progress.opening),
        ("reaction", generated.progress.reaction),
    ):
        if block is not None:
            mapping[str(block.block_id)] = uuid5(thread_id, phase)
    data = generated.model_dump(mode="json")
    data["thread_id"] = str(thread_id)
    return GeneratedPosition.model_validate(_rewrite_event_refs(data, mapping))


def _rewrite_event_refs(value: object, ids: dict[str, UUID]) -> object:
    if isinstance(value, list):
        return [_rewrite_event_refs(item, ids) for item in value]
    if isinstance(value, dict):
        references = {"event_id", "trigger_event_id", "choice_event_id", "run_id", "block_id"}
        return {
            key: str(ids[item])
            if key in references and isinstance(item, str) and item in ids
            else _rewrite_event_refs(item, ids)
            for key, item in value.items()
        }
    return value


class SnapshotStore:
    """Access manual saves through the owner of the original session."""

    def __init__(self, engine: Engine) -> None:
        """Reuse the session service's configured database engine."""
        self.engine = engine

    def save(self, session_id: UUID, revision: int, owner: UUID) -> SnapshotView:
        """Capture the cursor and linked history in the same revision transaction."""
        with self.engine.begin() as connection:
            saved = lock_session(connection, session_id, owner, revision)
            if saved.scenario_id is None:
                raise session_error(
                    HTTPStatus.CONFLICT,
                    "SNAPSHOT_UNAVAILABLE",
                    "이 세션은 스냅샷을 지원하지 않습니다.",
                )
            timeline = Timeline.load(connection, saved.scenario_id)
            cursor = saved.state
            if cursor.current_event_id is None:
                cursor = ensure_history(cursor, timeline, HistoryWriter(connection, session_id))
                connection.execute(
                    update(game_sessions)
                    .where(game_sessions.c.id == session_id)
                    .values(state=cursor.model_dump(mode="json"))
                )
            scene = timeline.by_id[cursor.event_id]
            summary = SnapshotView(
                id=uuid4(),
                session_id=session_id,
                scenario_id=saved.scenario_id,
                source_revision=revision,
                saved_at=datetime.now(UTC),
                game_date=scene.date,
                scene_name=scene.name,
                scene_title=scene.content.title,
            )
            metadata = summary.model_dump(exclude={"game_date", "scene_name", "scene_title"})
            payload = {
                **summary.model_dump(
                    mode="json", include={"game_date", "scene_name", "scene_title"}
                ),
                "cursor": cursor.model_dump(mode="json", exclude={"restored_from_snapshot_id"}),
                "history": _history_payload(connection, session_id),
            }
            connection.execute(insert(save_snapshots).values(**metadata, payload=payload))
            return summary

    def list(self, owner: UUID) -> list[SnapshotView]:
        """List saved positions without returning private event and memory data."""
        summary = select(
            save_snapshots.c.id,
            save_snapshots.c.session_id,
            save_snapshots.c.scenario_id,
            save_snapshots.c.source_revision,
            save_snapshots.c.saved_at,
            save_snapshots.c.payload["game_date"].as_string().label("game_date"),
            save_snapshots.c.payload["scene_name"].as_string().label("scene_name"),
            save_snapshots.c.payload["scene_title"].as_string().label("scene_title"),
        )
        with self.engine.connect() as connection:
            rows = connection.execute(
                summary.select_from(snapshot_source)
                .where(game_sessions.c.account_id == owner)
                .order_by(save_snapshots.c.saved_at.desc(), save_snapshots.c.id)
            ).mappings()
            return [SnapshotView.model_validate(row) for row in rows]

    def delete(self, snapshot_id: UUID, owner: UUID) -> None:
        """Remove one of the account's saves; the played sessions themselves stay."""
        owned = (
            select(save_snapshots.c.id)
            .select_from(snapshot_source)
            .where(save_snapshots.c.id == snapshot_id, game_sessions.c.account_id == owner)
        )
        with self.engine.begin() as connection:
            removed = connection.execute(
                delete(save_snapshots).where(save_snapshots.c.id.in_(owned))
            ).rowcount
        if not removed:
            raise session_error(
                HTTPStatus.NOT_FOUND, "SNAPSHOT_NOT_FOUND", "스냅샷을 찾을 수 없습니다."
            )

    def restore(self, snapshot_id: UUID, request_id: UUID, owner: UUID) -> SessionView:
        """Copy a snapshot into a new session, rewriting all session-owned references."""
        with self.engine.connect() as connection:
            source = connection.execute(
                select(save_snapshots, game_sessions.c.player_name, game_sessions.c.given_names)
                .select_from(snapshot_source)
                .where(save_snapshots.c.id == snapshot_id, game_sessions.c.account_id == owner)
            ).one_or_none()
            if source is None:
                raise session_error(
                    HTTPStatus.NOT_FOUND, "SNAPSHOT_NOT_FOUND", "스냅샷을 찾을 수 없습니다."
                )
        return self._restore_owned(source, request_id, owner)

    def _restore_owned(self, source: Row, request_id: UUID, owner: UUID) -> SessionView:
        original = Cursor.model_validate(source.payload["cursor"])
        history = source.payload["history"]
        ids = {row["id"]: uuid4() for table, _ in HISTORY_TABLES for row in history[table.name]}
        session_id = uuid4()
        state = original.model_copy(
            update={
                "scene_run_id": ids[str(original.scene_run_id)] if original.scene_run_id else None,
                "current_event_id": ids[str(original.current_event_id)]
                if original.current_event_id
                else None,
                "restored_from_snapshot_id": source.id,
                "generated": _restore_generation(original, session_id, ids),
            }
        )
        saved = SavedSession(session_id, source.source_revision, source.scenario_id, state)
        with self.engine.begin() as connection:
            if not insert_session(connection, saved, request_id, owner):
                previous = SavedSession.from_row(session_request(connection, request_id, owner))
                if (
                    isinstance(previous.state, Cursor)
                    and previous.state.restored_from_snapshot_id == source.id
                ):
                    return session_view(connection, previous)
                raise session_error(
                    HTTPStatus.CONFLICT,
                    "REQUEST_ID_IN_USE",
                    "이미 다른 게임 요청에 사용한 ID입니다.",
                )
            for table, refs in HISTORY_TABLES:
                rows = _restore_rows(table, history[table.name], refs, ids, saved.id)
                if rows:
                    connection.execute(insert(table), rows)
            # Keep the alias the player chose in the prologue.
            # Keep the alias and the names the player gave things.
            kept = {
                column: value
                for column in ("player_name", "given_names")
                if (value := getattr(source, column, None)) is not None
            }
            if kept:
                connection.execute(
                    update(game_sessions).where(game_sessions.c.id == saved.id).values(**kept)
                )
            return session_view(connection, saved)
