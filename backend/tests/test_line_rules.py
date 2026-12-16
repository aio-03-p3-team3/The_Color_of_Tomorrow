"""One speaker per dialogue box: narration has no speech, a line has one speaker."""

# ruff: noqa: S101, RUF001

from app.agents.line_rules import (
    addresses_self,
    first_sentences,
    line_has_other_speaker,
    narrates,
    narration_has_speech,
    own_part,
    reveals_identity,
    sentences,
    spoken_part,
)


def test_narration_with_quotes_or_speaker_tags_is_rejected() -> None:
    """Flag narration that carries someone's words."""
    assert narration_has_speech("달리가 웃으며 “그럼 걷죠.”라고 말한다.")
    assert narration_has_speech("달리: 그럼 걷죠. 율: 좋아.")
    assert not narration_has_speech("도희가 펜 끝으로 화면의 ‘확인 중’ 문구를 가리킨다.")


def test_a_line_keeps_only_its_own_speaker() -> None:
    """Cut a second speaker's line out of an actor's turn."""
    text = "그렇게 뛰면 세 바퀴 못 가요. 율: 벌써 네 바퀴째야."
    assert line_has_other_speaker(text)
    assert own_part(text) == "그렇게 뛰면 세 바퀴 못 가요."
    assert own_part("오늘은 여기까지예요.") == "오늘은 여기까지예요."


def test_identity_words_are_caught_but_everyday_words_are_not() -> None:
    """Catch 궁 and 전하 as words, without flagging 궁금하다 or 전하다."""
    assert reveals_identity("궁 일정 사이 운동하는데 벌써 네 바퀴째예요.")
    assert reveals_identity("즉위 준비 때문에 바빠요.")
    assert reveals_identity("전하께서 오셨습니다.")
    assert not reveals_identity("그게 궁금했어요.")
    assert not reveals_identity("말 좀 전해 줄래요? 꼭 전하고 싶어요.")
    assert not reveals_identity("집안일 사이에 운동하는데 벌써 네 바퀴째예요.")


def test_long_lines_keep_their_first_two_sentences() -> None:
    """Split sentences at end marks and keep the first two."""
    text = "흐름이 좋아. 화면도 선명해졌어. 이름 후보를 적어볼까? 편하게 말하자."
    assert sentences(text) == [
        "흐름이 좋아.",
        "화면도 선명해졌어.",
        "이름 후보를 적어볼까?",
        "편하게 말하자.",
    ]
    assert first_sentences(text) == "흐름이 좋아. 화면도 선명해졌어."
    assert first_sentences("짧아요.") == "짧아요."


def test_yul_calling_himself_by_name_is_caught() -> None:
    """율 does not call himself "{가명} 씨" or "율 씨": that line belongs to someone else."""
    assert addresses_self("이 원리를 {가명} 씨 말로 설명해 보시겠어요?")
    assert addresses_self("율 씨는 어떻게 생각해요?")
    assert not addresses_self("주문이 들어갔는지 먼저 확인해야겠네요.")
    assert not addresses_self("비율이 이상해요. 효율이 떨어지네요.")


def test_a_spoken_line_does_not_narrate_or_quote() -> None:
    """Catch narration put in a speaker's box and keep only the spoken part."""
    text = "달리가 다시 나란히 달리며 말한다. “페이스가 너무 빠른데요."
    assert narrates(text)
    assert spoken_part(text) == "페이스가 너무 빠른데요."
    assert narrates("“한자리” 앱 써 봤어요?")
    assert not narrates("페이스가 너무 빠른데요. 천천히 가요.")
    assert not narrates("달리는 사람이 많네요.")
