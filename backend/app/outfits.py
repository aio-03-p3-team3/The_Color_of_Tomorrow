"""
Outfit rule (판정 규칙, not an agent).

Each location group (outfits.json) lists outfit candidates per character. The first time in a
day a character is seen in a location group, the staging agent picks one of the candidates
(fixed scenes without staging take a candidate by date). That outfit stays for the rest of the
day whenever the character is back in the same location group, and the wardrobe empties when
the date changes. On exercise backgrounds characters wear the location's exercise outfit;
characters without sportswear keep the outfit they last wore that day.
"""

import json
from functools import cache
from hashlib import sha256
from importlib.resources import files

from pydantic import BaseModel, Field

DEFAULT_GROUP = "everyday"
SPORTS_GROUPS = {"sports", "fitness"}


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


def sportswear(character_id: str) -> list[str]:
    """Return the sportswear a character changes into while exercising."""
    return list(_rules()["sportswear"].get(character_id, []))


def _listed(value: str | list[str] | None) -> list[str]:
    if value is None:
        return []
    return [value] if isinstance(value, str) else list(value)


def candidates(character_id: str, group: str) -> list[str]:
    """Return the outfits a character may wear in a location group (empty without images)."""
    outfits = _rules()["outfits"].get(character_id)
    if outfits is None:
        return []
    if group in SPORTS_GROUPS and sportswear(character_id):
        return _listed(outfits.get(group)) or sportswear(character_id)
    return _listed(outfits.get(group)) or _listed(outfits.get(DEFAULT_GROUP))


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
    that outfit. Otherwise the staging pick is used when it is a candidate, else a candidate
    chosen by date. Characters without sportswear keep their last outfit on the sports ground.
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
            here[name] = _by_date(day, name, group, pool)
    return Wardrobe(date=day, worn=worn, last_group=group)
