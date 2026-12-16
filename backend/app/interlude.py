"""The prepared scene shown while the AI cannot write: an urgent call from the palace."""

from app.scenario_runtime import ScenarioEvent

HEROINE_NAMES = {"heroine_a": "서윤", "heroine_b": "도희", "heroine_c": "달리"}


def _object(name: str) -> str:
    """Pick 을/를 after a Korean name by its final consonant."""
    return "을" if (ord(name[-1]) - 0xAC00) % 28 else "를"


def _with(name: str) -> str:
    """Pick 과/와 after a Korean name by its final consonant."""
    return "과" if (ord(name[-1]) - 0xAC00) % 28 else "와"


def interlude_lines(event: ScenarioEvent, *, next_day: bool) -> list[str]:
    """
    Write a few lines that buy time while the next scene is written again.

    Narration only: no sprite has to appear, and 율 says nothing that would give him away in
    front of a heroine (the palace is named only in narration, as the scenario does).
    """
    cast = event.content.character_ids
    heroines = [HEROINE_NAMES[name] for name in cast if name in HEROINE_NAMES]
    if "minjae" in cast:
        lines = [
            "그때 집무실 문이 급하게 두 번 울렸다.",
            "진영이 방금 들어온 보고를 들고 들어왔다. ‘급한 일정이 생겼습니다. 바로 움직이셔야 합니다.’",  # noqa: RUF001, E501
        ]
    else:
        lines = [
            "그때 주머니 속 휴대폰이 길게 울렸다. 진영의 번호였다.",
            "‘급한 일정이 생겼습니다. 지금 차를 보내겠습니다.’ 진영의 목소리가 평소보다 빨랐다.",  # noqa: RUF001
        ]
    if heroines:
        names = heroines[-1]
        for name in reversed(heroines[:-1]):
            names = f"{name}{_with(name)} {names}"
        lines.append(
            f"율은 {names}에게 집에 급한 일이 생겼다고 사과하고, 서둘러 자리에서 일어났다."
        )
        lines.append(f"뒤에 남은 {heroines[0]}{_object(heroines[0])} 한 번 돌아보고 차에 올랐다.")
    else:
        lines.append("율은 하던 일을 내려놓고 서둘러 차에 올랐다.")
    lines.append(
        "그날 남은 일정은 궁에서 보냈다."
        if next_day
        else "급한 일은 생각보다 빨리 끝났고, 율은 서둘러 돌아왔다."
    )
    return lines
