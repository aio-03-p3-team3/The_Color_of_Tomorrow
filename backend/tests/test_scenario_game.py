"""Regression checks for publishing and playing the fixed scenario."""

# ruff: noqa: S101

import asyncio
import os
from http import HTTPStatus
from pathlib import Path
from secrets import token_urlsafe
from uuid import UUID, uuid4

import pytest
from httpx2 import ASGITransport, AsyncClient, Response
from pydantic import SecretStr
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.affection import (
    COUPLE_THRESHOLD,
    MAJOR_CHANGE,
    MAX_AFFECTION,
    MIN_AFFECTION,
    STANDARD_CHANGE,
    STARTING_AFFECTION,
    apply_affection,
    qualifies_for_couple,
)
from app.interlude import interlude_lines
from app.main import app
from app.scenario_content import (
    ChoiceRequest,
    Dialogue,
    EndingStep,
    GenerateDialogue,
    Narration,
)
from app.scenario_runtime import Cursor, ScenarioEvent, Timeline, scene_thread
from app.scenarios import (
    InvalidScenarioError,
    prologue_v1,
    prologue_v10,
    prologue_v12,
    prologue_v13,
    prologue_v14,
    prologue_v15,
    prologue_v16,
    prologue_v17,
    prologue_v18,
    register_and_publish,
    validate_draft,
)
from app.schema import (
    character_memories,
    character_states,
    event_observers,
    game_events,
    game_sessions,
    save_snapshots,
    scenario_metadata,
    scene_runs,
)
from app.settings import Settings
from tests.test_api_contract import account_headers

pytestmark = pytest.mark.anyio
SETTING_SCALE = (-2, 10, 8)
ROOT = "/api/game/sessions"
MAX_STEPS = 160


@pytest.fixture(params=["sqlite", "postgresql"])
def settings(tmp_path: Path, request: pytest.FixtureRequest) -> Settings:
    """Run this suite on SQLite and an optional migrated PostgreSQL 17 database."""
    if request.param == "postgresql":
        dsn = os.getenv("TEST_DATABASE_URL")
        if dsn is None:
            pytest.skip("Set TEST_DATABASE_URL to the disposable PostgreSQL test database")
    else:
        dsn = f"sqlite:///{tmp_path / 'game.db'}"
    return Settings(
        database_url=SecretStr(dsn),
        jwt_secret_key=SecretStr(token_urlsafe(32)),
    )


FIXED_STORY_VERSION = 3


def fixed_story_id() -> UUID:
    """Pick the last published version whose scenes are all authored."""
    with app.state.session_store.engine.connect() as connection:
        return connection.execute(
            select(scenario_metadata.c.id).where(
                scenario_metadata.c.name == "winter_confession",
                scenario_metadata.c.version == FIXED_STORY_VERSION,
            )
        ).scalar_one()


async def start_game(
    client: AsyncClient, headers: dict[str, str], *, scenario_id: UUID | None = None
) -> Response:
    """Start a published game, by default the authored story without Director scenes."""
    payload = {"client_request_id": str(uuid4())}
    payload["scenario_id"] = str(scenario_id or fixed_story_id())
    created = await client.post(ROOT, json=payload, headers=headers)
    assert created.status_code == HTTPStatus.CREATED, created.text
    UUID(created.json()["scenario_id"])
    return created


async def play_to_stop(
    client: AsyncClient, headers: dict[str, str], response: Response
) -> tuple[Response, set[str]]:
    """Advance until the next decision or ending and collect traversed scenes."""
    scene_names = set()
    for _ in range(MAX_STEPS):
        view = response.json()
        scene_names.add(view["scene"]["id"])
        if view["status"] != "reading":
            return response, scene_names
        response = await client.post(
            f"{ROOT}/{view['id']}/advance", json={"revision": view["revision"]}, headers=headers
        )
        assert response.status_code == HTTPStatus.OK, response.text
    pytest.fail("Story did not reach the next choice or ending")


async def choose(client: AsyncClient, headers: dict[str, str], at: Response, name: str) -> Response:
    """Apply a choice using the revision at which it was presented."""
    saved = at.json()
    return await client.post(
        f"{ROOT}/{saved['id']}/choices",
        json={"revision": saved["revision"], "choice_id": name},
        headers=headers,
    )


