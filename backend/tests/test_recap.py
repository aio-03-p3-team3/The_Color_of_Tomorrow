"""The Director and block planner read the latest lines of play from the game record."""

# ruff: noqa: S101

from types import SimpleNamespace
from uuid import uuid4

from app.generation import _recap


def test_recap_keeps_each_line_once_oldest_first() -> None:
    """Merge observer rows of the same event and list lines in play order."""
    first, choice, second = uuid4(), uuid4(), uuid4()
    rows = [  # newest first, one row per observer
        SimpleNamespace(id=second, payload={"speaker_id": "heroine_c", "text": "그럼 걷죠."}),
        SimpleNamespace(id=second, payload={"speaker_id": "heroine_c", "text": "그럼 걷죠."}),
        SimpleNamespace(
            id=choice, payload={"choice_name": "ask_tip", "label": "뛰는 법을 묻는다."}
        ),
        SimpleNamespace(id=first, payload={"speaker_id": "player", "text": "네 바퀴째인데."}),
    ]
    assert _recap(rows) == [
        "player: 네 바퀴째인데.",
        "율의 선택: 뛰는 법을 묻는다.",
        "heroine_c: 그럼 걷죠.",
    ]
