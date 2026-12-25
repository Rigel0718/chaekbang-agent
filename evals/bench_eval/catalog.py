"""벤치 평가 기관을 AI 사서 평가의 카탈로그(`SampleCatalog`)로 읽는다. 읽기만 한다.

규칙 검사(`evals/librarian/checks.py`)는 이 객체만 본다.
- 상태: 대출 가능 사본이 있으면 AVAILABLE, 대출 중 사본만 있으면 ON_LOAN, 그 밖(분실·훼손·제적만)은
  LOST_ONLY(추천 불가). 추천 가능은 추천 후보 함수(`get_candidates`)의 `recommendable`과 같다.
- 글: 표시 도서명·부제·시리즈·저자·소개(공식 값 먼저, 없으면 기관 값)를 줄로 이은 것.
- 어린이 도서: 그 기관의 `library_book_audiences`가 children인 책.
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.children.service import children_book_ids
from app.library.models.catalog import LibraryBook
from app.library.recommendation.search import get_candidates
from evals.librarian.catalog import BookState, SampleCatalog

TEXT_FIELDS = ("title", "subtitle", "series_name", "author", "description")


def shown(book: LibraryBook, name: str) -> Any:
    official = getattr(book.book, name, None) if book.book is not None else None
    return official if official is not None else getattr(book, name, None)


def book_text(book: LibraryBook) -> str:
    return "\n".join(str(v) for v in (shown(book, k) for k in TEXT_FIELDS) if v)


@dataclass
class BenchCatalog:
    catalog: SampleCatalog
    described: set[int] = field(default_factory=set)  # 소개가 있는 책


async def load_bench_catalog(session: AsyncSession, library_id: int) -> BenchCatalog:
    ids = list(
        await session.scalars(select(LibraryBook.id).where(LibraryBook.library_id == library_id))
    )
    candidates = await get_candidates(session, library_id, ids)
    catalog = SampleCatalog(library_id)
    described: set[int] = set()
    for book_id, c in candidates.items():
        if c.available_count:
            state = BookState.AVAILABLE
        elif c.on_loan_count:
            state = BookState.ON_LOAN
        else:
            state = BookState.LOST_ONLY
        catalog.states[book_id] = state
        catalog.titles[book_id] = shown(c.library_book, "title") or ""
        catalog.texts[book_id] = book_text(c.library_book)
        if c.library_book.book_id is not None:
            catalog.official.add(book_id)
        if shown(c.library_book, "description"):
            described.add(book_id)
    catalog.children = set(await session.scalars(children_book_ids(library_id)))
    return BenchCatalog(catalog, described)
