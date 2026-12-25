"""검색 평가의 질의 만들기와 지표. 표본 없이 작은 자료로 본다."""

import json
from pathlib import Path

import pytest

from app.core.text import compact, jamo
from evals.catalog_search.__main__ import typo_table_lines, write_misses
from evals.catalog_search.metrics import (
    Outcome,
    answer_set,
    rank,
    summarize,
    title_keys,
    typo_in_titles,
    typo_misses,
    typo_scores,
)
from evals.catalog_search.queries import (
    TYPO_KINDS,
    Book,
    author_name,
    clean_title,
    make_queries,
    query_base,
    suggest_inputs,
    typo,
)

BOOKS = [
    Book(1, "데미안", "헤르만 헤세 저/전영애 역"),
    Book(2, "최소한의 한국사", "최태성"),
    Book(3, "진짜 진짜 재밌는 공룡 그림책 (완전판)", "라이브 편집부"),
]


def test_queries_are_deterministic() -> None:
    assert make_queries(BOOKS) == make_queries(BOOKS)


def test_query_kinds() -> None:
    kinds = {q.kind for q in make_queries(BOOKS)}
    assert {"exact", "spacing", "prefix", "author", "vowel", "final", "key"} <= kinds
    assert {"word", "suggest", "found", "unrelated"} <= kinds


def test_typo_changes_one_place() -> None:
    for kind in ("vowel", "final", "key"):
        wrong = typo("데미안", kind, "데미안")
        assert wrong is not None and wrong != "데미안"
        assert len(wrong) == 3
        assert sum(a != b for a, b in zip(wrong, "데미안", strict=True)) == 1
    assert typo("ABC", "vowel", "ABC") is None


def test_helpers() -> None:
    assert clean_title("공룡 그림책 (완전판)") == "공룡 그림책"
    assert clean_title("[예스리커버] 아는 만큼 보인다") == "아는 만큼 보인다"
    assert query_base("데미안") == "데미안"
    assert query_base("은하수를 여행하는 히치하이커를 위한 안내서") == "은하수를"
    assert author_name("앤디 위어 저/박아람 역") == "앤디 위어"
    assert author_name("최태성") == "최태성"
    assert suggest_inputs("데미안") == ["데ㅁ", "데미ㅇ", "데미안"]
    assert jamo("데미안").startswith(jamo(suggest_inputs("데미안")[1]))


def test_spacing_query() -> None:
    spacing = [q.text for q in make_queries(BOOKS) if q.kind == "spacing"]
    assert "최소한의한국사" in spacing
    assert compact(spacing[0]) == compact("데미안")


def test_metrics() -> None:
    outcomes = [
        Outcome("exact", "a", 1, (1, 2)),
        Outcome("exact", "b", 2, (1, 3, 4, 5, 6, 2)),
        Outcome("exact", "c", 3, ()),
        Outcome("unrelated", "d", None, (7,)),
        Outcome("unrelated", "e", None, ()),
    ]
    assert rank(2, (1, 2)) == 2 and rank(9, (1,)) is None and rank(None, (1,)) is None
    scores = {s.kind: s for s in summarize(outcomes)}
    exact = scores["exact"]
    assert (exact.count, exact.hit1, exact.found) == (3, 1 / 3, 2 / 3)
    assert exact.hit5 == 1 / 3  # 6위는 5위 안이 아니다
    assert abs(exact.mrr - (1 + 1 / 6) / 3) < 1e-9
    assert scores["unrelated"].any_rate == 0.5


def test_typo_queries_keep_their_base() -> None:
    """오타 질의에만 오타를 내기 전 낱말이 있다."""
    titles = {b.library_book_id: b.title for b in BOOKS}
    queries = make_queries(BOOKS)
    assert {q.kind for q in queries if q.base is not None} == set(TYPO_KINDS)
    for q in queries:
        if q.kind in TYPO_KINDS:
            assert q.target is not None and q.base == query_base(titles[q.target])
            assert compact(q.text) != compact(q.base)


# [platform/bench-agent-evals] 오타 질의의 정답 묶음

SERIES = {i: f"먼나라 이웃나라 {i}" for i in range(1, 8)}


def _score(outcomes: list[Outcome], titles: dict[int, str], label: str = "전체"):
    return next(s for s in typo_scores(outcomes, titles) if s.label == label)


def test_answer_set_same_series() -> None:
    """같은 시리즈의 다른 권: 새 기준은 1위 적중, 한 권 기준은 1위 적중이 아니다."""
    outcome = Outcome("final", "먼나란", 1, (2, 3, 4, 5, 6, 1), "먼나라")
    score = _score([outcome], SERIES)
    assert (score.hit1, score.hit5, score.fill, score.target_hit5) == (1, 1, 1, 0)
    assert summarize([outcome])[0].hit1 == 0


