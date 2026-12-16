"""Playable opening scenario and player-facing game state."""

from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

HEROINE_NAMES = {"heroine_a": "A", "heroine_b": "B", "heroine_c": "C"}


class Step(StrEnum):
    """Scenes in the initial playable scenario."""

    OPENING = "cafe_opening"
    INVITATION = "cafe_invitation"
    REACTION = "cafe_reaction"
    DATE = "date_meeting"
    CONFESSION = "christmas_confession"
    ENDING = "christmas_ending"


NEXT_STEP = {Step.OPENING: Step.INVITATION, Step.REACTION: Step.DATE, Step.DATE: Step.CONFESSION}


class GameState(BaseModel):
    """Private story state saved alongside the session revision."""

    model_config = ConfigDict(frozen=True)

    step: Step = Step.OPENING
    invited_character_id: str | None = None
    confession_target_id: str | None = None


class Line(BaseModel):
    """A line of narration or character dialogue."""

    text: str
    speaker_id: str | None = None
    expression: str | None = None
    input: Literal["name", "app_name", "chat"] | None = None


class Choice(BaseModel):
    """A player action offered by the current scene."""

    id: str
    label: str
    # 율's spoken line for the option, shown in the dialogue box after it is picked.
    line: str | None = None


class Scene(BaseModel):
    """Content the client may show at the current step."""

    id: str
    date: str
    title: str
    lines: list[Line]
    choices: list[Choice] = Field(default_factory=list)
    background_id: str | None = None
    bgm_id: str | None = None
    character_expressions: dict[str, str] = Field(default_factory=dict)
    # Outfit per character (outfits.py): fixed for the day, sportswear allowed.
    character_outfits: dict[str, str] = Field(default_factory=dict)
    cast: list[str] = Field(default_factory=list)


class Ending(BaseModel):
    """The visible result of the Christmas decision."""

    outcome: Literal["couple", "rejected", "single"]
    target_id: str | None = None


class SessionView(BaseModel):
    """Snapshot returned to the client after reading or changing a session."""

    id: UUID
    revision: int
    scenario_id: UUID | None = None
    status: Literal["reading", "awaiting_choice", "ended"]
    scene: Scene
    ending: Ending | None = None


def _choices(verb: str, label: str) -> list[Choice]:
    return [
        Choice(id=f"{verb}_{character_id}", label=f"{name}에게 {label}")
        for character_id, name in HEROINE_NAMES.items()
    ]


INVITATIONS = _choices("invite", "데이트 신청하기")
CONFESSIONS = [*_choices("confess", "고백하기"), Choice(id="no_confession", label="고백하지 않기")]
INVITATION_TARGETS = {f"invite_{character_id}": character_id for character_id in HEROINE_NAMES}
CONFESSION_TARGETS = {
    **{f"confess_{character_id}": character_id for character_id in HEROINE_NAMES},
    "no_confession": None,
}

OPENING = Scene(
    id=Step.OPENING,
    date="12-10",
    title="겨울 저녁의 카페",
    lines=[Line(text="크리스마스를 앞둔 저녁, 황태자는 카페에서 A, B, C와 함께 차를 마셨다.")],
    background_id="cafe_023",
    bgm_id="romantic_piano",
)
INVITATION = Scene(
    id=Step.INVITATION,
    date="12-10",
    title="다음 만남",
    lines=[Line(text="자리를 떠나기 전, 황태자는 누구에게 먼저 다음 만남을 제안할지 생각했다.")],
    choices=INVITATIONS,
    background_id="cafe_023",
    bgm_id="romantic_piano",
)
CONFESSION = Scene(
    id=Step.CONFESSION,
    date="12-25",
    title="크리스마스의 고백",
    lines=[Line(text="크리스마스 저녁, 황태자는 자신의 마음을 누구에게 전할지 결정해야 한다.")],
    choices=CONFESSIONS,
)
FIXED_SCENES = {scene.id: scene for scene in (OPENING, INVITATION, CONFESSION)}


def apply_choice(state: GameState, choice_id: str) -> GameState | None:
    """Apply an offered choice and return its next state."""
    if state.step == Step.INVITATION and choice_id in INVITATION_TARGETS:
        return GameState(step=Step.REACTION, invited_character_id=INVITATION_TARGETS[choice_id])
    if state.step == Step.CONFESSION and choice_id in CONFESSION_TARGETS:
        return GameState(
            step=Step.ENDING,
            invited_character_id=state.invited_character_id,
            confession_target_id=CONFESSION_TARGETS[choice_id],
        )
    return None


def _date_scene(state: GameState) -> Scene:
    character_id = state.invited_character_id
    if character_id is None:
        msg = "A date scene requires an invited character"
        raise ValueError(msg)
    if state.step == Step.REACTION:
        return Scene(
            id=state.step,
            date="12-10",
            title="데이트 약속",
            lines=[
                Line(
                    text="좋아요. 이틀 뒤에 다시 만나요.",
                    speaker_id=character_id,
                    expression="smile",
                )
            ],
            background_id="cafe_023",
            bgm_id="romantic_piano",
        )
    return Scene(
        id=state.step,
        date="12-12",
        title="약속한 날",
        lines=[Line(text="그날 먼저 약속을 잡아 줘서 고마웠어요.", speaker_id=character_id)],
    )


def _ending_scene(state: GameState) -> tuple[Scene, Ending]:
    target = state.confession_target_id
    if target is None:
        ending = Ending(outcome="single")
        text = "황태자는 마음을 서둘러 전하지 않기로 했다. 각자의 크리스마스가 그렇게 저물었다."
    elif target == state.invited_character_id:
        ending = Ending(outcome="couple", target_id=target)
        text = "나도 그날의 약속을 기억하고 있어요. 앞으로도 함께 만나고 싶어요."
    else:
        ending = Ending(outcome="rejected", target_id=target)
        text = "마음을 전해 줘서 고마워요. 저는 아직 같은 마음이 아니에요."
    return Scene(
        id=Step.ENDING,
        date="12-25",
        title="크리스마스의 끝",
        lines=[Line(text=text, speaker_id=target)],
    ), ending


def present(session_id: UUID, revision: int, state: GameState) -> SessionView:
    """Expose only the current scene and any ending the player has reached."""
    if state.step == Step.ENDING:
        scene, ending = _ending_scene(state)
        return SessionView(
            id=session_id, revision=revision, status="ended", scene=scene, ending=ending
        )
    scene = FIXED_SCENES.get(state.step) or _date_scene(state)
    return SessionView(
        id=session_id,
        revision=revision,
        status="awaiting_choice" if scene.choices else "reading",
        scene=scene,
    )
