"""
Outfit rule (판정 규칙, not an agent).

A character's outfit for the day follows the location of the day's first background and
does not change until the date changes. Characters change into sportswear only while
exercising, that is on a sports background.
"""

import json
from functools import cache
from importlib.resources import files

DEFAULT_GROUP = "everyday"
SPORTS_GROUP = "sports"


@cache
def _rules() -> dict:
    return json.loads(files("app").joinpath("content", "outfits.json").read_text("utf-8"))


def location_group(background_id: str | None) -> str:
    """Return the location group of a background id such as ``gym_track_evening_02``."""
    if background_id:
        matches = [
            (len(location), group)
            for group, locations in _rules()["locations"].items()
            for location in locations
            if background_id == location or background_id.startswith(f"{location}_")
        ]
        if matches:
            return max(matches)[1]
    return DEFAULT_GROUP


def day_outfit(character_id: str, day_start_background: str | None) -> str | None:
    """Return the outfit a character wears all day, or None for characters without images."""
    outfits = _rules()["outfits"].get(character_id)
    if outfits is None:
        return None
    return outfits.get(location_group(day_start_background)) or outfits.get(DEFAULT_GROUP)


def sportswear(character_id: str) -> list[str]:
    """Return the sportswear a character may change into during the day."""
    return list(_rules()["sportswear"].get(character_id, []))


def allowed_outfits(character_id: str, day_start_background: str | None) -> list[str]:
    """Return the day's outfit followed by the sportswear the character may change into."""
    day = day_outfit(character_id, day_start_background)
    if day is None:
        return []
    return [day, *(item for item in sportswear(character_id) if item != day)]


def scene_outfits(
    character_ids: list[str],
    day_start_background: str | None,
    background_id: str | None,
    chosen: dict[str, str] | None = None,
) -> dict[str, str]:
    """
    Pick each character's outfit for the current scene.

    Off the sports ground everyone wears the day's outfit. On it, characters with sportswear
    change into it; staging may pick which sportswear.
    """
    chosen = chosen or {}
    on_sports_ground = location_group(background_id) == SPORTS_GROUP
    result = {}
    for name in dict.fromkeys(["player", *character_ids]):
        allowed = allowed_outfits(name, day_start_background)
        if not allowed:
            continue
        gear = sportswear(name)
        if on_sports_ground and gear:
            pick = chosen.get(name)
            result[name] = pick if pick in gear else gear[0]
        else:
            result[name] = allowed[0]
    return result