def test_answer_set_needs_the_word() -> None:
    """낱말이 없는 책: 도서명에 치려던 낱말이 없는 책뿐이면 5위 안 적중이 아니다."""
    titles = {1: "의사 이야기", 2: "부의 갈림길"}
    score = _score([Outcome("key", "의가", 1, (2,), "의사")], titles)
    assert (score.hit1, score.hit5, score.fill) == (0, 0, 0)


def test_answer_set_ignores_spacing_and_editions() -> None:
    """공백과 대소문자를 무시하고 비교하고, 질의를 만든 책은 늘 정답 묶음에 있다."""
    keys = title_keys({1: "옛날  옛날 이야기", 2: "OLD 옛날옛날", 3: "옛 이야기"})
    assert answer_set("옛날 옛날", keys) == {1, 2}
    book = Book(9, "[예스리커버] 데 미 안 (완전판)", "헤세")
    assert 9 in answer_set(query_base(book.title), title_keys({9: book.title}))


# [platform/bench-agent-evals] 오타 표


def test_typo_fill() -> None:
    """5위 안 채움: 정답 3권 중 2권이 앞 다섯 권에 있으면 2/3다."""
    titles = {1: "염소 하나", 2: "염소 둘", 3: "염소 셋", 4: "고래", 5: "사슴", 6: "여우"}
    score = _score([Outcome("final", "염손", 1, (4, 1, 5, 2, 6, 3), "염소")], titles)
    assert (score.hit1, score.hit5) == (0, 1)
    assert score.fill == pytest.approx(2 / 3)


def test_typo_fill_with_many_answers() -> None:
    """정답이 다섯 권보다 많음: 앞 다섯 권이 모두 정답이면 채움은 1이다."""
    titles = {i: f"안녕 {i}" for i in range(1, 21)}
    score = _score([Outcome("vowel", "안넝", 20, (1, 2, 3, 4, 5), "안녕")], titles)
    assert (score.fill, score.target_hit5) == (1, 0)


def test_typo_length_rows() -> None:
    """길이별 줄: 있는 길이만 내고, 줄의 질의 수를 더하면 전체와 같다."""
    titles = {1: "안녕", 2: "코믹메이플 이야기"}
    outcomes = [
        Outcome("vowel", "안넝", 1, (1,), "안녕"),
        Outcome("key", "안명", 1, (), "안녕"),
        Outcome("key", "코닉메이플이", 2, (2,), "코믹메이플이"),
        Outcome("exact", "안녕", 1, (1,)),
    ]
    counts = {s.label: s.count for s in typo_scores(outcomes, titles)}
    assert counts == {"전체": 3, "vowel": 1, "key": 2, "2글자 이하": 2, "5글자 이상": 1}


def test_typo_without_results() -> None:
    """결과가 없는 질의: 적중이 아니고 채움은 0이며 질의 수에는 들어간다."""
    score = _score([Outcome("vowel", "안넝", 1, (), "안녕")], {1: "안녕"})
    assert (score.count, score.hit1, score.hit5, score.fill) == (1, 0, 0, 0)


def test_typo_that_is_another_word() -> None:
    """오타가 다른 도서명에 있음: 채점에서 빼지 않고 표 아래에 수를 적는다."""
    titles = {1: "당신의 하루", 2: "강신주의 감정수업"}
    outcomes = [
        Outcome("key", "강신", 1, (2,), "당신"),
        Outcome("vowel", "댱신", 1, (1,), "당신"),
    ]
    assert typo_in_titles(outcomes, titles) == 1
    assert _score(outcomes, titles).count == 2
    lines = typo_table_lines(outcomes, titles)
    assert lines[-1].startswith("오타가 그대로 다른 도서명에 든 질의 1개")
    assert "| 전체 | 2 |  50.0% |  50.0% |  50.0% |  50.0% |" in lines


# [platform/bench-agent-evals] 검색 평가 결과


def test_typo_misses_file(tmp_path: Path) -> None:
    """놓친 오타 질의 파일: 정답 묶음이 5위 안에 없는 질의만 있고 오타 전 낱말이 적힌다."""
    titles = {**SERIES, 8: "안녕", 9: "겨울 이불"}
    outcomes = [
        Outcome("final", "먼나란", 1, (2, 3, 4, 5, 6, 1), "먼나라"),
        Outcome("vowel", "안넝", 8, (9,), "안녕"),
    ]
    assert [m.text for m in typo_misses(outcomes, titles)] == ["안넝"]
    write_misses(tmp_path, "x", outcomes, titles)
    missed = json.loads((tmp_path / "misses-x.json").read_text(encoding="utf-8"))
    typo_missed = json.loads((tmp_path / "typo-misses-x.json").read_text(encoding="utf-8"))
    assert [m["text"] for m in missed] == ["먼나란", "안넝"]
    assert [(m["text"], m["base"], m["answers"]) for m in typo_missed] == [("안넝", "안녕", 1)]
