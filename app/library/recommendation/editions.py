"""같은 책의 판본: 판정과 묶기. LLM을 쓰지 않는다.

판본·묶음 표기를 지운 표시 도서명에서 공백과 문장부호를 지운 값이 같고 지은이가 한 명 이상 겹치면
같은 책이다(`코스모스`와 `코스모스 (특별판)`, `총 균 쇠`와 `총, 균, 쇠`). 그 기관의 책끼리만 본다.

- `editions_of`: 기준 책들의 다른 판본. 비슷한 책·최근 기록이 결과에서 뺀다.
- `merge_editions`: 순위 목록에서 같은 책은 앞의 한 권만 남긴다. 제품 service가 결과에 건다.
- `first_volumes`: 끝의 권 번호까지 지워 같은 책의 여러 권도 한 권만 남긴다(`흔한남매 16`과 `15`).
  전국 인기로 채우는 자리에만 쓴다. 인기 순위는 한 시리즈의 여러 권이 앞자리를 차지한다.
"""

import re
from collections.abc import Iterable, Sequence

from sqlalchemy import Select, Text, func, literal, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.models import Book
from app.core.text import match_key, strip_edition
from app.library.models.catalog import LibraryBook
from app.library.recommendation.authors import writer_keys_sql

_TITLE = func.coalesce(Book.title, LibraryBook.title)  # 표시 도서명

# 도서명 끝의 권 번호: `16`, `2권`, `제3권`. 앞에 공백이나 문장부호가 있어야 한다(`시즌2`는 둔다)
_VOLUME = re.compile(r"(?:^|[\s.,:·-]+)(?:제\s*)?\d+\s*권?$")

Edition = tuple[str, frozenset[str]]  # (도서명 맞춤 키, 지은이 키)


def _edition(title: str | None, keys: Iterable[str] | None) -> Edition:
    return match_key(strip_edition(title or "")), frozenset(keys or ())


def strip_volume(title: str) -> str:
    """판본 표기와 끝의 권 번호를 지운 도서명. 지워서 비면(`1984`) 번호를 지우지 않는다."""
    base = strip_edition(title)
    stripped = _VOLUME.sub("", base)
    return stripped if match_key(stripped) else base


def _same(a: Edition, b: Edition) -> bool:
    return bool(a[0]) and a[0] == b[0] and bool(a[1] & b[1])


def _edition_rows(library_id: int, ids: Sequence[int]) -> Select:
    return (
        select(LibraryBook.id, _TITLE, writer_keys_sql())
        .outerjoin(Book, Book.id == LibraryBook.book_id)
        .where(LibraryBook.library_id == library_id, LibraryBook.id.in_(list(ids)))
    )


async def _editions(
    session: AsyncSession, library_id: int, ids: Sequence[int]
) -> dict[int, Edition]:
    if not ids:
        return {}
    rows = await session.execute(_edition_rows(library_id, ids))
    return {book_id: _edition(title, keys) for book_id, title, keys in rows}


async def _candidates(
    session: AsyncSession,
    library_id: int,
    bases: dict[int, Edition],
) -> dict[int, Edition]:
    """기준 책들과 지은이 키가 겹치는 그 기관의 다른 책(기준 책 빼고)."""
    wanted = sorted({key for _, keys in bases.values() for key in keys})
    if not wanted:
        return {}
    query = (
        select(LibraryBook.id, _TITLE, writer_keys_sql())
        .outerjoin(Book, Book.id == LibraryBook.book_id)
        .where(
            LibraryBook.library_id == library_id,
            LibraryBook.id.not_in(list(bases)),
            writer_keys_sql().op("&&")(literal(wanted, ARRAY(Text))),
        )
    )
    rows = await session.execute(query)
    return {book_id: _edition(title, keys) for book_id, title, keys in rows}


async def editions_of(
    session: AsyncSession, library_id: int, library_book_ids: Sequence[int]
) -> set[int]:
    """기준 책들의 다른 판본(기준 책은 빼고). 그 기관의 책만 본다."""
    bases = await _editions(session, library_id, library_book_ids)
    found = await _candidates(session, library_id, bases)
    return {
        book_id
        for book_id, edition in found.items()
        if any(_same(edition, base) for base in bases.values())
    }


async def merge_editions(session: AsyncSession, library_id: int, ids: Sequence[int]) -> list[int]:
    """순위 목록에서 같은 책의 판본은 가장 앞의 한 권만 남긴다. 순서는 그대로다.

    판본끼리 이어지면(A와 B가 같고 B와 C가 같으면) 한 묶음이다. 다른 기관의 id는 판정 값이 없어
    그대로 둔다(부르는 쪽이 그 기관의 책만 넘긴다).
    """
    editions = await _editions(session, library_id, ids)
    parent: dict[int, int] = {}

    def root(book_id: int) -> int:
        while parent.get(book_id, book_id) != book_id:
            book_id = parent[book_id]
        return book_id

    order = list(dict.fromkeys(ids))
    for i, a in enumerate(order):
        for b in order[:i]:
            if a in editions and b in editions and _same(editions[a], editions[b]):
                ra, rb = root(a), root(b)
                if ra != rb:
                    parent[max(ra, rb, key=order.index)] = min(ra, rb, key=order.index)
    seen: set[int] = set()
    kept = []
    for book_id in order:
        group = root(book_id)
        if group not in seen:
            seen.add(group)
            kept.append(book_id)
    return kept


async def first_volumes(
    session: AsyncSession, library_id: int, ids: Sequence[int], limit: int
) -> list[int]:
    """순위 목록에서 같은 책의 여러 권은 가장 앞의 한 권만 남겨 limit권까지. 순서는 그대로다.

    권 번호를 지운 도서명이 같고 지은이가 한 명 이상 겹치면 같은 책이다.
    """
    rows = await session.execute(_edition_rows(library_id, ids))
    works = {book_id: _edition(strip_volume(title or ""), keys) for book_id, title, keys in rows}
    seen: list[Edition] = []
    kept: list[int] = []
    for book_id in ids:
        if len(kept) == limit:
            break
        work = works.get(book_id)
        if work is not None:
            repeated = any(_same(work, other) for other in seen)
            seen.append(work)
            if repeated:
                continue
        kept.append(book_id)
    return kept