@pytest.mark.parametrize("letter", ["a", "b", "c"])
async def test_prologue_fixed_branches(client: AsyncClient, letter: str) -> None:
    """Play only the selected reaction and date, then the common Christmas scene."""
    headers = await account_headers(client, f"{uuid4().hex}@example.com")
    start = await start_game(client, headers)
    assert start.json()["scene"]["id"] == "palace_briefing"
    assert start.json()["scene"]["lines"][0]["text"].startswith("12월 1일 07:10")
    invitation, scenes = await play_to_stop(client, headers, start)
    assert scenes == {
        "palace_briefing",
        "classroom_first_signup",
        "cafe_opening",
        "cafe_invitation",
    }
    assert invitation.json()["status"] == "awaiting_choice"

    before = invitation.json()
    blocked = await client.post(
        f"{ROOT}/{before['id']}/advance", headers=headers, json={"revision": before["revision"]}
    )
    assert blocked.status_code == HTTPStatus.CONFLICT
    choice = f"invite_heroine_{letter}"
    confirmed = await choose(client, headers, invitation, choice)
    assert confirmed.status_code == HTTPStatus.OK, confirmed.text
    stale = await choose(client, headers, invitation, choice)
    assert stale.status_code == HTTPStatus.CONFLICT
    assert stale.json()["detail"]["code"] == "STALE_REVISION"

    confession, scenes = await play_to_stop(client, headers, confirmed)
    assert scenes == {f"cafe_reaction_{letter}", f"date_{letter}", "christmas_confession"}
    assert confession.json()["scene"]["date"] == "12-25"
    final = await choose(client, headers, confession, f"confess_heroine_{letter}")
    assert final.status_code == HTTPStatus.OK, final.text
    # One invitation and one kept promise stay below the couple threshold.
    assert final.json()["ending"] == {"outcome": "rejected", "target_id": f"heroine_{letter}"}


def _affection_for(session_id: UUID) -> dict[str, float]:
    with app.state.session_store.engine.connect() as connection:
        scores = connection.execute(
            select(character_states.c.name, character_states.c.hidden_affection).where(
                character_states.c.session_id == session_id
            )
        )
        return {row.name: float(row.hidden_affection or 0) for row in scores}


@pytest.mark.parametrize(
    ("score", "outcome"), [(COUPLE_THRESHOLD - 1, "rejected"), (COUPLE_THRESHOLD, "couple")]
)
async def test_christmas_confession_reads_the_selected_characters_committed_score(
    client: AsyncClient, score: int, outcome: str
) -> None:
    """Use an inclusive threshold and leave points untouched by the final confession."""
    headers = await account_headers(client, f"{uuid4().hex}@example.com")
    started = await start_game(client, headers)
    session_id = UUID(started.json()["id"])
    invitation, _ = await play_to_stop(client, headers, started)
    accepted = await choose(client, headers, invitation, "invite_heroine_b")
    assert _affection_for(session_id) == {
        "heroine_a": 0,
        "heroine_b": STANDARD_CHANGE,
        "heroine_c": 0,
        "minjae": 0,
    }
    confession, _ = await play_to_stop(client, headers, accepted)
    assert _affection_for(session_id)["heroine_b"] == STANDARD_CHANGE + MAJOR_CHANGE
    with app.state.session_store.engine.begin() as connection:
        connection.execute(
            update(character_states)
            .where(
                character_states.c.session_id == session_id, character_states.c.name == "heroine_b"
            )
            .values(hidden_affection=score)
        )
    final = await choose(client, headers, confession, "confess_heroine_b")
    assert final.json()["ending"] == {"outcome": outcome, "target_id": "heroine_b"}
    assert _affection_for(session_id)["heroine_b"] == score
    resumed = await client.get(f"{ROOT}/{session_id}", headers=headers)
    assert resumed.json() == final.json()


async def test_pinned_prologue_v1_retains_its_authored_ending(client: AsyncClient) -> None:
    """Continue a version-one game using its route outcome without backfilling points."""
    with app.state.session_store.engine.connect() as connection:
        original = connection.execute(
            select(scenario_metadata.c.id).where(
                scenario_metadata.c.name == "winter_confession", scenario_metadata.c.version == 1
            )
        ).scalar_one()
    headers = await account_headers(client, f"{uuid4().hex}@example.com")
    started = await start_game(client, headers, scenario_id=original)
    invitation, _ = await play_to_stop(client, headers, started)
    accepted = await choose(client, headers, invitation, "invite_heroine_a")
    confession, _ = await play_to_stop(client, headers, accepted)
    assert set(_affection_for(UUID(started.json()["id"])).values()) == {0}
    final = await choose(client, headers, confession, "confess_heroine_a")
    assert final.json()["ending"] == {"outcome": "couple", "target_id": "heroine_a"}


