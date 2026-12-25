"""[platform/bench-agent-evals] 검색 평가 표본과 결과. LLM 없음."""

from datetime import date
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from evals.bench_eval import search
from evals.bench_eval.common import Basis
from evals.catalog_search.metrics import answer_set, summarize, title_keys
from evals.catalog_search.queries import Book, make_queries
from tests.helpers import add_holding, add_library, add_library_book

BASIS = Basis(seed=20261211, today=date(2026, 12, 11), member_types={})
TITLES = ("달빛 정원", "바다 건너 편지", "작은 숲의 노래", "고양이 탐정 일기", "별을 세는 밤")


def books(n: int = 40) -> list[Book]:
    return [Book(i, f"도서명{i:03d} 이야기", f"저자{i} 저") for i in range(1, n + 1)]


def test_same_sample() -> None:
    """같은 표본: 같은 씨앗 값과 소장 도서면 표본 책과 질의가 같다."""
    first = search.pick_sample(books(), 10, 20261211, "11134717")
    second = search.pick_sample(list(reversed(books())), 10, 20261211, "11134717")
    assert first == second and len(first.books) == 10
    assert make_queries(first.books) == make_queries(second.books)
    other = search.pick_sample(books(), 10, 20261211, "148075")
    assert other.books != first.books


def test_duplicate_titles_excluded() -> None:
    """도서명이 겹치는 책: 판본 표기만 다른 같은 도서명의 두 권은 표본에 없고 뺀 수에 들어간다."""
    pool = [*books(5), Book(100, "데미안", "헤세"), Book(101, "데미안 (완전판)", "헤세")]
    sample = search.pick_sample(pool, 300, 1, "11134717")
    assert {b.library_book_id for b in sample.books} == {1, 2, 3, 4, 5}
    assert (sample.excluded, sample.pool) == (2, 7)


async def _library(session: AsyncSession) -> int:
    library_id = (await add_library(session, name="검색 [벤치 11134717]"))["id"]
    for i, title in enumerate(TITLES):
        item = await add_library_book(session, library_id, None, title=title, author=f"작가{i} 저")
        await add_holding(session, library_id, item["id"], f"H{i}")
    lost = await add_library_book(session, library_id, None, title="잃어버린 책", author="누구")
    await add_holding(session, library_id, lost["id"], "L1", status="lost")
    return library_id


async def test_queries_reuse_catalog_search(session: AsyncSession) -> None:
    """질의 규칙 재사용: 표본 책의 질의가 도서명·저자 찾기 평가의 질의 만들기와 같다."""
    library_id = await _library(session)
    report = await search.evaluate_library(
        session, "11134717", library_id, size=300, seed=BASIS.seed
    )
    assert {b.title for b in report.sample.books} == set(TITLES)  # 추천 가능한 책만
    assert report.queries == make_queries(report.sample.books)
    assert len(report.new) == len(report.queries)


async def test_table_per_library(session: AsyncSession, tmp_path: Path) -> None:
    """기관별 표: 기관마다 종류별 표와 오타 표 하나씩, unrelated 줄은 오탐 비율."""
    library_id = await _library(session)
    reports = [
        await search.evaluate_library(session, code, library_id, size=300, seed=BASIS.seed)
        for code in ("11134717", "148075")
    ]
    lines = search.summary_lines(BASIS, reports, 1.0)
    assert sum(line.startswith("### ") for line in lines) == 2
    assert sum(line.startswith("| 종류") for line in lines) == 2
    assert sum(line.startswith("| 오타 질의") for line in lines) == 2
    assert sum(line.startswith("| 바른 짧은 말") for line in lines) == 2
    kinds = [s.kind for s in summarize(reports[0].new)]
    start = next(i for i, line in enumerate(lines) if line.startswith("| 종류")) + 2
    rows = lines[start : lines.index("", start)]
    assert [row.split(" | ")[0][2:] for row in rows] == kinds
    assert set(kinds) == {q.kind for q in reports[0].queries}
    unrelated = next(row for row in rows if row.startswith("| unrelated"))
    assert "0.0%" in unrelated


async def test_runs_without_llm(session: AsyncSession, tmp_path: Path) -> None:
    """LLM 없음: LLM client 없이 끝까지 돌고 요약을 쓴다."""
    library_id = await _library(session)
    report = await search.evaluate_library(session, "11134717", library_id, size=3, seed=1)
    text = search.write_report(tmp_path, BASIS, [report], 0.5)
    assert (tmp_path / "summary.md").read_text(encoding="utf-8") == text
    assert (tmp_path / "misses-11134717.json").exists()
    assert (tmp_path / "typo-misses-11134717.json").exists()
    assert "LLM·외부 API 호출 없음" in text and "표본 3권" in text


async def test_answers_cover_the_whole_library(session: AsyncSession) -> None:
    """표본 밖의 책, 저자에만 든 낱말, 다른 기관의 책: 이 기관 도서명만, 표본에 없어도 정답이다."""
    library_id = await _library(session)
    other_id = (await add_library(session, name="검색 [벤치 148075]"))["id"]
    ids = {}
    for name, owner, title, author in (
        ("same_word", library_id, "달빛 편지", "누구"),
        ("author_only", library_id, "조용한 오후", "달빛 저"),
        ("other_library", other_id, "달빛 산책", "누구"),
    ):
        item = await add_library_book(session, owner, None, title=title, author=author)
        await add_holding(session, owner, item["id"], f"A-{name}")
        ids[name] = item["id"]
    report = await search.evaluate_library(session, "11134717", library_id, size=1, seed=1)
    sampled = {b.library_book_id for b in report.sample.books}
    assert len(sampled) == 1
    answers = answer_set("달빛", title_keys(report.titles))
    assert {report.titles[i] for i in answers} == {"달빛 정원", "달빛 편지"}
    assert answers - sampled
    assert ids["same_word"] in answers
    assert ids["author_only"] in report.titles and ids["author_only"] not in answers
    assert ids["other_library"] not in report.titles
