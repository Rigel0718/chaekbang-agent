"""파일 등록(도서 목록 가져오기) service: 미리 보기, 적용, 기록 조회, 미리 보기 삭제.

엑셀·CSV 목록으로 도서 여러 권을 한 번에 등록한다.
파일의 행 중 그 기관에 아직 없는 등록번호만 새 사본(대출 가능)으로 등록하고, 이미 있는
등록번호의 행은 건너뛴다. 있는 사본과 파일에 없는 사본은 바꾸지 않는다.
"""

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.models import Book
from app.core import clock
from app.core.errors import ConflictError, InvalidRequestError
from app.core.tenancy import get_owned
from app.library.hooks import notify_official_changed, notify_row_applied
from app.library.importing.columns import find_header
from app.library.importing.errors import ImportFileError
from app.library.importing.normalize import clean_text
from app.library.importing.reader import read_table
from app.library.importing.rows import FLAG_NO_ISBN, FLAG_NO_PRICE, acquisition_flags, parse_rows
from app.library.models.catalog import (
    AcquisitionType,
    Holding,
    HoldingImport,
    HoldingSource,
    HoldingStatus,
    ImportStatus,
    LibraryBook,
)
from app.library.models.library import Library
from app.library.services.library_books import connect_official

LABEL = "파일 등록 기록"
OVERLAPPED = "다른 작업과 겹쳤어요. 다시 등록해 주세요."


class Outcome(StrEnum):
    CREATE = "create"  # 새로 등록
    EXISTING = "existing"  # 그 기관에 이미 있는 등록번호. 건너뛴다
    SKIPPED = "skipped"  # 읽지 못한 행(필수 값 없음, 파일 안 중복 등)


@dataclass
class Snapshot:
    """비교에 쓰는 현재 소장 도서. 적용 중에 만든 도서도 더해 같은 파일의 뒤 행이 다시 쓴다."""

    holdings: dict[str, Holding]
    books_by_isbn: dict[str, LibraryBook]  # 기관 도서
    books_without_isbn: dict[tuple[str, str], LibraryBook]
    officials: dict[str, Book]  # 행의 ISBN에 맞는 공식 서지
    created: list[LibraryBook] = field(default_factory=list)  # 이번 적용에서 만든 기관 도서


@dataclass
class RowPlan:
    outcome: Outcome
    flags: list[str]
    values: dict[str, Any] = field(default_factory=dict)  # 새 사본에 넣을 값
    book: LibraryBook | None = None  # 찾은 기관 도서. None이면 새로 만든다


def _book_key(title: str | None, author: str | None) -> tuple[str, str]:
    return clean_text(title) or "", clean_text(author) or ""


async def _snapshot(session: AsyncSession, library_id: int, rows: list[dict[str, Any]]) -> Snapshot:
    holdings = await session.scalars(select(Holding).where(Holding.library_id == library_id))
    isbns = {row["isbn"] for row in rows if row["isbn"]}
    own = select(LibraryBook).where(LibraryBook.library_id == library_id)
    with_isbn = await session.scalars(own.where(LibraryBook.isbn.in_(isbns))) if isbns else []
    without_isbn = await session.scalars(own.where(LibraryBook.isbn.is_(None)))
    officials = await session.scalars(select(Book).where(Book.isbn.in_(isbns))) if isbns else []
    return Snapshot(
        holdings={h.accession_number: h for h in holdings},
        books_by_isbn={b.isbn: b for b in with_isbn},
        books_without_isbn={_book_key(b.title, b.author): b for b in without_isbn},
        officials={b.isbn: b for b in officials},
    )


def _find_book(row: dict[str, Any], snap: Snapshot) -> LibraryBook | None:
    if row["isbn"]:
        return snap.books_by_isbn.get(row["isbn"])
    return snap.books_without_isbn.get(_book_key(row["title"], row["author"]))


