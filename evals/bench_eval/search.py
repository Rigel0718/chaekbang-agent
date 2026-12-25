"""벤치 검색 평가(도서명·저자 찾기). LLM과 외부 API를 부르지 않는다.

기관마다 추천 가능한 책에서 씨앗 값으로 표본(기본 100권)을 고르고, 도서명·저자 찾기 평가와 같은
규칙(`evals/catalog_search/queries.py`)으로 질의를 만들어 같은 지표(`metrics.py`)로 잰다. 판본
표기를 뺀 도서명이 같은 다른 책이 그 기관에 있으면 정답이 하나로 정해지지 않아 표본에서 뺀다.
오타 질의는 치려던 낱말이 도서명에 든 책을 모두 정답으로 본 표를 하나 더 낸다. 바르게 친 한두 글자에
무관한 책이 섞이는 정도도 잰다(`short_words.py`).
"""

import random
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.text import compact
from app.library.recommendation.search import get_candidates, recommendable_ids
from evals.bench_eval.common import LIBRARY_NAMES, Basis
from evals.catalog_search.__main__ import (
    find_short,
    outcomes,
    table_lines,
    typo_table_lines,
    write_misses,
)
from evals.catalog_search.metrics import Outcome, summarize
from evals.catalog_search.queries import Book, Query, clean_title, make_queries
from evals.catalog_search.short_words import ShortOutcome, pick_words, short_table_lines

DEFAULT_SAMPLE = 100  # 2026-12-11 사용자 결정(300에서 줄임)


@dataclass(frozen=True)
class Sample:
    books: list[Book]
    excluded: int  # 도서명이 겹쳐 뺀 책
    pool: int  # 추천 가능한 책


@dataclass
class LibraryReport:
    code: str
    sample: Sample
    queries: list[Query]
    new: list[Outcome]
    base: list[Outcome]
    books: list[Book]  # 추천 가능한 책 전체. 오타 질의의 정답 묶음과 무관한 책을 본다
    short: list[ShortOutcome]  # 바르게 친 한두 글자의 결과

    @property
    def titles(self) -> dict[int, str]:
        return {b.library_book_id: b.title for b in self.books}


def title_key(title: str) -> str:
    return compact(clean_title(title))


def pick_sample(books: Sequence[Book], size: int, seed: int, code: str) -> Sample:
    """도서명이 겹치는 책을 빼고, id 순서의 나머지에서 씨앗 값(기관 코드와 함께)으로 고른다."""
    counts = Counter(title_key(b.title) for b in books)
    unique = sorted(
        (b for b in books if counts[title_key(b.title)] == 1), key=lambda b: b.library_book_id
    )
    excluded = len(books) - len(unique)
    picked = random.Random(f"{seed}-{code}").sample(unique, min(size, len(unique)))
    return Sample(sorted(picked, key=lambda b: b.library_book_id), excluded, len(books))


async def library_books(session: AsyncSession, library_id: int) -> list[Book]:
    ids = list(await session.scalars(recommendable_ids(library_id)))
    candidates = await get_candidates(session, library_id, ids)
    return [
        Book(i, c.library_book.shown("title"), c.library_book.shown("author") or "")
        for i, c in sorted(candidates.items())
    ]


async def evaluate_library(
    session: AsyncSession, code: str, library_id: int, *, size: int, seed: int
) -> LibraryReport:
    books = await library_books(session, library_id)
    sample = pick_sample(books, size, seed, code)
    queries = make_queries(sample.books)
    new, base = await outcomes(session, library_id, queries)
    short = await find_short(session, library_id, pick_words(books, f"{seed}-{code}"))
    return LibraryReport(code, sample, queries, new, base, books, short)


def summary_lines(basis: Basis, reports: Sequence[LibraryReport], seconds: float) -> list[str]:
    lines = [
        f"벤치 검색 평가. {basis.head()}. LLM·외부 API 호출 없음. 실행 {seconds:.0f}초.",
        "회원·대출은 가상이고 소장 도서는 실제 도서관 목록이다. 표본만 잰 값이다.",
    ]
    for r in reports:
        s = r.sample
        lines += [
            "",
            f"### {LIBRARY_NAMES.get(r.code, r.code)} `{r.code}`",
            "",
            f"추천 가능한 책 {s.pool:,}권, 도서명이 겹쳐 뺀 책 {s.excluded:,}권, "
            f"표본 {len(s.books)}권, 질의 {len(r.queries):,}개",
            "",
            *table_lines(summarize(r.new), summarize(r.base)),
            "",
            *typo_table_lines(r.new, r.titles),
            "",
            *short_table_lines(r.short, r.books),
        ]
    return lines


def write_report(out: Path, basis: Basis, reports: Sequence[LibraryReport], seconds: float) -> str:
    out.mkdir(parents=True, exist_ok=True)
    for r in reports:
        write_misses(out, r.code, r.new, r.titles)
    text = "\n".join(summary_lines(basis, reports, seconds)) + "\n"
    (out / "summary.md").write_text(text, encoding="utf-8")
    return text