@pytest.mark.parametrize("field", ["asset", "required", "jump"])
def test_publication_validates_version_references(field: str) -> None:
    """Reject content whose media, choice prerequisite or destination is missing."""
    draft = prologue_v1()
    opening, invitation, reaction, *_ = draft.events
    match field:
        case "asset":
            opening.content.background_id = "missing_background"
        case "required":
            assert reaction.required is not None
            reaction.required.choice_name = "missing_choice"
        case "jump":
            opening.content.jump_to = "missing_scene"
    assert invitation.name == "cafe_invitation"
    with pytest.raises(InvalidScenarioError):
        validate_draft(draft)


def _memory_rows(session_id: UUID) -> dict[str, tuple]:
    with app.state.session_store.engine.connect() as connection:
        rows = connection.execute(
            select(
                character_states.c.name,
                event_observers.c.observation_type,
                event_observers.c.event_id,
                character_memories.c.known_fact,
                character_memories.c.interpretation,
                game_events.c.reported_event_id,
                character_states.c.hidden_affection,
            )
            .select_from(
                character_memories.join(event_observers)
                .join(
                    character_states, event_observers.c.character_state_id == character_states.c.id
                )
                .join(game_events, event_observers.c.event_id == game_events.c.id)
            )
            .where(event_observers.c.session_id == session_id)
            .order_by(game_events.c.sequence.desc())
        ).all()
        return {row.name: row for row in rows}


async def test_private_memory_and_concurrent_retry(client: AsyncClient) -> None:
    """Record the promise once for A and B and give C a later source event."""
    headers = await account_headers(client, f"{uuid4().hex}@example.com")
    started = await start_game(client, headers)
    session_id = UUID(started.json()["id"])
    invitation, _ = await play_to_stop(client, headers, started)
    left, right = await asyncio.gather(
        choose(client, headers, invitation, "invite_heroine_a"),
        choose(client, headers, invitation, "invite_heroine_a"),
    )
    assert {left.status_code, right.status_code} == {HTTPStatus.OK, HTTPStatus.CONFLICT}
    next_step = left if left.status_code == HTTPStatus.OK else right
    for _ in range(MAX_STEPS):
        view = next_step.json()
        if view["scene"]["id"] == "date_a":
            break
        next_step = await client.post(
            f"{ROOT}/{session_id}/advance", headers=headers, json={"revision": view["revision"]}
        )
        assert next_step.status_code == HTTPStatus.OK, next_step.text
    assert next_step.json()["scene"]["id"] == "date_a"
    before = _memory_rows(session_id)
    assert set(before) == {"heroine_a", "heroine_b"}
    a, b = before["heroine_a"], before["heroine_b"]
    assert a.event_id == b.event_id
    assert a.known_fact == b.known_fact
    assert a.interpretation != b.interpretation
    assert (a.observation_type, b.observation_type) == ("experienced", "witnessed")
    assert a.hidden_affection == STANDARD_CHANGE

    await play_to_stop(client, headers, next_step)
    after = _memory_rows(session_id)
    assert set(after) == {"heroine_a", "heroine_b", "heroine_c"}
    c = after["heroine_c"]
    assert c.observation_type == "told"
    assert c.event_id != a.event_id
    assert c.reported_event_id == a.event_id
    assert c.known_fact != a.known_fact
    engine = app.state.session_store.engine
    with engine.connect() as connection:
        confirmed = (
            connection.execute(
                select(game_events.c.id).where(
                    game_events.c.session_id == session_id, game_events.c.type == "choice_confirmed"
                )
            )
            .scalars()
            .all()
        )
        a_state = connection.execute(
            select(character_states).where(
                character_states.c.session_id == session_id, character_states.c.name == "heroine_a"
            )
        ).one()
    assert len(confirmed) == 1
    assert a_state.trigger_event_id == a.event_id
    assert (a_state.emotion_kind, a_state.emotion_intensity) == ("joy", 1)


