"""[platform/bench-agent-evals] 바른 짧은 말 표. 바르게 친 한두 글자에 무관한 책이 섞이는 정도."""

import pytest

from evals.catalog_search.queries import Book
from evals.catalog_search.short_words import (
    AUTHOR_TWO,
    TITLE_ONE,
    TITLE_TWO,
    ShortOutcome,
    pick_words,
    related,
    short_scores,
    short_table_lines,
)

BOOKS = [
    Book(1, "사과가 쿵!", "다다 히로시 저"),
    Book(2, "파과", "구병모 저"),
    Book(3, "한국사 과학", "누구 글"),
    Book(4, "그림책 여행", "한강 지음"),
]


def _score(*outcomes: tuple[str, tuple[int, ...]]):
    [score] = short_scores([ShortOutcome(TITLE_TWO, q, ids) for q, ids in outcomes], BOOKS)
    return score


def test_unrelated_books() -> None:
    """무관한 책: 다른 낱말과 낱말 사이를 걸친 글자는 무관하다."""
    score = _score(("사과", (1, 2, 3)))
    assert score.unrelated == pytest.approx(2 / 3)
    assert (score.mixed, score.mixed_first, score.empty) == (1, 1, 0)


def test_only_first_five_count() -> None:
    """앞 다섯 권과 앞 두 권을 따로 센다."""
    score = _score(("사과", (1, 1, 2)))
    assert (score.mixed, score.mixed_first) == (1, 0)
    assert _score(("사과", (1, 1, 1, 1, 1, 2))).mixed == 0


def test_inside_a_word() -> None:
    """낱말 안의 글자: `그림책`의 `책`은 무관하지 않다."""
    assert _score(("책", (4,))).unrelated == 0


def test_empty_results() -> None:
    """결과가 없는 질의: 빈 질의의 비율을 따로 세고 무관한 비율에는 나온 책만 센다."""
    score = _score(("사과", (1, 2)), ("없음", ()))
    assert (score.empty, score.unrelated, score.mixed) == (0.5, 0.5, 0.5)


def test_related_rules() -> None:
    assert related("내책", "이건 내 책이야", "")
    assert related("한강", "채식주의자", "한강 저")
    assert not related("마", "만복이네 떡집", "")
    assert not related("판본", "여행 (판본)", "")


def test_same_words() -> None:
    """같은 질의: 같은 씨앗 값과 책이면 책 순서와 상관없이 고른 말이 같다."""
    many = [Book(i, f"{chr(0xAC00 + i)}{chr(0xB098 + i)} 책", "") for i in range(50)]
    first = pick_words(many, "s", 10)
    assert first == pick_words(list(reversed(many)), "s", 10)
    assert first != pick_words(many, "t", 10)


def test_picked_kinds() -> None:
    """도서명의 한·두 글자 한글 낱말과 저자의 두 글자 낱말. 역할 말은 뺀다."""
    books = [*BOOKS, Book(5, "왜 AI 안녕", "")]
    picked = {(w.kind, w.text) for w in pick_words(books, 1)}
    assert picked == {
        (TITLE_ONE, "왜"),
        (TITLE_TWO, "파과"),
        (TITLE_TWO, "과학"),
        (TITLE_TWO, "여행"),
        (TITLE_TWO, "안녕"),
        (AUTHOR_TWO, "다다"),
        (AUTHOR_TWO, "누구"),
        (AUTHOR_TWO, "한강"),
    }


def test_table_lines() -> None:
    lines = short_table_lines([ShortOutcome(TITLE_TWO, "사과", (1, 2))], BOOKS)
    assert lines[-1] == "| 도서명 두 글자 | 1 | 50.0% | 100.0% | 100.0% | 0.0% |"
    assert short_table_lines([], BOOKS) == []
