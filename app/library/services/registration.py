"""등록 후보 service: 모으기, 정보 확인, 고르기, 소장 도서로 등록.

요구사항은 catalog/registration-candidates 스펙. 외부 API를 부르는 함수는 `look_up` 하나다.
묶음(확인 전·등록할 수 있음·확인이 필요함)과 이유는 저장하지 않고 읽을 때 SQL로 계산한다.
같은 등록번호의 사본이 생기면 바로 바뀌어야 해서다. 등록번호가 빈 후보가 받을 번호도 저장하지 않고
`_expected_numbers`가 계산하며, 화면에 보이는 번호와 등록하는 번호가 이 함수 하나에서 나온다.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CHAR,
    ColumnElement,
    Numeric,
    and_,
    case,
    cast,
    delete,
    exists,
    func,
    or_,
    select,
    union_all,
    update,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.book_finder import (
    FIRST_SOURCE,
    BookFinder,
    FinderRun,
    FoundBook,
    same_book_title,
)
from app.central.external.http import SourceStopped, StopReason
from app.central.external.values import MAX_PRICE
from app.central.official_books import create_official, find_official
from app.core import clock
from app.core.errors import ConflictError, InvalidRequestError, UnavailableError
from app.core.tenancy import get_owned
from app.core.text import add_to_number, clean_spaces
from app.library.hooks import notify_official_changed
from app.library.importing.columns import find_header
from app.library.importing.errors import ImportFileError
from app.library.importing.reader import read_table
from app.library.importing.rows import DUPLICATE_IN_FILE, ParsedRow, parse_rows
from app.library.models.catalog import (
    AcquisitionType,
    Holding,
    HoldingSource,
    HoldingStatus,
    LibraryBook,
)
from app.library.models.registration import CandidateOrigin, LookupStatus, RegistrationCandidate
from app.library.services.book_registration import OVERLAPPED, lock_library, register_rows
from app.library.services.library_books import connect_official

LABEL = "등록할 책"
FIRST_NUMBER = "B00001"  # 끝이 숫자인 등록번호가 하나도 없는 기관의 처음 번호
NUMBER_MAX_LENGTH = 50  # holdings.accession_number 길이
LOOKUP_BATCH = 10  # 요청 하나에 확인하는 권수. 화면이 이어서 부른다
NO_KEYS = "도서 정보를 확인할 준비가 되지 않았어요. 서버 관리자에게 알려 주세요."
# 바꾸면 찾은 정보가 더는 맞지 않는 입력 값
LOOKUP_FIELDS = ("title", "author", "isbn")

C = RegistrationCandidate


class CandidateGroup(StrEnum):
    WAITING = "waiting"  # 확인 전
    READY = "ready"  # 등록할 수 있음
    REVIEW = "review"  # 확인이 필요함


class Reason(StrEnum):
    """확인이 필요한 까닭."""

    SEVERAL_BOOKS = "several_books"
    TITLE_MISMATCH = "title_mismatch"
    NOT_FOUND = "not_found"
    UNAVAILABLE = "unavailable"
    NO_TITLE = "no_title"
    NO_AUTHOR = "no_author"
    ACCESSION_NUMBER_TAKEN = "accession_number_taken"
    NO_PRICE = "no_price"


_taken = exists().where(
    Holding.library_id == C.library_id, Holding.accession_number == C.accession_number
)
# 이유마다의 SQL 조건. 묶음도 이것으로 정해 이유와 묶음이 어긋나지 않는다
REASON_CONDITIONS: dict[Reason, ColumnElement[bool]] = {
    # 고를 책은 제목으로 찾았거나(ISBN 없음) ISBN으로 찾은 책의 제목이 달랐을 때만 생긴다
    Reason.SEVERAL_BOOKS: and_(C.lookup_status == LookupStatus.CHOOSE, C.isbn.is_(None)),
    Reason.TITLE_MISMATCH: and_(C.lookup_status == LookupStatus.CHOOSE, C.isbn.is_not(None)),
    Reason.NOT_FOUND: C.lookup_status == LookupStatus.NOT_FOUND,
    Reason.UNAVAILABLE: C.lookup_status == LookupStatus.UNAVAILABLE,
    Reason.NO_TITLE: and_(C.title.is_(None), C.found.is_(None)),
    Reason.NO_AUTHOR: and_(C.author.is_(None), C.found.is_(None)),
    Reason.ACCESSION_NUMBER_TAKEN: _taken,
    # 한 권으로 더한 책의 사본은 구입가가 필수다(`holdings`의 제약). 파일로 더한 책은 비어도 된다
    Reason.NO_PRICE: and_(
        C.origin == CandidateOrigin.MANUAL,
        func.coalesce(C.acquisition_type == AcquisitionType.PURCHASED, False),
        C.price.is_(None),
    ),
}
_group = case(
    (C.lookup_status == LookupStatus.WAITING, CandidateGroup.WAITING.value),
    (or_(*REASON_CONDITIONS.values()), CandidateGroup.REVIEW.value),
    else_=CandidateGroup.READY.value,
)


# 등록하면 사본이 더해질 이미 있는 책. 등록의 도서 찾기(`book_registration._find_book`)와 같은
# 규칙이고, 확인을 마쳐 어느 책인지 정해진 후보만 본다
_isbn = cast(func.coalesce(C.found["isbn"].astext, C.isbn), CHAR(13))
_settled = and_(
    LibraryBook.library_id == C.library_id,
    C.lookup_status.in_((LookupStatus.FOUND, LookupStatus.INPUT_ONLY)),
)
_held_by_isbn = and_(_settled, LibraryBook.isbn == _isbn)


def _spaces_cleaned(column) -> ColumnElement[str]:  # noqa: ANN001
    return func.btrim(func.regexp_replace(column, r"\s+", " ", "g"))


_held_by_title = and_(
    _settled,
    _isbn.is_(None),
    LibraryBook.isbn.is_(None),
    _spaces_cleaned(LibraryBook.title) == C.title,
    _spaces_cleaned(LibraryBook.author) == C.author,
)


@dataclass(frozen=True)
class HeldBook:
    library_book_id: int
    title: str
    author: str
    publisher: str | None
    copies: int  # 제적을 뺀 지금 권수


@dataclass(frozen=True)
class CandidateView:
    candidate: RegistrationCandidate
    group: CandidateGroup
    reasons: list[Reason]
    expected_number: str | None  # 등록번호가 비었을 때 등록하면 받을 번호. 여러 권이면 첫 번호
    held: HeldBook | None  # 이미 있는 책이면 그 책


async def _expected_numbers(
    session: AsyncSession, library_id: int, candidate_ids: list[int]
) -> dict[int, str]:
    """등록번호가 빈 후보가 등록하면 받을 번호.

    그 기관의 사본과 후보에 적힌 번호 중 끝 숫자의 값이 가장 큰 것의 다음부터 매기므로 이미 있는
    번호와 겹칠 수 없다. 등록은 `ready`만 하므로 `ready`가 먼저 받는다. 여러 권이면 첫 번호이고 그
    다음 후보는 권수만큼 뒤의 번호를 받는다.
    """
    if not candidate_ids:
        return {}
    numbers = union_all(
        select(Holding.accession_number.label("number")).where(Holding.library_id == library_id),
        select(C.accession_number).where(
            C.library_id == library_id, C.accession_number.is_not(None)
        ),
    ).subquery()
    trailing = func.substring(numbers.c.number, r"([0-9]+)$")
    largest = await session.scalar(
        select(numbers.c.number)
        .where(trailing.is_not(None))
        .order_by(trailing.cast(Numeric).desc(), numbers.c.number)
        .limit(1)
    )
    order = ((_group != CandidateGroup.READY.value), C.id)
    place = func.sum(C.copies).over(order_by=order) - C.copies + 1
    ranked = (
        select(C.id, place.label("place"))
        .where(C.library_id == library_id, C.accession_number.is_(None))
        .subquery()
    )
    rows = await session.execute(select(ranked).where(ranked.c.id.in_(candidate_ids)))
    return {
        candidate_id: add_to_number(largest, place)
        if largest is not None
        else add_to_number(FIRST_NUMBER, place - 1)
        for candidate_id, place in rows.all()
    }


async def _held_books(
    session: AsyncSession, library_id: int, candidate_ids: list[int]
) -> dict[int, HeldBook]:
    if not candidate_ids:
        return {}
    books: dict[int, LibraryBook] = {}
    for same_book in (_held_by_isbn, _held_by_title):
        rows = await session.execute(
            select(C.id, LibraryBook)
            .join(LibraryBook, same_book)
            .where(C.library_id == library_id, C.id.in_(candidate_ids))
            .order_by(LibraryBook.id)
        )
        books |= {candidate_id: book for candidate_id, book in rows.all()}
    counted = await session.execute(
        select(Holding.library_book_id, func.count())
        .where(
            Holding.library_id == library_id,
            Holding.library_book_id.in_({book.id for book in books.values()}),
            Holding.status != HoldingStatus.WITHDRAWN,
        )
        .group_by(Holding.library_book_id)
    )
    copies = {book_id: count for book_id, count in counted.all()}
    return {
        candidate_id: HeldBook(
            library_book_id=book.id,
            title=book.shown("title"),
            author=book.shown("author"),
            publisher=book.shown("publisher"),
            copies=copies.get(book.id, 0),
        )
        for candidate_id, book in books.items()
    }


async def count_ready_copies(session: AsyncSession, library_id: int) -> tuple[int, int]:
    """(등록하면 늘어날 사본, 그중 이미 있는 책의 사본)."""
    held = or_(exists().where(_held_by_isbn), exists().where(_held_by_title))
    row = await session.execute(
        select(
            func.coalesce(func.sum(C.copies), 0),
            func.coalesce(func.sum(C.copies).filter(held), 0),
        ).where(C.library_id == library_id, _group == CandidateGroup.READY.value)
    )
    total, of_held = row.one()
    return total, of_held


async def _read(
    session: AsyncSession,
    library_id: int,
    query,  # noqa: ANN001 - Select
) -> list[CandidateView]:
    rows = await session.execute(
        query.add_columns(_group, *REASON_CONDITIONS.values()).execution_options(
            populate_existing=True
        )
    )
    found = rows.all()
    expected = await _expected_numbers(
        session, library_id, [row[0].id for row in found if row[0].accession_number is None]
    )
    held = await _held_books(session, library_id, [row[0].id for row in found])
    views = []
    for candidate, group, *flags in found:
        reasons = [r for r, on in zip(REASON_CONDITIONS, flags, strict=True) if on]
        shown = reasons if group == CandidateGroup.REVIEW else []
        views.append(
            CandidateView(
                candidate,
                CandidateGroup(group),
                shown,
                expected.get(candidate.id),
                held.get(candidate.id),
            )
        )
    return views


async def _view(session: AsyncSession, library_id: int, candidate_id: int) -> CandidateView:
    await get_owned(session, C, library_id, candidate_id, label=LABEL)
    query = select(C).where(C.library_id == library_id, C.id == candidate_id)
    return (await _read(session, library_id, query))[0]


async def list_candidates(
    session: AsyncSession,
    library_id: int,
    *,
    limit: int,
    offset: int,
    group: CandidateGroup | None = None,
) -> tuple[list[CandidateView], int, dict[str, int]]:
    """먼저 더한 것부터. (쪽의 후보, 그 묶음의 전체 수, 묶음마다의 수)."""
    grouped = select(_group.label("group_name")).where(C.library_id == library_id).subquery()
    counted = await session.execute(
        select(grouped.c.group_name, func.count()).group_by(grouped.c.group_name)
    )
    counts = {name: count for name, count in counted.all()}
    query = select(C).where(C.library_id == library_id)
    if group is not None:
        query = query.where(_group == group.value)
    views = await _read(session, library_id, query.order_by(C.id).limit(limit).offset(offset))
    total = sum(counts.values()) if group is None else counts.get(group.value, 0)
    return views, total, counts


# --- 더하기, 고치기, 지우기 ---


def clean_description(value: str | None) -> str | None:
    """소개는 줄바꿈이 뜻이 있어 앞뒤 공백만 빼고 줄바꿈 글자를 맞춘다. 빈 값은 None."""
    return (value or "").replace("\r\n", "\n").replace("\r", "\n").strip() or None


def _edited_description(candidate: RegistrationCandidate) -> str | None:
    """관리자가 고친 소개. 찾은 소개와 같으면 고친 것이 아니다."""
    found = clean_description(candidate.found["description"]) if candidate.found else None
    return candidate.description if candidate.description != found else None


def _settle_acquisition(candidate: RegistrationCandidate) -> None:
    """파일 읽기와 같은 규칙: 기증처만 있으면 기증이고, 매입에는 기증처를 두지 않는다."""
    if candidate.acquisition_type is None and candidate.donor is not None:
        candidate.acquisition_type = AcquisitionType.DONATED
    if candidate.acquisition_type == AcquisitionType.PURCHASED:
        candidate.donor = None


async def _ensure_accession_free(
    session: AsyncSession, library_id: int, number: str | None, *, except_id: int | None = None
) -> None:
    if number is None:
        return
    query = select(C.id).where(C.library_id == library_id, C.accession_number == number)
    if except_id is not None:
        query = query.where(C.id != except_id)
    if await session.scalar(query) is not None:
        raise ConflictError(f"등록할 책 중에 같은 등록번호가 있어요: {number}")


def _check_copies(copies: int, number: str | None) -> None:
    if copies > 1 and number is not None:
        raise InvalidRequestError("2권 이상이면 등록번호를 비워 주세요. 등록할 때 차례로 매겨요.")


async def _use_held(
    session: AsyncSession, library_id: int, candidates: Sequence[RegistrationCandidate]
) -> None:
    """이미 있는 책은 외부에서 확인하지 않고 기존 도서 정보로 정한다.

    ISBN이 같으면 그 책이고(적은 도서명이 다르면 잘못 적은 ISBN일 수 있어 확인에 맡긴다), ISBN이
    비었으면 도서명·저자가 같은 책이 하나뿐일 때 그 책이다. 공식 서지가 없는 책은 `found`를 만들 수
    없어 입력한 정보로 정하고, 빈 도서명·저자를 기존 값으로 채운다.
    """
    isbns = {c.isbn for c in candidates if c.isbn}
    titles = {c.title for c in candidates if not c.isbn and c.title and c.author}
    rows = await session.scalars(
        select(LibraryBook).where(
            LibraryBook.library_id == library_id,
            or_(LibraryBook.isbn.in_(isbns), _spaces_cleaned(LibraryBook.title).in_(titles)),
        )
    )
    by_isbn: dict[str, LibraryBook] = {}
    by_title: dict[tuple[str, str], list[LibraryBook]] = defaultdict(list)
    for book in rows:
        if book.isbn:
            by_isbn[book.isbn] = book
        by_title[clean_spaces(book.title), clean_spaces(book.author)].append(book)

    for candidate in candidates:
        if candidate.isbn:
            book = by_isbn.get(candidate.isbn)
            if book is None or (
                candidate.title and not same_book_title(candidate.title, book.shown("title"))
            ):
                continue
        else:
            same = by_title.get((candidate.title or "", candidate.author or ""), [])
            if len(same) != 1:
                continue
            book = same[0]
        candidate.isbn = book.isbn
        if book.book is not None:
            candidate.lookup_status = LookupStatus.FOUND
            candidate.found = FoundBook.from_official(book.book).to_json()
        else:
            candidate.lookup_status = LookupStatus.INPUT_ONLY
            candidate.title = candidate.title or book.title
            candidate.author = candidate.author or book.author


async def add_candidate(
    session: AsyncSession, library_id: int, values: dict[str, Any]
) -> CandidateView:
    _check_copies(values.get("copies", 1), values.get("accession_number"))
    await lock_library(session, library_id)
    await _ensure_accession_free(session, library_id, values.get("accession_number"))
    candidate = C(library_id=library_id, origin=CandidateOrigin.MANUAL, **values)
    _settle_acquisition(candidate)
    await _use_held(session, library_id, [candidate])
    session.add(candidate)
    await session.commit()
    return await _view(session, library_id, candidate.id)


@dataclass
class FileResult:
    added: int = 0
    owned: int = 0
    duplicated: int = 0
    unreadable: int = 0


def _from_row(library_id: int, row: ParsedRow) -> RegistrationCandidate:
    def fitting(value: str | None, limit: int = 50) -> str | None:
        return value if value is None or len(value) <= limit else None

    candidate = C(
        library_id=library_id,
        origin=CandidateOrigin.FILE,
        accession_number=row.accession_number,
        title=row.title,
        author=row.author,
        isbn=row.isbn,
        publisher=row.publisher,
        published_date=date.fromisoformat(row.published_date) if row.published_date else None,
        kdc=row.kdc,
        call_number=row.call_number,
        shelf_location=row.shelf_location,
        separate_mark=fitting(row.separate_mark),
        addition_code=fitting(row.addition_code),
        acquisition_type=AcquisitionType(row.acquisition) if row.acquisition else None,
        price=row.price if row.price is not None and row.price <= MAX_PRICE else None,
        donor=row.donor,
    )
    _settle_acquisition(candidate)
    return candidate


async def add_file(
    session: AsyncSession, library_id: int, filename: str, content: bytes
) -> FileResult:
    """파일의 행을 후보로 더한다. 이미 소장했거나 겹친 등록번호와 읽지 못한 행은 수만 센다."""
    try:
        table = read_table(filename, content)
        match = find_header(table)
    except ImportFileError as exc:
        raise InvalidRequestError(exc.message, **exc.extra) from exc

    await lock_library(session, library_id)
    held = set(
        await session.scalars(
            select(Holding.accession_number).where(Holding.library_id == library_id)
        )
    )
    waiting = set(
        await session.scalars(
            select(C.accession_number).where(
                C.library_id == library_id, C.accession_number.is_not(None)
            )
        )
    )
    result = FileResult()
    added = []
    for row in parse_rows(table, match):
        if row.skip_reason is not None:
            if row.skip_reason.startswith(DUPLICATE_IN_FILE):
                result.duplicated += 1
            else:
                result.unreadable += 1
        elif row.accession_number in held:
            result.owned += 1
        elif row.accession_number in waiting:
            result.duplicated += 1
        else:
            added.append(_from_row(library_id, row))
    result.added = len(added)
    await _use_held(session, library_id, added)
    session.add_all(added)
    await session.commit()
    return result


def _reset_lookup(candidate: RegistrationCandidate) -> None:
    candidate.lookup_status = LookupStatus.WAITING
    candidate.found = None
    candidate.choices = None
    candidate.checked_at = None


async def _owned_for_change(
    session: AsyncSession, library_id: int, candidate_id: int
) -> RegistrationCandidate:
    """기관 행을 잠근 뒤의 값으로 읽는다(등록, 다른 고치기와 겹치지 않게)."""
    await lock_library(session, library_id)
    candidate = await get_owned(session, C, library_id, candidate_id, label=LABEL)
    await session.refresh(candidate, with_for_update=True)  # 정보 확인의 저장과 겹치지 않게
    return candidate


async def update_candidate(
    session: AsyncSession, library_id: int, candidate_id: int, changes: dict[str, Any]
) -> CandidateView:
    """입력 값을 고친다. 도서명·저자·ISBN이 바뀌면 찾은 정보를 지우고 확인 전으로 돌린다.

    찾은 정보를 지울 때는 그것을 보고 고친 소개도 지운다. 함께 보낸 소개는 새로 적은 것이라 남는다.
    """
    candidate = await _owned_for_change(session, library_id, candidate_id)
    merged = {name: changes.get(name, getattr(candidate, name)) for name in LOOKUP_FIELDS}
    if merged["title"] is None and merged["isbn"] is None:
        raise InvalidRequestError("도서명이나 ISBN을 넣어 주세요.")
    await _ensure_accession_free(
        session, library_id, changes.get("accession_number"), except_id=candidate_id
    )
    _check_copies(
        changes.get("copies", candidate.copies),
        changes.get("accession_number", candidate.accession_number),
    )
    changed_book = any(merged[name] != getattr(candidate, name) for name in LOOKUP_FIELDS)
    if changed_book:
        if candidate.found is not None:
            candidate.description = None
        _reset_lookup(candidate)
    for name, value in changes.items():
        setattr(candidate, name, value)
    if changed_book:
        await _use_held(session, library_id, [candidate])
    candidate.description = _edited_description(candidate)
    _settle_acquisition(candidate)
    await session.commit()
    return await _view(session, library_id, candidate_id)


async def delete_candidate(session: AsyncSession, library_id: int, candidate_id: int) -> None:
    await session.delete(await _owned_for_change(session, library_id, candidate_id))
    await session.commit()


async def delete_all(session: AsyncSession, library_id: int) -> None:
    await lock_library(session, library_id)
    await session.execute(delete(C).where(C.library_id == library_id))
    await session.commit()


async def retry_candidate(
    session: AsyncSession, library_id: int, candidate_id: int
) -> CandidateView:
    """지금 확인할 수 없던 후보를 확인 전으로 되돌린다. 외부는 부르지 않는다."""
    candidate = await _owned_for_change(session, library_id, candidate_id)
    if candidate.lookup_status != LookupStatus.UNAVAILABLE:
        raise ConflictError("다시 확인할 수 있는 책이 아니에요.")
    _reset_lookup(candidate)
    await session.commit()
    return await _view(session, library_id, candidate_id)


# 입력한 정보만 쓰기로 정할 수 있는 상태. 외부 출처가 멈춰도 등록할 수 있게 확인 전도 받는다
_CHOOSABLE = (
    LookupStatus.WAITING,
    LookupStatus.CHOOSE,
    LookupStatus.NOT_FOUND,
    LookupStatus.UNAVAILABLE,
)


async def choose(
    session: AsyncSession,
    library_id: int,
    candidate_id: int,
    isbn: str | None,
    changes: dict[str, Any] | None = None,
) -> CandidateView:
    """고를 책 중 하나로 정하거나, isbn이 None이면 입력한 정보만 쓰기로 정한다.

    `changes`는 고르면서 고친 입력 값이다. 관리자가 책을 정한 것이라 도서명·저자가 바뀌어도
    확인 전으로 돌리지 않는다.
    """
    changes = dict(changes or {})
    candidate = await _owned_for_change(session, library_id, candidate_id)
    choices = candidate.choices or []
    if isbn is not None:
        changes.pop("isbn", None)  # 책은 고른 ISBN이 정한다
    title, author = (changes.get(name, getattr(candidate, name)) for name in ("title", "author"))
    if isbn is not None and isbn not in {choice["isbn"] for choice in choices}:
        raise InvalidRequestError("고를 수 있는 책이 아니에요.")
    if isbn is None and candidate.lookup_status not in _CHOOSABLE:
        raise ConflictError("이미 정해진 책이에요.")
    if isbn is None and (title is None or author is None):
        raise InvalidRequestError("도서명과 저자를 먼저 넣어 주세요.")
    if title is None and changes.get("isbn", candidate.isbn) is None:
        raise InvalidRequestError("도서명이나 ISBN을 넣어 주세요.")
    _check_copies(
        changes.get("copies", candidate.copies),
        changes.get("accession_number", candidate.accession_number),
    )
    await _ensure_accession_free(
        session, library_id, changes.get("accession_number"), except_id=candidate_id
    )

    for name, value in changes.items():
        setattr(candidate, name, value)
    _settle_acquisition(candidate)
    if isbn is not None:
        candidate.lookup_status = LookupStatus.FOUND
        candidate.found = next(choice for choice in choices if choice["isbn"] == isbn)
        candidate.description = _edited_description(candidate)
    else:
        if choices and "isbn" not in changes:
            # 그 ISBN의 책이 아니라고 정한 것이다. 남겨 두면 다른 책의 공식 서지에 연결된다
            candidate.isbn = None
        candidate.lookup_status = LookupStatus.INPUT_ONLY
    candidate.choices = None
    await session.commit()
    return await _view(session, library_id, candidate_id)


# --- 정보 확인 ---


@dataclass
class LookupSummary:
    processed: int = 0
    remaining: int = 0
    stopped_source: str | None = None
    stopped_reason: StopReason | None = None


@dataclass(frozen=True)
class _Input:
    """조회에 쓴 입력 값. 저장할 때 그대로인지 본다."""

    id: int
    title: str | None
    author: str | None
    isbn: str | None


def _waiting(library_id: int) -> tuple[ColumnElement[bool], ...]:
    return C.library_id == library_id, C.lookup_status == LookupStatus.WAITING


async def _next_inputs(session: AsyncSession, library_id: int) -> list[_Input]:
    rows = await session.execute(
        select(C.id, C.title, C.author, C.isbn)
        .where(*_waiting(library_id))
        .order_by(C.id)
        .limit(LOOKUP_BATCH)
    )
    return [_Input(*row) for row in rows.all()]


async def _known_book(session: AsyncSession, library_id: int, isbn: str) -> FoundBook | None:
    """외부를 부르지 않아도 되는 책: 이미 있는 공식 서지, 그 기관의 다른 후보가 찾아 둔 값."""
    official = await find_official(session, isbn)
    if official is not None:
        return FoundBook.from_official(official)
    found = await session.scalar(
        select(C.found)
        .where(C.library_id == library_id, C.found["isbn"].astext == isbn)
        .order_by(C.id)
        .limit(1)
    )
    return FoundBook.from_json(found) if found else None


def _decided(book: FoundBook) -> dict[str, Any]:
    return {"lookup_status": LookupStatus.FOUND, "found": book.to_json()}


def _to_choose(books: tuple[FoundBook, ...]) -> dict[str, Any]:
    return {"lookup_status": LookupStatus.CHOOSE, "choices": [book.to_json() for book in books]}


async def _look_up_one(
    session: AsyncSession, library_id: int, run: FinderRun, item: _Input
) -> dict[str, Any]:
    """후보 하나의 확인 결과(바꿀 열). 외부 호출 전에 트랜잭션을 끝낸다."""
    nothing = {"lookup_status": LookupStatus.NOT_FOUND}
    if item.isbn is not None:
        book = await _known_book(session, library_id, item.isbn)
        await session.commit()
        if book is None:
            book = await run.by_isbn(item.isbn)
        if book is None:
            return nothing
        if item.title is not None and not same_book_title(item.title, book.values.title):
            return _to_choose((book,))
        return _decided(book)

    await session.commit()
    assert item.title is not None  # ISBN이 없으면 도서명이 있다(DB 제약)
    result = await run.by_title(item.title, item.author)
    if result.book is not None:
        return _decided(result.book)
    return _to_choose(result.choices) if result.choices else nothing


async def _save_result(
    session: AsyncSession, library_id: int, item: _Input, values: dict[str, Any]
) -> bool:
    """조회하는 동안 지워졌거나 도서명·저자·ISBN이 바뀐 후보에는 쓰지 않는다."""
    result = await session.execute(
        update(C)
        .where(
            *_waiting(library_id),
            C.id == item.id,
            *(getattr(C, name).is_not_distinct_from(getattr(item, name)) for name in LOOKUP_FIELDS),
        )
        .values(**values, checked_at=clock.now())
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return result.rowcount == 1


async def look_up(
    session: AsyncSession, library_id: int, finder: BookFinder | None
) -> LookupSummary:
    """그 기관의 확인 전 후보를 10권까지 확인한다. 책마다 커밋해 멈춰도 끝난 결과가 남는다.

    첫 출처(YES24)가 멈추면 확인을 멈추고 후보는 확인 전으로 둔다. 뒤 출처가 멈추면 그 출처까지
    가야 하는 후보만 확인할 수 없음으로 두고 계속한다.
    """
    if finder is None:
        raise UnavailableError(NO_KEYS)
    summary = LookupSummary()
    await session.commit()  # 줄을 서는 동안 트랜잭션을 잡지 않는다
    async with finder.lock:
        run = finder.run()
        for item in await _next_inputs(session, library_id):
            try:
                values = await _look_up_one(session, library_id, run, item)
            except SourceStopped as exc:
                if exc.source == FIRST_SOURCE:
                    summary.stopped_source = exc.source
                    summary.stopped_reason = exc.reason
                    break
                values = {"lookup_status": LookupStatus.UNAVAILABLE}
            summary.processed += await _save_result(session, library_id, item, values)
    remaining = select(func.count()).select_from(C).where(*_waiting(library_id))
    summary.remaining = await session.scalar(remaining) or 0
    return summary


# --- 등록 ---


def _register_row(
    candidate: RegistrationCandidate, found: FoundBook | None, number: str
) -> dict[str, Any]:
    """`register_rows`의 행. 입력한 도서명·저자를 쓰고 비어 있으면 찾은 값을 쓴다."""
    published = candidate.published_date
    source = (
        HoldingSource.IMPORTED if candidate.origin == CandidateOrigin.FILE else HoldingSource.MANUAL
    )
    return {
        "accession_number": number,
        "title": candidate.title or (found.values.title if found else None),
        "author": candidate.author or (found.values.author if found else None),
        "isbn": found.isbn if found else candidate.isbn,
        "publisher": candidate.publisher,
        "published_date": published.isoformat() if published else None,
        "call_number": candidate.call_number,
        "shelf_location": candidate.shelf_location,
        "kdc": candidate.kdc,
        "acquisition": candidate.acquisition_type,
        "price": candidate.price,
        "donor": candidate.donor,
        "description": _edited_description(candidate),
        "separate_mark": candidate.separate_mark,
        "addition_code": candidate.addition_code,
        "source": source,
    }


def _numbers(candidate: RegistrationCandidate, expected: dict[int, str]) -> list[str]:
    """후보의 사본이 받을 등록번호. 여러 권이면 등록번호가 비어 있다(DB 제약)."""
    if candidate.accession_number is not None:
        return [candidate.accession_number]
    return [add_to_number(expected[candidate.id], step) for step in range(candidate.copies)]


async def _create_officials(
    session: AsyncSession, library_id: int, books: dict[str, FoundBook]
) -> None:
    """찾은 값으로 공식 서지를 만들고, 이미 소장했는데 연결되지 않은 기관 도서를 연결한다."""
    for isbn in sorted(books):  # 여러 기관이 함께 만들 때 잠그는 순서를 맞춘다
        book = await find_official(session, isbn)
        if book is None:
            book = await create_official(session, isbn, books[isbn].values)
        unlinked = await session.scalar(
            select(LibraryBook).where(
                LibraryBook.library_id == library_id,
                LibraryBook.isbn == isbn,
                LibraryBook.book_id.is_(None),
            )
        )
        if unlinked is not None:
            connect_official(unlinked, book)
            await session.flush()
            await notify_official_changed(session, unlinked)


async def register(session: AsyncSession, library_id: int) -> int:
    """등록할 수 있는 후보를 한 트랜잭션으로 모두 소장 도서로 만들고 지운다. 만든 사본의 수."""
    await lock_library(session, library_id)
    candidates = list(
        await session.scalars(
            select(C)
            .where(C.library_id == library_id, _group == CandidateGroup.READY.value)
            .order_by(C.id)
            .execution_options(populate_existing=True)
        )
    )
    if not candidates:
        await session.commit()
        return 0
    found = [FoundBook.from_json(c.found) if c.found else None for c in candidates]
    expected = await _expected_numbers(
        session, library_id, [c.id for c in candidates if c.accession_number is None]
    )
    copies = [
        (c, book, number)
        for c, book in zip(candidates, found, strict=True)
        for number in _numbers(c, expected)
    ]
    if any(len(number) > NUMBER_MAX_LENGTH for _, _, number in copies):
        await session.rollback()
        raise ConflictError("등록번호를 직접 넣어 주세요.")
    rows = [_register_row(c, book, number) for c, book, number in copies]
    try:
        books = {book.isbn: book for book in found if book is not None}
        await _create_officials(session, library_id, books)
        await register_rows(session, library_id, rows)
        await session.execute(
            delete(C).where(C.library_id == library_id, C.id.in_([c.id for c in candidates]))
        )
        await session.commit()
    except IntegrityError as exc:
        # 한 권 등록이 같은 등록번호나 같은 ISBN의 도서를 그사이 먼저 만들었다
        await session.rollback()
        raise ConflictError(OVERLAPPED) from exc
    return len(rows)
