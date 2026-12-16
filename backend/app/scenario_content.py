"""Data format for authored scenarios and their publication catalog."""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.affection import AffectionDelta
from app.story import Ending

Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
Text = Annotated[str, Field(min_length=1)]
ORDINARY_CHOICE_COUNT = 3


class ContentModel(BaseModel):
    """Reject misspelled and undeclared authoring fields."""

    model_config = ConfigDict(extra="forbid")


class Narration(ContentModel):
    """One line of narration."""

    type: Literal["narration"]
    text: Text
    input: Literal["name", "app_name"] | None = None


class Dialogue(ContentModel):
    """One spoken line and the optional expression to show with it."""

    type: Literal["dialogue"]
    text: Text
    speaker_id: Name
    expression: Name | None = None


class Expression(ContentModel):
    """Show a character or change their visible expression."""

    type: Literal["expression"]
    character_id: Name
    expression: Name


class Condition(ContentModel):
    """A previously confirmed choice in a named scene."""

    event_name: Name
    choice_name: Name

    def matches(self, decisions: dict[str, list[str]]) -> bool:
        """Check the applicable scene's confirmed decisions."""
        return self.choice_name in decisions.get(self.event_name, ())


class Option(ContentModel):
    """A player option and its optional forward destination."""

    name: Name
    label: Text
    # What 율 actually says when this option is picked, in his own voice ("어떻게 뛰면 돼요?").
    line: Text | None = None
    jump_to: Name | None = None
    affection_delta: dict[Name, AffectionDelta] | None = None
    # A confession: the named heroine answers by her affection, adding "accepted" or "declined"
    # to this scene's decisions so later scenes can follow her answer.
    verdict: Name | None = None
    # Hidden from the player: how the screenwriter meant the option to land with the heroine.
    # "off" is plausible but misses what she wants, and lowers affection.
    tone: Literal["warm", "neutral", "off"] | None = None


class ChoiceRequest(ContentModel):
    """Stop at this step and await a choice."""

    type: Literal["choice_request"]
    name: Name
    prompt: Text
    choices: Annotated[list[Option], Field(min_length=1)]


class Observation(ContentModel):
    """One character's observations and optional private memory and emotion."""

    character_id: Name
    observation_type: Literal["experienced", "witnessed", "told"]
    known_fact: Text
    interpretation: Text | None = None
    emotion: Name | None = None
    intensity: Annotated[int, Field(ge=0, le=3)] | None = None


class StoryEvent(ContentModel):
    """A fact that becomes confirmed when the script reaches this step."""

    type: Literal["story_event"]
    name: Name
    observations: Annotated[list[Observation], Field(min_length=1)]
    reported_event: Name | None = None
    affection_delta: dict[Name, AffectionDelta] = Field(default_factory=dict)


class EndingText(ContentModel):
    """A final publicly visible line and outcome."""

    result: Ending
    text: Text


class EndingStep(ContentModel):
    """Close the story with an authored result selected by a prior decision."""

    type: Literal["ending"]
    default: EndingText
    when: Condition | None = None
    affection_target: Name | None = None
    matched: EndingText | None = None


class GenerateDialogue(ContentModel):
    """An authored objective for a generated dialogue block."""

    type: Literal["generate_dialogue"]
    objective: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    turn_limit: Annotated[int, Field(strict=True, ge=1, le=12)] = 6
    personas: dict[Name, Text] = Field(default_factory=dict)
    fallback_narration: Text | None = None
    decision: ChoiceRequest | None = None
    required_facts: list[StoryEvent] = Field(default_factory=list)
    # Beat loop: the player's turn is a 3-way choice, a free chat line, or the Director's pick.
    # None keeps the older rule (a player turn only when an authored decision exists).
    player_input: Literal["choice", "chat", "director"] | None = None
    # Progression beats before and after the player's turn (AI writes 율 and the heroines).
    opening_turns: Annotated[int, Field(strict=True, ge=0, le=6)] | None = None
    reaction_turns: Annotated[int, Field(strict=True, ge=1, le=6)] | None = None


ContentStep = Annotated[
    Narration | Dialogue | Expression | ChoiceRequest | StoryEvent | EndingStep | GenerateDialogue,
    Field(discriminator="type"),
]


class EventContent(ContentModel):
    """A scene's media, cast, and ordered steps."""

    mode: Literal["fixed", "generated"] = "fixed"
    title: Text
    character_ids: list[Name] = Field(default_factory=list)
    background_id: Name | None = None
    bgm_id: Name | None = None
    # A places.json group (date): the screenwriter picks the place; background_id is the
    # fallback. Later scenes with the same venue that day stay at the chosen place.
    venue: Name | None = None
    jump_to: Name | None = None
    steps: Annotated[list[ContentStep], Field(min_length=1)]


class DraftEvent(ContentModel):
    """A scene in a draft with a fixed calendar slot."""

    name: Name
    game_date: date
    event_order: Annotated[int, Field(gt=0)]
    required: Condition | None = None
    content: EventContent

    @property
    def slot(self) -> tuple[date, int]:
        """Return the scene's chronological sort key."""
        return self.game_date, self.event_order


class AssetCatalog(ContentModel):
    """The media keys and character expressions available to this version."""

    backgrounds: set[Name]
    music: set[Name]
    characters: dict[Name, set[Name]]


class ScenarioDraft(ContentModel):
    """One immutable scenario version and the data required to publish it."""

    name: Name
    version: Annotated[int, Field(gt=0)]
    title: Text
    start_date: date
    end_date: date
    catalog: AssetCatalog
    events: Annotated[list[DraftEvent], Field(min_length=1)]