async def test_history_rejects_cross_session_references(client: AsyncClient) -> None:
    """Reject an event referencing a scene run owned by another session."""
    headers = await account_headers(client, f"{uuid4().hex}@example.com")
    first = UUID((await start_game(client, headers)).json()["id"])
    second = UUID((await start_game(client, headers)).json()["id"])
    engine = app.state.session_store.engine
    with engine.connect() as connection:
        foreign_run = connection.execute(
            select(scene_runs.c.id).where(scene_runs.c.session_id == second)
        ).scalar_one()
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            update(game_events)
            .where(game_events.c.session_id == first)
            .values(scene_run_id=foreign_run)
        )


async def _save_snapshot(client: AsyncClient, headers: dict[str, str], response: Response) -> dict:
    state = response.json()
    saved = await client.post(
        f"{ROOT}/{state['id']}/snapshots", headers=headers, json={"revision": state["revision"]}
    )
    assert saved.status_code == HTTPStatus.CREATED, saved.text
    return saved.json()


def _assert_restored_history(snapshot_id: UUID, restored_id: UUID) -> None:
    with app.state.session_store.engine.connect() as connection:
        source = connection.execute(
            select(save_snapshots.c.payload).where(save_snapshots.c.id == snapshot_id)
        ).scalar_one()
        restored_cursor = connection.execute(
            select(game_sessions.c.state).where(game_sessions.c.id == restored_id)
        ).scalar_one()
        new_log = connection.execute(
            select(game_events).where(game_events.c.session_id == restored_id)
        ).all()
        new_scene_runs = connection.execute(
            select(scene_runs).where(scene_runs.c.session_id == restored_id)
        ).all()
    old_log = {row["id"]: row for row in source["history"]["game_events"]}
    old_scenes = {row["id"]: row for row in source["history"]["scene_runs"]}
    new_by_id = {row.id: row for row in new_log}
    new_by_sequence = {row.sequence: row for row in new_log}
    assert len(old_log) == len(new_log)
    assert set(old_log).isdisjoint(str(row.id) for row in new_log)
    assert set(old_scenes).isdisjoint(str(row.id) for row in new_scene_runs)
    assert {row["scenario_event_id"] for row in old_scenes.values()} == {
        str(row.scenario_event_id) for row in new_scene_runs
    }
    for row in old_log.values():
        clone = new_by_sequence[row["sequence"]]
        assert clone.payload == row["payload"]
        for reference in ("decision_event_id", "reported_event_id"):
            target = row[reference]
            clone_target = getattr(clone, reference)
            if target is not None:
                assert new_by_id[clone_target].sequence == old_log[target]["sequence"]
            else:
                assert clone_target is None
    assert restored_cursor["current_event_id"] == str(
        new_by_sequence[old_log[source["cursor"]["current_event_id"]]["sequence"]].id
    )
    assert restored_cursor["scene_run_id"] == str(
        new_by_id[UUID(restored_cursor["current_event_id"])].scene_run_id
    )


