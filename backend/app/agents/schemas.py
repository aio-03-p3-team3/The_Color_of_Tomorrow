"""Inputs and uncommitted proposals for the generated-scene agents."""

from datetime import date
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    Field,
    StringConstraints,
    ValidationError,
    ValidatorFunctionWrapHandler,
    field_validator,
    model_validator,
)

from app.scenario_content import ORDINARY_CHOICE_COUNT, AssetCatalog, ContentModel, Name, Option

AgentText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
PositiveTurns = Annotated[int, Field(strict=True, gt=0)]


class ScenePlanInput(ContentModel):
    """Author-supplied constraints for the Director's scene plan."""

    scene_id: Name
    game_date: date
    objective: AgentText
    character_ids: list[Name]
    required_events: list[Name]
    turn_limit: PositiveTurns
    # The scene's background and every registered background the story may use.
    background_id: Name | None = None
    backgrounds: list[Name] = Field(default_factory=list)
    # Places to choose from (background id -> place name) when the scene's place is open.
    venues: dict[Name, str] = Field(default_factory=dict)
    # Names the player gave things ({앱이름} -> 오빠달려): write the placeholder, never the name.
    given_names: dict[str, str] = Field(default_factory=dict)
    # The last confirmed lines of the play so far, oldest first (from the game record).
    recap: list[AgentText] = Field(default_factory=list)
    # The record's report on each heroine, built from the game record without a model call.
    report: "RecordReport | None" = None


class HeroineReport(ContentModel):
    """What the record knows about one heroine so far."""

    character_id: Name
    affection: float
    stage: AgentText
    meetings: int
    memories: list[AgentText] = Field(default_factory=list)
    recent_reasons: list[AgentText] = Field(default_factory=list)
    # Big events that hurt the relationship (rude words, ...), kept until the next meetings.
    incidents: list[AgentText] = Field(default_factory=list)


class RecordReport(ContentModel):
    """The record and analysis results the Director plans the next scene with."""

    heroines: list[HeroineReport]
    days_until_christmas: int


class ScenePlanProposal(ContentModel):
    """The Director's proposed scene goal and staging guidance."""

    objective: AgentText
    guidance: AgentText
    required_events: list[Name]
    turn_limit: PositiveTurns
    # What this scene changes in the story: affection, information or foreshadowing.
    purpose: AgentText | None = None


class KnownEvent(ContentModel):
    """A confirmed fact that the calling code has authorized the agent to see."""

    event_id: UUID
    known_fact: AgentText
    interpretation: AgentText | None = None


class DialogueBlockInput(ContentModel):
    """Confirmed scene context for the Director's next dialogue block."""

    request_id: UUID | None = None
    scene_id: Name
    objective: AgentText
    character_ids: list[Name]
    remaining_turns: PositiveTurns
    recent_events: list[KnownEvent]
    choice_id: Name | None = None
    recap: list[AgentText] = Field(default_factory=list)
    # Names the player gave things ({앱이름} -> 오빠달려): write the placeholder, never the name.
    given_names: dict[str, str] = Field(default_factory=dict)
    # Who may speak and how each sounds (persona, mood), for writing the block's script.
    cast: dict[Name, AgentText] = Field(default_factory=dict)


class ScriptLine(ContentModel):
    """One line of the block's script: who says what, written with the whole exchange in view."""

    speaker_id: Name
    text: AgentText
    expression: Name | None = None


class ScriptCheck(ContentModel):
    """One event or fact of the objective and the script line that carries it."""

    event: AgentText
    line: Annotated[int, Field(strict=True, ge=0)]
    speaker_id: Name


class DialogueBlockProposal(ContentModel):
    """The proposed cast, first speaker and turn budget for one block, with its script."""

    objective: AgentText
    guidance: AgentText
    participants: Annotated[list[Name], Field(min_length=1)]
    first_speaker: Name
    max_turns: Annotated[int, Field(strict=True, ge=1, le=6)]
    # The whole exchange, written at once so order and speakers stay consistent. Empty only
    # from older callers: then every line is written by its Actor alone.
    script: list[ScriptLine] = Field(default_factory=list)
    # Which line carries each event of the objective (checked before any line is shown).
    checklist: list[ScriptCheck] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_participants(self) -> Self:
        """Require unique participants and a first speaker from that group."""
        if len(set(self.participants)) != len(self.participants):
            message = "Dialogue block participants must be unique"
            raise ValueError(message)
        if self.first_speaker not in self.participants:
            message = "The first speaker must be a block participant"
            raise ValueError(message)
        return self


class SceneDraftInput(ContentModel):
    """An approved scene plan and registered media for the Screenwriter."""

    scene_id: Name
    plan: ScenePlanProposal
    catalog: AssetCatalog
    character_ids: list[Name] = Field(default_factory=list)
    decision_required: bool = False
    published_decision: "DecisionProposal | None" = None
    player_input: Literal["choice", "chat", "director"] = "choice"
    recap: list[AgentText] = Field(default_factory=list)
    # Places to choose from (background id -> place name) when the scene's place is open.
    venues: dict[Name, str] = Field(default_factory=dict)


class DecisionProposal(ContentModel):
    """Three uniquely named options for an ordinary decision point."""

    name: Name
    prompt: AgentText
    choices: Annotated[
        list[Option], Field(min_length=ORDINARY_CHOICE_COUNT, max_length=ORDINARY_CHOICE_COUNT)
    ]

    @model_validator(mode="after")
    def check_choice_names(self) -> Self:
        """Require distinct IDs so each choice can be addressed unambiguously."""
        if len({choice.name for choice in self.choices}) != len(self.choices):
            message = "Decision options must have unique names"
            raise ValueError(message)
        return self


