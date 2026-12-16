"""
Places the agents choose (판정 규칙, not an agent).

A scene whose ``venue`` names a group in places.json lets the screenwriter pick its background
from that group's places; later scenes of the same venue that day stay there.
"""

import json
from functools import cache
from importlib.resources import files


@cache
def _places() -> dict[str, dict[str, str]]:
    places = json.loads(files("app").joinpath("content", "places.json").read_text("utf-8"))
    return {group: names for group, names in places.items() if not group.startswith("_")}


def venue_backgrounds(venue: str, backgrounds: set[str]) -> dict[str, str]:
    """Return the registered backgrounds of a venue group with their place names."""
    names = _places().get(venue, {})
    found = {}
    for background in sorted(backgrounds):
        matches = [
            place for place in names if background == place or background.startswith(f"{place}_")
        ]
        if matches:
            found[background] = names[max(matches, key=len)]
    return found
