"""도서 등록의 규칙: 행을 기관 도서와 사본으로 만든다. 등록 후보의 등록(`registration.py`)이 부른다.

요구사항은 catalog/holdings-import 스펙의 "도서 찾기와 만들기", "사본 값 반영". 같은 책이 있으면 그
기관 도서에 사본을 더하고, 있던 값은 덮어쓰지 않는다(고친 소개만 예외).
"""

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.models import Book
from app.library.hooks import notify_official_changed, notify_row_applied
from app.library.importing.normalize import clean_text
from app.library.models.catalog import (
    AcquisitionType,
    Holding,
    HoldingStatus,
    LibraryBook,
)
from app.library.models.embedding import BookEmbedding
from app.library.models.library import Library
from app.library.services.library_books import connect_official

OVERLAPPED = "다른 작업과 겹쳤어요. 다시 등록해 주세요."


@dataclass
class Snapshot:
    """비교에 쓰는 지금의 책. 등록하며 만든 도서도 더해 함께 등록하는 뒤 행이 다시 쓴다."""

    books_by_isbn: dict[str, LibraryBook]  # 기관 도서
    books_without_isbn: dict[tuple[str, str], LibraryBook]
    officials: dict[str, Book]  # 행의 ISBN에 맞는 공식 서지
    created: list[LibraryBook] = field(default_factory=list)  # 이번에 만든 기관 도서


def _book_key(title: str | None, author: str | None) -> tuple[str, str]:
    return clean_text(title) or "", clean_text(author) or ""


async def _snapshot(session: AsyncSession, library_id: int, rows: list[dict[str, Any]]) -> Snapshot:
    isbns = {row["isbn"] for row in rows if row["isbn"]}
    own = select(LibraryBook).where(LibraryBook.library_id == library_id)
    with_isbn = await session.scalars(own.where(LibraryBook.isbn.in_(isbns))) if isbns else []
    without_isbn = await session.scalars(own.where(LibraryBook.isbn.is_(None)))
    officials = await session.scalars(select(Book).where(Book.isbn.in_(isbns))) if isbns else []
    return Snapshot(
        books_by_isbn={b.isbn: b for b in with_isbn},
        books_without_isbn={_book_key(b.title, b.author): b for b in without_isbn},
        officials={b.isbn: b for b in officials},
    )


def _find_book(row: dict[str, Any], snap: Snapshot) -> LibraryBook | None:
    if row["isbn"]:
        return snap.books_by_isbn.get(row["isbn"])
    return snap.books_without_isbn.get(_book_key(row["title"], row["author"]))


def _holding_values(row: dict[str, Any]) -> dict[str, Any]:
    """행의 값을 새 사본 값으로 바꾼다. 상태는 늘 대출 가능이다."""
    acquisition = (
        AcquisitionType(row["acquisition"]) if row["acquisition"] else AcquisitionType.UNKNOWN
    )
    price = donor = None
    if acquisition == AcquisitionType.PURCHASED:
        price = row["price"]
    elif acquisition == AcquisitionType.DONATED:
        donor = row["donor"]
    return {
        "call_number": row["call_number"],
        "shelf_location": row["shelf_location"],
        "status": HoldingStatus.AVAILABLE,
        "acquisition_type": acquisition,
        "purchase_price": price,
        "donor": donor,
        "source": row["source"],
    }


async def lock_library(session: AsyncSession, library_id: int) -> None:
    """기관 행을 잠가 같은 기관의 등록과 등록 후보 바꾸기가 겹치지 않게 한다."""
    await session.execute(select(Library.id).where(Library.id == library_id).with_for_update())


def _new_book(library_id: int, row: dict[str, Any], snap: Snapshot) -> LibraryBook:
    """기관 도서만 만든다. 입력 값은 공식 서지에 쓰지 않고, 같은 ISBN이 있으면 연결한다."""
    book = LibraryBook(
        library_id=library_id,
        isbn=row["isbn"],
        title=row["title"],
        author=row["author"],
    )
    connect_official(book, snap.officials.get(row["isbn"]))
    snap.created.append(book)
    if row["isbn"]:
        snap.books_by_isbn[row["isbn"]] = book
    else:
        snap.books_without_isbn[_book_key(row["title"], row["author"])] = book
    return book


def _fill_book(book: LibraryBook, row: dict[str, Any]) -> None:
    """이미 있는 값은 입력 값으로 덮어쓰지 않고 빈 필드만 채운다. 고친 소개만 덮어쓴다."""
    if book.publisher is None:
        book.publisher = row["publisher"]
    if book.kdc is None:
        book.kdc = row["kdc"]
    if book.published_date is None and row["published_date"]:
        book.published_date = date.fromisoformat(row["published_date"])
    if row.get("description"):  # 관리자가 등록 후보 창에서 고친 소개. 있던 값도 바꾼다
        book.description = row["description"]


def _register_row(
    session: AsyncSession, library_id: int, row: dict[str, Any], snap: Snapshot
) -> LibraryBook:
    """행 하나: 기관 도서를 찾거나 만들고 새 사본을 더한다."""
    book = _find_book(row, snap)
    if book is None:
        book = _new_book(library_id, row, snap)
    _fill_book(book, row)
    holding = Holding(
        library_id=library_id,
        accession_number=row["accession_number"],
        library_book=book,
        **_holding_values(row),
    )
    session.add(holding)
    return book


async def _notify(
    session: AsyncSession, snap: Snapshot, applied: list[tuple[LibraryBook, dict[str, Any]]]
) -> None:
    """기관 개별 기능에 알린다. 새 도서의 연결을 먼저 알려 파일 근거가 그 위에 놓이게 한다."""
    await session.flush()
    for book in snap.created:
        await notify_official_changed(session, book)
    for book, row in applied:
        await notify_row_applied(session, book, row)


async def _forget_vectors(
    session: AsyncSession, library_id: int, applied: list[tuple[LibraryBook, dict[str, Any]]]
) -> None:
    """소개를 바꾼 책의 예전 기관 도서 벡터를 지운다. 남아 있으면 벡터 준비가 있는 것으로 센다."""
    changed = {book.id for book, row in applied if row.get("description")}
    if changed:
        await session.execute(
            delete(BookEmbedding).where(
                BookEmbedding.library_id == library_id, BookEmbedding.library_book_id.in_(changed)
            )
        )


async def register_rows(session: AsyncSession, library_id: int, rows: list[dict[str, Any]]) -> None:
    """행마다 기관 도서를 찾거나 만들고 새 사본을 더한다.

    부르는 쪽이 기관 행을 잠그고(`lock_library`) 커밋한다. 이미 있는 등록번호나 그사이 만들어진 같은
    ISBN의 도서와 겹치면 IntegrityError다.
    """
    snap = await _snapshot(session, library_id, rows)
    applied = [(_register_row(session, library_id, row, snap), row) for row in rows]
    await _notify(session, snap, applied)
    await _forget_vectors(session, library_id, applied)