def _holding_values(row: dict[str, Any]) -> dict[str, Any]:
    """파일 값을 새 사본 값으로 바꾼다. 상태는 늘 대출 가능이다."""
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
        "source": HoldingSource(row.get("source", HoldingSource.IMPORTED)),
    }


def _plan_row(row: dict[str, Any], snap: Snapshot) -> RowPlan:
    file_flags = [f for f in row["flags"] if f not in (FLAG_NO_ISBN, FLAG_NO_PRICE)]
    if row["skip_reason"]:
        return RowPlan(Outcome.SKIPPED, file_flags)
    if row["accession_number"] in snap.holdings:
        return RowPlan(Outcome.EXISTING, [])  # 등록하지 않는 행이라 확인할 표기도 없다

    book = _find_book(row, snap)
    values = _holding_values(row)
    has_isbn = bool(row["isbn"] or (book is not None and book.isbn))
    flags = file_flags + acquisition_flags(
        values["acquisition_type"], has_isbn, values["purchase_price"] is not None
    )
    return RowPlan(Outcome.CREATE, flags, values, book)


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    outcomes = {outcome.value: 0 for outcome in Outcome}
    flags: dict[str, int] = {}
    for row in rows:
        outcomes[row["outcome"]] += 1
        for flag in row["flags"]:
            flags[flag] = flags.get(flag, 0) + 1
    return {"total": len(rows), **outcomes, "flags": flags}


def _record_plans(rows: list[dict[str, Any]], plans: list[RowPlan]) -> list[dict[str, Any]]:
    return [
        {**row, "outcome": plan.outcome.value, "flags": plan.flags}
        for row, plan in zip(rows, plans, strict=True)
    ]


async def lock_library(session: AsyncSession, library_id: int) -> None:
    """기관 행을 잠가 같은 기관의 적용·미리 보기 삭제·등록 후보 바꾸기가 겹치지 않게 한다."""
    await session.execute(select(Library.id).where(Library.id == library_id).with_for_update())


async def create_preview(
    session: AsyncSession,
    library_id: int,
    staff_id: int,
    filename: str,
    content: bytes,
    column_overrides: dict[str, str] | None = None,
) -> HoldingImport:
    """파일을 해석해 미리 보기를 저장한다. 소장 도서는 바꾸지 않는다."""
    try:
        table = read_table(filename, content)
        match = find_header(table, column_overrides)
    except ImportFileError as exc:
        raise InvalidRequestError(exc.message, **exc.extra) from exc

    rows = [row.to_dict() for row in parse_rows(table, match)]
    snap = await _snapshot(session, library_id, rows)
    plans = [_plan_row(row, snap) for row in rows]
    rows = _record_plans(rows, plans)

    record = HoldingImport(
        library_id=library_id,
        staff_user_id=staff_id,
        filename=filename[:300],
        column_mapping=match.mapping,
        rows=rows,
        summary=_summarize(rows),
    )
    session.add(record)
    await session.commit()
    await session.refresh(record)
    return record


def _new_book(library_id: int, row: dict[str, Any], snap: Snapshot) -> LibraryBook:
    """기관 도서만 만든다. 파일 값은 공식 서지에 쓰지 않고, 같은 ISBN이 있으면 연결한다."""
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
    """이미 있는 값은 파일 값으로 덮어쓰지 않고 빈 필드만 채운다."""
    if book.publisher is None:
        book.publisher = row["publisher"]
    if book.kdc is None:
        book.kdc = row["kdc"]
    if book.published_date is None and row["published_date"]:
        book.published_date = date.fromisoformat(row["published_date"])


def _apply_row(
    session: AsyncSession, library_id: int, row: dict[str, Any], plan: RowPlan, snap: Snapshot
) -> LibraryBook:
    """새로 등록하는 행 하나: 기관 도서를 찾거나 만들고 새 사본을 더한다."""
    book = plan.book or _find_book(row, snap)
    if book is None:
        book = _new_book(library_id, row, snap)
    _fill_book(book, row)

    holding = Holding(library_id=library_id, accession_number=row["accession_number"])
    session.add(holding)
    snap.holdings[row["accession_number"]] = holding
    holding.library_book = book
    for name, value in plan.values.items():
        setattr(holding, name, value)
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