async def test_snapshot_end_to_end(client: AsyncClient) -> None:  # noqa: PLR0915
    """Resume a choice, restore the saved graph, and finish under the original version."""
    headers = await account_headers(client, f"{uuid4().hex}@example.com")
    stranger = await account_headers(client, f"{uuid4().hex}@example.com")
    first = await start_game(client, headers)
    invitation, _ = await play_to_stop(client, headers, first)
    pending = invitation.json()
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as restarted:
        resumed = await restarted.get(f"{ROOT}/latest", headers=headers)
    assert resumed.status_code == HTTPStatus.OK, resumed.text
    assert resumed.json() == pending

    at_invitation = await _save_snapshot(client, headers, invitation)
    assert at_invitation["game_date"] == "2026-12-10"
    assert at_invitation["scene_name"] == "cafe_invitation"
    choice_restore = await client.post(
        f"/api/game/snapshots/{at_invitation['id']}/restore",
        headers=headers,
        json={"client_request_id": str(uuid4())},
    )
    assert choice_restore.status_code == HTTPStatus.CREATED, choice_restore.text
    assert choice_restore.json()["status"] == "awaiting_choice"
    assert choice_restore.json()["scene"] == pending["scene"]
    assert choice_restore.json()["id"] != pending["id"]
    chosen = await choose(client, headers, choice_restore, "invite_heroine_a")
    assert chosen.status_code == HTTPStatus.OK, chosen.text
    confession, _ = await play_to_stop(client, headers, chosen)
    at_confession = await _save_snapshot(client, headers, confession)
    assert at_confession["game_date"] == "2026-12-25"

    listing = await client.get("/api/game/snapshots", headers=headers)
    assert listing.json() == [at_confession, at_invitation]
    assert (await client.get("/api/game/snapshots", headers=stranger)).json() == []
    assert (
        await client.post(
            f"{ROOT}/{at_confession['session_id']}/snapshots",
            headers=stranger,
            json={"revision": at_confession["source_revision"]},
        )
    ).status_code == HTTPStatus.NOT_FOUND

    path = f"/api/game/snapshots/{at_confession['id']}/restore"
    request = {"client_request_id": str(uuid4())}
    assert (
        await client.post(path, headers=stranger, json=request)
    ).status_code == HTTPStatus.NOT_FOUND

    draft = prologue_v1()
    draft.name = f"copy_{uuid4().hex}"
    draft.version += 1
    with app.state.session_store.engine.begin() as connection:
        newer_id = register_and_publish(connection, draft)
    other_scenario = await client.post(
        ROOT,
        headers=headers,
        json={"client_request_id": str(uuid4()), "scenario_id": str(newer_id)},
    )
    assert other_scenario.status_code == HTTPStatus.CREATED, other_scenario.text
    assert other_scenario.json()["scenario_id"] == str(newer_id)

    source_ending = await choose(client, headers, confession, "no_confession")
    assert source_ending.json()["ending"]["outcome"] == "single"
    latest = await client.get(f"{ROOT}/latest", headers=headers)
    assert latest.json() == source_ending.json()
    restored = await client.post(path, headers=headers, json=request)
    assert restored.status_code == HTTPStatus.CREATED, restored.text
    state = restored.json()
    assert state["id"] != at_confession["session_id"]
    assert state["scenario_id"] == at_confession["scenario_id"] != str(newer_id)
    assert state["scene"] == confession.json()["scene"]
    assert state["revision"] == at_confession["source_revision"]
    assert (await client.post(path, headers=headers, json=request)).json() == state

    restored_id = UUID(state["id"])
    _assert_restored_history(UUID(at_confession["id"]), restored_id)
    memories = _memory_rows(restored_id)
    assert set(memories) == {"heroine_a", "heroine_b", "heroine_c"}
    assert memories["heroine_c"].reported_event_id == memories["heroine_a"].event_id
    assert (
        memories["heroine_a"].event_id
        != _memory_rows(UUID(at_confession["session_id"]))["heroine_a"].event_id
    )

    ending = await choose(client, headers, restored, "confess_heroine_a")
    assert ending.status_code == HTTPStatus.OK, ending.text
    assert ending.json()["ending"] == {"outcome": "rejected", "target_id": "heroine_a"}
    assert _memory_rows(restored_id) == memories


async def test_resume_dialogue_after_a_choice(client: AsyncClient) -> None:
    """Keep the next line in the same scene before executing a selected jump."""
    draft = prologue_v1()
    draft.name = f"dialogue_{uuid4().hex}"
    after_choice = Narration(type="narration", text="황태자는 대답을 기다렸다.")
    draft.events[1].content.steps.append(after_choice)
    with app.state.session_store.engine.begin() as connection:
        scenario = register_and_publish(connection, draft)
    headers = await account_headers(client, f"{uuid4().hex}@example.com")
    start = await client.post(
        ROOT,
        json={"client_request_id": str(uuid4()), "scenario_id": str(scenario)},
        headers=headers,
    )
    assert start.status_code == HTTPStatus.CREATED, start.text
    pending, _ = await play_to_stop(client, headers, start)
    chosen = await choose(client, headers, pending, "invite_heroine_b")
    assert chosen.status_code == HTTPStatus.OK, chosen.text
    scene = chosen.json()["scene"]
    assert scene["id"] == "cafe_invitation"
    assert scene["lines"][0]["text"] == after_choice.text
    snapshot = await _save_snapshot(client, headers, chosen)
    restored = await client.post(
        f"/api/game/snapshots/{snapshot['id']}/restore",
        json={"client_request_id": str(uuid4())},
        headers=headers,
    )
    assert restored.status_code == HTTPStatus.CREATED, restored.text
    assert restored.json()["scene"] == scene
    _, scenes = await play_to_stop(client, headers, restored)
    assert scenes == {"cafe_invitation", "cafe_reaction_b", "date_b", "christmas_confession"}


