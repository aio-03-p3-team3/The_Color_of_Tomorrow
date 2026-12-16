"""
Outfit rule (판정 규칙, not an agent).

Every outfit in a character's image folder may be worn (wardrobe.json, rebuilt by
``npm run catalog:characters``). Each outfit carries description tags: the ``tags`` written in
catalog.json, else tags found from words in its name (outfits.json ``name_tags``), else 평상복.
The first time in a day a character is seen in a location group, the staging agent picks an
outfit from the tags, the place and the time (fixed scenes without staging take the location
group's preferred tags, by date). That outfit stays for the rest of the day whenever the
character is back in the same location group, and the wardrobe empties when the date changes.
Exercise outfits (운동) are worn only on exercise backgrounds, where only they are offered;
characters without one keep the outfit they last wore that day.
Christmas outfits are reserved for the three finale backgrounds.
"""

import json
from functools import cache
from hashlib import sha256
from importlib.resources import files

from pydantic import BaseModel, Field

DEFAULT_GROUP = "everyday"
SPORTS_GROUPS = {"sports", "fitness"}
SPORT_TAG = "운동"
PLAIN_TAG = "평상복"
CHRISTMAS_TAG = "크리스마스"


def _content(name: str) -> dict:
    return json.loads(files("app").joinpath("content", name).read_text("utf-8"))


@cache
def _rules() -> dict:
    return _content("outfits.json")


@cache
def _wardrobe() -> dict[str, dict[str, list[str]]]:
    return _content("wardrobe.json")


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


def tags(character_id: str, outfit: str) -> list[str]:
    """Return an outfit's description tags: catalog tags, else tags from its name."""
    written = _wardrobe().get(character_id, {}).get(outfit)
    if written:
        return list(written)
    found = [
        tag for tag, words in _rules()["name_tags"].items() if any(word in outfit for word in words)
    ]
    return found or [PLAIN_TAG]


def wardrobe(character_id: str) -> list[str]:
    """Return every outfit a character has images for (none when there is nothing to choose)."""
    outfits = list(_wardrobe().get(character_id, {}))
    return outfits if len(outfits) > 1 else []


def sportswear(character_id: str) -> list[str]:
    """Return the outfits a character changes into while exercising."""
    return [outfit for outfit in wardrobe(character_id) if SPORT_TAG in tags(character_id, outfit)]


def candidates(character_id: str, group: str) -> list[str]:
    """Return the outfits a character may wear in a location group (empty without images)."""
    sports = sportswear(character_id)
    if group in SPORTS_GROUPS and sports:
        return sports
    ordinary = [outfit for outfit in wardrobe(character_id) if outfit not in sports]
    if group == "christmas":
        christmas = [outfit for outfit in ordinary if CHRISTMAS_TAG in tags(character_id, outfit)]
        return christmas or ordinary
    return [outfit for outfit in ordinary if CHRISTMAS_TAG not in tags(character_id, outfit)]


def described(character_id: str, outfits: list[str]) -> dict[str, list[str]]:
    """Return the description tags of the given outfits, for the staging agent."""
    return {outfit: tags(character_id, outfit) for outfit in outfits}


def recommended(character_id: str, group: str, pool: list[str]) -> list[str]:
    """Return the outfits in ``pool`` with the location group's first matching preferred tag."""
    for tag in _rules()["prefer"].get(group, []):
        if matching := [outfit for outfit in pool if tag in tags(character_id, outfit)]:
            return matching
    return pool


class Wardrobe(BaseModel):
    """Outfits worn so far today, per location group."""

    date: str | None = None
    worn: dict[str, dict[str, str]] = Field(default_factory=dict)
    last_group: str | None = None

    def outfits(self) -> dict[str, str]:
        """Return what everyone wears in the current location group."""
        return dict(self.worn.get(self.last_group or "", {}))


def options(character_id: str, wardrobe: Wardrobe, day: str, background_id: str | None) -> list:
    """Return what staging may choose for a character: the kept outfit, or the candidates."""
    group = location_group(background_id)
    if wardrobe.date == day and character_id in wardrobe.worn.get(group, {}):
        return [wardrobe.worn[group][character_id]]
    return candidates(character_id, group)


def _by_date(day: str, character_id: str, group: str, pool: list[str]) -> str:
    digest = sha256(f"{day}:{character_id}:{group}".encode()).digest()
    return pool[digest[0] % len(pool)]


def dress(
    wardrobe: Wardrobe,
    day: str,
    background_id: str | None,
    character_ids: list[str],
    staged: dict[str, str] | None = None,
) -> Wardrobe:
    """
    Dress everyone for a scene and return the updated wardrobe.

    A new date empties the wardrobe. In a location group seen earlier today a character keeps
    that outfit. Otherwise the staging pick is used when it is a candidate, else a preferred
    candidate chosen by date. Characters without sportswear keep their last outfit on the
    sports ground.
    """
    staged = staged or {}
    if wardrobe.date != day:
        wardrobe = Wardrobe(date=day)
    group = location_group(background_id)
    previous = wardrobe.outfits()
    worn = {name: dict(outfits) for name, outfits in wardrobe.worn.items()}
    here = worn.setdefault(group, {})
    for name in dict.fromkeys(["player", *character_ids]):
        if name in here:
            continue
        pool = candidates(name, group)
        if not pool:
            continue
        if group in SPORTS_GROUPS and not sportswear(name) and name in previous:
            here[name] = previous[name]
        elif staged.get(name) in pool:
            here[name] = staged[name]
        else:
            here[name] = _by_date(day, name, group, recommended(name, group, pool))
    return Wardrobe(date=day, worn=worn, last_group=group)