class SceneDraftProposal(ContentModel):
    """A Screenwriter draft awaiting scene and asset validation."""

    narration: AgentText
    background_id: Name | None = None
    bgm_id: Name | None = None
    decision: DecisionProposal | None = None
    player_input: Literal["choice", "chat"] = "choice"


class Emotion(ContentModel):
    """A character's emotion and intensity under the game rules."""

    kind: Literal["neutral", "happy", "curious", "uneasy", "sad", "angry"]
    intensity: Annotated[int, Field(strict=True, ge=0, le=3)]

    @model_validator(mode="after")
    def check_intensity(self) -> Self:
        """Require zero intensity for neutral and positive intensity otherwise."""
        if (self.kind == "neutral") != (self.intensity == 0):
            message = "Only a neutral emotion has zero intensity"
            raise ValueError(message)
        return self


class EmotionProposal(Emotion):
    """An Actor's proposed emotion with an event the engine can check."""

    trigger_event_id: UUID


class ActorInput(ContentModel):
    """The active Actor's persona, state and scoped observations and memories."""

    character_id: Name
    persona: AgentText
    block: DialogueBlockProposal
    emotion: Emotion
    hidden_affection: float
    recent_events: list[KnownEvent]
    memories: list[KnownEvent]
    allowed_expressions: list[Name] = Field(default_factory=list)
    # What the player has read just before (narration included), so it is not told again.
    recap: list[AgentText] = Field(default_factory=list)
    # Names the player gave things ({앱이름} -> 오빠달려): write the placeholder, never the name.
    given_names: dict[str, str] = Field(default_factory=dict)
    # Set while the heroine's affection is below zero: how she shows she is upset.
    mood: AgentText | None = None
    # The scripted line for this turn: keep what it says, only fit the character's voice.
    script_line: AgentText | None = None


class ActorProposal(ContentModel):
    """One proposed turn from the Actor already selected by the router."""

    dialogue: AgentText
    action: AgentText | None = None
    expression: Name | None = None
    next_speaker: Name | None = None
    end_block: Annotated[bool, Field(strict=True)] = False
    # The speaker ended the meeting or lesson here (left, called it off): later beats are skipped.
    ends_scene: Annotated[bool, Field(strict=True)] = False
    emotion_proposal: EmotionProposal | None = None

    @field_validator("emotion_proposal", "next_speaker", mode="wrap")
    @classmethod
    def discard_invalid_suggestion(
        cls, value: object, handler: ValidatorFunctionWrapHandler
    ) -> EmotionProposal | str | None:
        """Keep a valid line when its optional emotion or routing suggestion is malformed."""
        try:
            return handler(value)
        except ValidationError:
            return None


class AnalysisInput(ContentModel):
    """One confirmed player choice and its confirmed reaction block."""

    request_id: UUID | None = None
    choice_id: Name
    choice_label: AgentText
    # The screenwriter's hidden intent for the option (warm, neutral, off), if any.
    choice_tone: Literal["warm", "neutral", "off"] | None = None
    # True when the player typed 율's words: their content must be judged.
    player_wrote: bool = False
    choice_event_id: UUID
    reaction_events: list[KnownEvent]
    eligible_character_ids: list[Name] = Field(default_factory=list)


class AnalysisProposal(ContentModel):
    """Suggested relationship deltas and memory importance for engine validation."""

    choice_id: Name
    affection_delta_proposal: dict[Name, Annotated[int, Field(strict=True)]]
    memory_importance: Annotated[float, Field(strict=True, ge=0, le=1)]
    event_id: UUID
    reason: AgentText


class CharacterCue(ContentModel):
    """How one character first appears: a registered expression and a short action."""

    expression: Name | None = None
    action: AgentText | None = None
    outfit: Name | None = None


class SceneStaging(ContentModel):
    """Registered media and character cues the staging agent chose for the scene."""

    background_id: Name | None = None
    bgm_id: Name | None = None
    character_cues: dict[Name, CharacterCue] = Field(default_factory=dict)


class SceneDirective(ContentModel):
    """
    The Director's hand-off for one scene, shared by every downstream agent.

    Character agents act on the objective, guidance and turn limit; the record agent analyses
    the stop point's choice; the staging step shows the narration and media. The same
    ``request_id`` appears in every dialogue block and analysis request for the scene.
    """

    request_id: UUID
    scene_id: Name
    game_date: date
    objective: AgentText
    guidance: AgentText
    character_ids: list[Name]
    turn_limit: PositiveTurns
    required_events: list[Name]
    narration: AgentText
    stop_point: DecisionProposal | None = None
    staging: SceneStaging
    used_fallback: bool = False


class StagingInput(ContentModel):
    """The Director's hand-off plus the registered assets the staging agent may pick from."""

    directive: SceneDirective
    backgrounds: list[Name]
    music: list[Name]
    expressions: dict[Name, list[Name]]
    # Outfits staging may pick per character: candidates for this place, or the one kept today.
    outfits: dict[Name, list[Name]] = Field(default_factory=dict)
    # Description tags per outfit (정장, 캐주얼, 데이트, 운동 ...), to match place and time.
    outfit_tags: dict[Name, dict[Name, list[str]]] = Field(default_factory=dict)


class StagingProposal(ContentModel):
    """The staging agent's proposed place, music and per-character cues."""

    background_id: Name | None = None
    bgm_id: Name | None = None
    character_cues: dict[Name, CharacterCue] = Field(default_factory=dict)