def test_affection_scale_is_clamped_between_minus_two_and_ten() -> None:
    """Start at 0, stop at the bounds, and require 8 or more for a couple."""
    assert STARTING_AFFECTION == 0
    assert apply_affection(MAX_AFFECTION - 1, MAJOR_CHANGE) == MAX_AFFECTION
    assert apply_affection(MIN_AFFECTION + 1, -MAJOR_CHANGE) == MIN_AFFECTION
    assert not qualifies_for_couple(COUPLE_THRESHOLD - 1)
    assert qualifies_for_couple(COUPLE_THRESHOLD)
    assert (MIN_AFFECTION, MAX_AFFECTION, COUPLE_THRESHOLD) == SETTING_SCALE


async def test_default_story_lets_the_director_write_first_meetings(client: AsyncClient) -> None:
    """Hand the 12/2 and 12/3 first meetings to the Director, next scene first."""
    draft = prologue_v10()
    options = [
        option
        for event in draft.events
        for step in event.content.steps
        if isinstance(step, GenerateDialogue) and step.decision is not None
        for option in step.decision.choices
    ]
    assert options
    assert all(option.line for option in options)
    assert not any(
        "경호원" in event.model_dump_json()
        for event in draft.events
        if event.game_date.day <= 3  # noqa: PLR2004
    )
    validate_draft(draft)
    assert [event.name for event in draft.events][:5] == [
        "palace_briefing",
        "classroom_first_signup",
        "track_first_meeting",
        "study_first_lesson",
        "hanjari_pitch",
    ]
    meetings = {
        event.name: (str(event.game_date), event.content.character_ids)
        for event in draft.events
        if event.content.mode == "generated" and event.game_date.day <= 3  # noqa: PLR2004
    }
    assert meetings == {
        "track_first_meeting": ("2026-12-02", ["player", "heroine_c"]),
        "study_first_lesson": ("2026-12-03", ["player", "heroine_b"]),
    }
    headers = await account_headers(client, f"{uuid4().hex}@example.com")
    created = await client.post(ROOT, json={"client_request_id": str(uuid4())}, headers=headers)
    assert created.status_code == HTTPStatus.CREATED, created.text
    view = created.json()
    assert view["scene"]["cast"] == ["minjae"]
    for _ in range(MAX_STEPS):
        (line,) = view["scene"]["lines"]
        if line["input"] == "name":
            break
        moved = await client.post(
            f"{ROOT}/{view['id']}/advance", json={"revision": view["revision"]}, headers=headers
        )
        view = moved.json()
    assert line["text"].startswith("이름을 입력하세요")
    with app.state.session_store.engine.connect() as connection:
        timeline = Timeline.load(connection, UUID(view["scenario_id"]))
        cursor = Cursor.model_validate(
            connection.execute(
                select(game_sessions.c.state).where(game_sessions.c.id == UUID(view["id"]))
            ).scalar_one()
        )
    rounds = []
    upcoming = timeline.next_marker(cursor)
    while upcoming is not None and timeline.by_id[upcoming.event_id].date.day <= 3:  # noqa: PLR2004
        marker = timeline.marker(upcoming)
        rounds.append((timeline.by_id[upcoming.event_id].name, marker.player_input))
        upcoming = timeline.next_marker(upcoming)
    # Each meeting loops twice: progression beats, then a player turn.
    assert rounds == [
        ("track_first_meeting", "choice"),
        ("track_first_meeting", "director"),
        ("study_first_lesson", "choice"),
        ("study_first_lesson", "chat"),
    ]


def _route(picks: dict[str, str]) -> list[str]:
    """Walk the published December skeleton the way the runtime picks the next scene."""
    draft = prologue_v10()
    events = sorted(draft.events, key=lambda event: event.slot)
    decisions: dict[str, list[str]] = {}
    walked = []
    for event in events:
        if event.required is not None and not event.required.matches(decisions):
            continue
        walked.append(event.name)
        for step in event.content.steps:
            decision = step.decision if isinstance(step, GenerateDialogue) else step
            if isinstance(decision, ChoiceRequest) and decision.name in picks:
                decisions.setdefault(event.name, []).append(picks[decision.name])
        if isinstance(event.content.steps[-1], EndingStep):
            break
    return walked