async def register_rows(
    session: AsyncSession, library_id: int, rows: list[dict[str, Any]]
) -> list[RowPlan]:
    """행을 지금 소장 도서와 비교해 새 등록번호의 행만 기관 도서와 사본으로 만든다.

    파일 등록의 적용과 등록 후보의 등록이 함께 쓴다. 부르는 쪽이 기관 행을 잠그고
    (`lock_library`) 커밋한다. 겹치면 IntegrityError다.
    """
    snap = await _snapshot(session, library_id, rows)
    plans = [_plan_row(row, snap) for row in rows]
    applied = [
        (_apply_row(session, library_id, row, plan, snap), row)
        for row, plan in zip(rows, plans, strict=True)
        if plan.outcome == Outcome.CREATE
    ]
    await _notify(session, snap, applied)
    return plans


async def apply_import(session: AsyncSession, library_id: int, import_id: int) -> HoldingImport:
    """저장된 행을 지금 소장 도서와 다시 비교해 새로 등록할 행만 한 트랜잭션으로 등록한다."""
    await lock_library(session, library_id)
    record = await get_owned(session, HoldingImport, library_id, import_id, label=LABEL)
    await session.refresh(record)  # 기관 행을 잠근 뒤의 상태로 판단한다
    if record.status == ImportStatus.APPLIED:
        raise ConflictError("이미 등록한 파일이에요.")

    try:
        plans = await register_rows(session, library_id, record.rows)
        rows = _record_plans(record.rows, plans)
        record.rows = rows
        record.summary = _summarize(rows)
        record.status = ImportStatus.APPLIED
        record.applied_at = clock.now()
        await session.commit()
    except IntegrityError as exc:
        # 같은 기관의 한 권 등록이 같은 등록번호나 같은 ISBN의 도서를 먼저 만든 경우다.
        await session.rollback()
        raise ConflictError(OVERLAPPED) from exc
    await session.refresh(record)
    return record


async def delete_preview(session: AsyncSession, library_id: int, import_id: int) -> None:
    """적용 전 기록을 지운다. 미리 보기는 소장 도서를 바꾸지 않았다. 적용한 기록은 이력으로 둔다."""
    await lock_library(session, library_id)  # 적용과 겹치지 않게 한다
    record = await get_owned(session, HoldingImport, library_id, import_id, label=LABEL)
    await session.refresh(record)  # 기관 행을 잠근 뒤의 상태로 판단한다
    if record.status == ImportStatus.APPLIED:
        raise ConflictError("등록한 파일 기록은 삭제할 수 없어요.")
    await session.delete(record)
    await session.commit()


async def get_import(session: AsyncSession, library_id: int, import_id: int) -> HoldingImport:
    return await get_owned(session, HoldingImport, library_id, import_id, label=LABEL)


async def list_imports(
    session: AsyncSession, library_id: int, *, limit: int, offset: int
) -> tuple[list[HoldingImport], int]:
    where = HoldingImport.library_id == library_id
    total = await session.scalar(select(func.count()).select_from(HoldingImport).where(where))
    rows = await session.scalars(
        select(HoldingImport)
        .where(where)
        .order_by(HoldingImport.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows), total or 0


async def list_rows(
    session: AsyncSession,
    library_id: int,
    import_id: int,
    *,
    limit: int,
    offset: int,
    outcome: Outcome | None = None,
    flag: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    record = await get_import(session, library_id, import_id)
    rows = [
        row
        for row in record.rows
        if (outcome is None or row["outcome"] == outcome) and (flag is None or flag in row["flags"])
    ]
    return rows[offset : offset + limit], len(rows)