@pytest.mark.parametrize("letter", ["a", "b", "c"])
def test_december_skeleton_follows_one_route_to_its_ending(letter: str) -> None:
    """Free evenings branch, the blank card locks one route, and 12/25 picks one of 7 endings."""
    picks = {
        "free_time_05_pick": f"free_time_05_{letter}",
        "free_time_09_pick": "free_time_09_a",
        "free_time_12_pick": "free_time_12_c",
        "blank_card_pick": f"card_{letter}",
        f"repair_{letter}": "repair_record",
        f"confession_{letter}": "ask_out",
    }
    walked = _route(picks)
    assert walked[4:6] == ["hanjari_pitch", "free_time_05"]
    assert f"free05_{letter}" in walked
    assert {"free09_a", "free12_c", "demo_failure", "rehearsal_notice"} <= set(walked)
    route = [name for name in walked if name.endswith(f"_{letter}")]
    assert route[-8:] == [
        f"{scene}_{letter}"
        for scene in (
            "date",
            "news",
            "action",
            "reconnect",
            "reveal",
            "repair",
            "christmas",
            "confession",
        )
    ] or route[-9:-1] == [
        f"{scene}_{letter}"
        for scene in (
            "date",
            "news",
            "action",
            "reconnect",
            "reveal",
            "repair",
            "christmas",
            "confession",
        )
    ]
    assert walked[-1] == f"ending_couple_{letter}"
    others = {"a", "b", "c"} - {letter}
    assert not any(name.startswith(("date_", "reveal_")) and name[-1] in others for name in walked)
    assert _route({**picks, f"repair_{letter}": "postpone"})[-1] == f"ending_open_{letter}"
    assert _route({**picks, f"confession_{letter}": "stay"})[-1] == f"ending_colleague_{letter}"


async def test_delete_snapshot_only_for_its_owner(client: AsyncClient) -> None:
    """Delete a save from the list; another account cannot, and the session stays playable."""
    headers = await account_headers(client, f"{uuid4().hex}@example.com")
    stranger = await account_headers(client, f"{uuid4().hex}@example.com")
    first = await start_game(client, headers)
    stop, _ = await play_to_stop(client, headers, first)
    saved = await _save_snapshot(client, headers, stop)
    path = f"/api/game/snapshots/{saved['id']}"
    assert (await client.delete(path, headers=stranger)).status_code == HTTPStatus.NOT_FOUND
    assert (await client.delete(path, headers=headers)).status_code == HTTPStatus.NO_CONTENT
    assert (await client.get("/api/game/snapshots", headers=headers)).json() == []
    assert (await client.delete(path, headers=headers)).status_code == HTTPStatus.NOT_FOUND
    resumed = await client.get(f"{ROOT}/latest", headers=headers)
    assert resumed.status_code == HTTPStatus.OK, resumed.text


def test_story_reads_clearly_for_a_first_time_player() -> None:
    """12/1 says who 율 is, narration is third person, and every generated scene closes."""
    draft = prologue_v12()
    validate_draft(draft)
    events = {event.name: event for event in draft.events}
    briefing = [getattr(step, "text", "") for step in events["palace_briefing"].content.steps]
    assert any(
        "황태자" in text
        for text in briefing[
            : briefing.index(
                next(text for text in briefing if text.startswith("이름을 입력하세요"))
            )
        ]
    )
    for event in draft.events:
        for step in event.content.steps:
            if isinstance(step, Narration):
                assert "내가" not in step.text, event.name
        # 12/25 goes straight on to the confession choice.
        if event.content.mode == "generated" and not event.name.startswith("christmas_"):
            assert isinstance(event.content.steps[-1], Narration), event.name
    free = [step.text for step in events["free05_a"].content.steps if isinstance(step, Narration)]
    assert "율은 오늘 저녁을 서윤과 보내기로 했다." in free
    assert "존댓말" in draft.model_dump_json()


def test_the_neighbourhood_is_sindaebang() -> None:
    """The story takes place in 신대방동; the old name 온유 is gone."""
    text = prologue_v13().model_dump_json()
    assert "온유" not in text
    assert "신대방동" in text


def test_narration_reads_well_under_the_alias() -> None:
    """Former first-person lines avoid the name, and evening closings fit any outcome."""
    text = prologue_v14().model_dump_json()
    assert "율이 셋" not in text
    assert "율의 옆자리" not in text
    assert "거리가 조금 가까워졌다" not in text
    assert "서윤과 보낸 저녁이 그렇게 지나갔다." in text


def test_secretary_changes_pose_only_at_chosen_lines() -> None:
    """진영 reports, and switches to working only where the scenario says so."""
    events = {event.name: event for event in prologue_v15().events}
    poses = [
        (index, step.expression)
        for index, step in enumerate(events["palace_briefing"].content.steps)
        if isinstance(step, Dialogue) and step.expression is not None
    ]
    assert poses == [(1, "reporting"), (12, "working")]


def test_double_sign_up_is_explained() -> None:
    """The 402호 scene shows the button press and why the alias is listed twice."""
    text = prologue_v16().model_dump_json()
    assert "셋이다" not in text
    assert "세 사람이 되었다" not in text
    assert "버튼을 한 번 더 눌렀다" in text
    assert "첫 신청은 이미 처리되어 있었다" in text


def test_days_are_bridged_with_summaries_teasers_and_messages() -> None:
    """Skipped days get a summary, days end with what comes next, long gaps get a message."""
    events = {event.name: event for event in prologue_v17().events}

    def texts(name: str) -> list[str]:
        return [step.text for step in events[name].content.steps if hasattr(step, "text")]

    assert texts("free_time_09")[0].startswith("일요일부터 화요일까지")
    assert texts("rehearsal_notice")[0].startswith("일요일은 궁에서")
    assert texts("hanjari_pitch")[-1].startswith("내일은 토요일이다.")
    steps = events["free05_c"].content.steps
    assert isinstance(steps[-2], Dialogue)
    assert steps[-2].speaker_id == "heroine_c"
    assert texts("free05_c")[-3:] == [
        "그날 밤, 휴대폰에 달리의 메시지가 왔다.",
        "다음 주에도 트랙 나와! 이번엔 안 봐준다.",
        "다음 빈 저녁은 수요일이다.",
    ]
    assert texts("card_b")[-1] == "도희와의 첫 약속은 내일이다."


def test_quiet_misses_cost_one_point_and_the_typo_is_fixed() -> None:
    """Plausible but wrong authored answers lower that heroine's affection by one."""
    scores = {
        (event.name, option.name): option.affection_delta
        for event in prologue_v18().events
        for step in event.content.steps
        if isinstance(step, GenerateDialogue) and step.decision is not None
        for option in step.decision.choices
    }
    assert scores["track_first_meeting", "keep_cool"] == {"heroine_c": -1}
    assert scores["date_a", "joke_bread"] == {"heroine_a": -1}
    assert scores["reconnect_b", "wait"] == {"heroine_b": -1}
    assert scores["repair_c", "postpone"] == {"heroine_c": -1}
    assert scores["date_a", "honest_note"] == {"heroine_a": 1}
    assert scores["track_first_meeting", "ask_tip"] is None
    assert "서윤가" not in prologue_v18().model_dump_json()


def _story_timeline() -> Timeline:
    events = sorted(prologue_v18().events, key=lambda event: event.slot)
    return Timeline(
        tuple(
            ScenarioEvent(uuid4(), event.name, event.game_date, event.required, event.content)
            for event in events
        )
    )


def _at_scene(timeline: Timeline, name: str, decisions: dict[str, list[str]]) -> Cursor:
    event = timeline.by_name[name]
    index = next(
        index
        for index, step in enumerate(event.content.steps)
        if isinstance(step, GenerateDialogue)
    )
    return Cursor(event_id=event.id, step_index=index, decisions=decisions)


def test_after_an_ai_failure_the_story_resumes_the_next_day() -> None:
    """The interlude skips the rest of the day: the next day's first scene comes next."""
    timeline = _story_timeline()
    cursor = _at_scene(timeline, "track_first_meeting", {})
    event_id, step, next_day = timeline.recovery_target(cursor)
    assert (timeline.by_id[event_id].name, step, next_day) == ("study_first_lesson", 0, True)
    lines = interlude_lines(timeline.by_id[cursor.event_id], next_day=next_day)
    assert lines[2].startswith("율은 달리에게 집에 급한 일이 생겼다고")
    assert lines[-1] == "그날 남은 일정은 궁에서 보냈다."


def test_a_choice_the_ending_needs_is_not_skipped_after_an_ai_failure() -> None:
    """The 12/24 choice decides the ending: the same scene is written again that day."""
    timeline = _story_timeline()
    cursor = _at_scene(timeline, "repair_a", {"blank_card": ["card_a"]})
    event_id, step, next_day = timeline.recovery_target(cursor)
    assert (event_id, step, next_day) == (cursor.event_id, cursor.step_index, False)
    resumed = timeline.enter(cursor, event_id, step).cursor
    session = uuid4()
    assert scene_thread(session, resumed) != scene_thread(session, cursor)
