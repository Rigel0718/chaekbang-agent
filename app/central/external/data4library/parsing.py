"""정보나루 응답 해석: 도서 상세는 Data4LibraryRecord로, 대출 신호는 ISBN 순위로 관대하게 읽는다."""

import html
import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.central.external.data4library.definitions import (
    ADDITION_SYMBOL_LENGTH,
    BOOK_FIELDS,
    CALL_NUMBER_BOOK_KEY,
    CALL_NUMBER_COPY_KEY,
    CALL_NUMBER_KEY,
    CALL_NUMBER_KEYS,
    CALL_NUMBER_MAX_LENGTH,
    CALL_NUMBER_PREFIX_KEY,
    CALL_NUMBERS_KEY,
    CO_LOANS_KEY,
    ITEM_DOC_KEY,
    ITEM_DOCS_KEY,
    ITEM_KEYS,
    LIBRARIES_KEY,
    LIBRARY_BOOK_COUNT_KEY,
    LIBRARY_CODE_KEY,
    LIBRARY_KEY,
    LIBRARY_NAME_KEY,
    LIST_ISBN_KEY,
    MANIA_KEY,
    POPULAR_DOC_KEY,
    POPULAR_DOCS_KEY,
    POPULAR_LOAN_COUNT_KEY,
    READER_KEY,
    SUBTITLE_MAX_LENGTH,
    TITLE_MAX_LENGTH,
    TOTAL_KEY,
    USAGE_BOOK_KEY,
    USAGE_LOAN_COUNT_KEY,
)
from app.central.external.values import clean, fit, parse_date
from app.core.isbn import InvalidIsbnError, isbn10_to_13, normalize_isbn
from app.core.text import kdc_key


@dataclass(frozen=True)
class Data4LibraryRecord:
    isbn13: str | None
    title: str | None  # 정리한 도서명(`split_title`, 숫자 권을 붙인다)
    subtitle: str | None
    author: str | None  # 원문 그대로(`지은이: A ;옮긴이: B`)
    publisher: str | None
    published_date: date | None  # 날짜까지 있을 때만. 해만 오면 None
    kdc: str | None
    category: str | None  # 분류명 원문(`문학 > 한국문학 > 소설`)
    addition_symbol: str | None  # 5자리 숫자일 때만
    volume: str | None
    description: str | None


# 도서명 뒤에 붙는 표시. ` :`·` - ` 뒤는 부제, ` =`·` /` 뒤는 대등 도서명이다(도서관 목록의 꼴)
_TITLE_PARTS = re.compile(r" (:|=|/|-(?= ))")
_PARALLEL = re.compile(r" [=/]")
_LEADING_QUALIFIER = re.compile(r"^\(([^()]+)\)\s*")  # 괄호 관제: `(어린이) 훈민정음`
_NUMBER = re.compile(r"\d+")


def split_title(bookname: str | None, volume: str | None = None) -> tuple[str | None, str | None]:
    """정보나루 도서명을 (도서명, 부제)로 정리한다(스펙 "정보나루 도서명 정리").

    - 첫 ` :`·` =`·` /`·` - ` 앞이 도서명이다. ` :`·` - ` 뒤는 부제이고, 부제 안의 대등 도서명은
      버린다. 앞에 공백이 없는 `:`에서는 나누지 않는다.
    - 도서명 앞의 괄호 관제는 괄호만 푼다.
    - 권이 숫자뿐이면 도서명 뒤에 붙인다. 같은 시리즈의 다른 권이 같은 도서명이 되지 않게 한다.
    """
    if bookname is None:
        return None, None
    match = _TITLE_PARTS.search(bookname)
    title, subtitle = bookname, None
    if match is not None:
        title = bookname[: match.start()]
        if match.group(1) in (":", "-"):
            rest = bookname[match.end() :]
            subtitle = clean(_PARALLEL.split(rest, maxsplit=1)[0])
    title = clean(_LEADING_QUALIFIER.sub(lambda m: f"{m.group(1)} ", title.strip()))
    if title and volume and _NUMBER.fullmatch(volume):
        title = f"{title} {volume}"
    return title, subtitle


def _text(book: dict[str, Any], name: str) -> str | None:
    field = BOOK_FIELDS[name]
    return fit(clean(book.get(field.key)), field.max_length)


def _addition_symbol(book: dict[str, Any]) -> str | None:
    code = _text(book, "addition_symbol")
    if code is None or len(code) != ADDITION_SYMBOL_LENGTH or not code.isascii():
        return None
    return code if code.isdigit() else None


def _description(book: dict[str, Any]) -> str | None:
    text = _text(book, "description")
    return clean(html.unescape(text)) if text else None


def parse_book(book: dict[str, Any]) -> Data4LibraryRecord:
    title, subtitle = split_title(_text(book, "bookname"), _text(book, "volume"))
    return Data4LibraryRecord(
        isbn13=_text(book, "isbn13"),
        title=fit(title, TITLE_MAX_LENGTH),
        subtitle=fit(subtitle, SUBTITLE_MAX_LENGTH),
        author=_text(book, "author"),
        publisher=_text(book, "publisher"),
        published_date=parse_date(book.get(BOOK_FIELDS["published_date"].key)),
        kdc=kdc_key(_text(book, "kdc")),
        category=_text(book, "category"),
        addition_symbol=_addition_symbol(book),
        volume=_text(book, "volume"),
        description=_description(book),
    )


# --- 대출 신호 (`add-loan-signals`) ---


@dataclass(frozen=True)
class UsageAnalysis:
    """도서별 이용 분석에서 읽은 ISBN 순위와 기준 책 대출 수. 다른 값은 읽지 않는다."""

    co_loans: tuple[str, ...]
    mania: tuple[str, ...]
    reader: tuple[str, ...]
    loan_count: int | None


@dataclass(frozen=True)
class PopularLoans:
    """인기대출도서의 순위 순서 ISBN과 대출 수(같은 순서)."""

    isbns: tuple[str, ...]
    loan_counts: tuple[int | None, ...]


def list_isbn(raw: Any) -> str | None:
    """목록 원소의 ISBN을 하이픈 없는 13자리로. 10자리는 13자리로 바꾼다. 정리할 수 없으면 None."""
    text = clean(raw) if isinstance(raw, str) else None
    if text is None:
        return None
    for convert in (normalize_isbn, isbn10_to_13):
        try:
            return convert(text)
        except InvalidIsbnError:
            continue
    return None


def _count(raw: Any) -> int | None:
    if isinstance(raw, int):
        return raw
    text = clean(raw) if isinstance(raw, str) else None
    return int(text) if text and text.isdigit() else None


def _entries(value: Any, item_key: str) -> list[dict[str, Any]]:
    """목록 꼴을 관대하게 푼다: `[{key: {...}}]`, `{key: [...]}`, `{key: {...}}`, `[{...}]`."""
    if isinstance(value, dict):
        value = value.get(item_key, value)
    items = value if isinstance(value, list) else [value]
    entries = []
    for item in items:
        inner = item.get(item_key, item) if isinstance(item, dict) else None
        if isinstance(inner, dict):
            entries.append(inner)
    return entries


def _ranked(entries: list[dict[str, Any]], count_key: str) -> tuple[list[str], list[int | None]]:
    isbns: list[str] = []
    counts: list[int | None] = []
    for entry in entries:
        isbn = list_isbn(entry.get(LIST_ISBN_KEY))
        if isbn is None or isbn in isbns:
            continue  # 정리할 수 없는 ISBN은 버리고, 같은 ISBN은 처음 순위만 둔다
        isbns.append(isbn)
        counts.append(_count(entry.get(count_key)))
    return isbns, counts


def parse_usage(data: dict[str, Any]) -> UsageAnalysis:
    def ranking(key: str) -> tuple[str, ...]:
        return tuple(_ranked(_entries(data.get(key), USAGE_BOOK_KEY), USAGE_LOAN_COUNT_KEY)[0])

    book = data.get(USAGE_BOOK_KEY)
    return UsageAnalysis(
        co_loans=ranking(CO_LOANS_KEY),
        mania=ranking(MANIA_KEY),
        reader=ranking(READER_KEY),
        loan_count=_count(book.get(USAGE_LOAN_COUNT_KEY)) if isinstance(book, dict) else None,
    )


def parse_popular(data: dict[str, Any]) -> PopularLoans:
    isbns, counts = _ranked(
        _entries(data.get(POPULAR_DOCS_KEY), POPULAR_DOC_KEY), POPULAR_LOAN_COUNT_KEY
    )
    return PopularLoans(tuple(isbns), tuple(counts))


# --- 벤치용 도서 (`add-bench-collection`) ---


@dataclass(frozen=True)
class LibraryRow:
    code: str
    name: str
    book_count: int | None  # 비었거나 숫자가 아니면 None


@dataclass(frozen=True)
class LibraryPage:
    total: int  # 외부가 알려 준 전체 도서관 수
    libraries: tuple[LibraryRow, ...]


@dataclass(frozen=True)
class ItemPage:
    total: int  # 외부가 알려 준 그 도서관의 전체 건수(종)
    items: tuple[dict[str, Any], ...]  # `ITEM_KEYS`와 청구기호 목록만 남긴 원본


def _total(data: dict[str, Any], found: int) -> int:
    total = _count(data.get(TOTAL_KEY))
    return found if total is None else total


def parse_libraries(data: dict[str, Any]) -> LibraryPage:
    """도서관 목록 한 쪽. 코드나 이름이 없는 줄은 읽지 않는다."""
    rows = []
    for entry in _entries(data.get(LIBRARIES_KEY), LIBRARY_KEY):
        code, name = clean(entry.get(LIBRARY_CODE_KEY)), clean(entry.get(LIBRARY_NAME_KEY))
        if code and name:
            rows.append(LibraryRow(code, name, _count(entry.get(LIBRARY_BOOK_COUNT_KEY))))
    return LibraryPage(_total(data, len(rows)), tuple(rows))


def _item(doc: dict[str, Any]) -> dict[str, Any]:
    """파일에 남길 한 줄. 정해 둔 키만 옮긴다(표지 주소는 옮기지 않는다)."""
    item: dict[str, Any] = {key: clean(doc.get(key)) for key in ITEM_KEYS}
    item[CALL_NUMBERS_KEY] = [
        {key: clean(number.get(key)) for key in CALL_NUMBER_KEYS}
        for number in _entries(doc.get(CALL_NUMBERS_KEY) or [], CALL_NUMBER_KEY)
    ]
    return item


def parse_items(data: dict[str, Any]) -> ItemPage:
    """소장 도서 조회 한 쪽. 한 줄이 책 한 종이고 그 안의 청구기호 목록이 사본이다."""
    items = tuple(_item(doc) for doc in _entries(data.get(ITEM_DOCS_KEY) or [], ITEM_DOC_KEY))
    return ItemPage(_total(data, len(items)), items)


def item_call_numbers(item: dict[str, Any]) -> list[str | None]:
    """사본마다의 청구기호: 별치기호, 주제분류, 도서기호, 복본기호를 공백으로 잇는다.

    사본에 제 값(별치기호·도서기호·복본기호)이 하나도 없으면 None이다. 너무 긴 값도 비운다.
    """
    kdc = clean(item.get(BOOK_FIELDS["kdc"].key))
    numbers: list[str | None] = []
    for number in item.get(CALL_NUMBERS_KEY) or []:
        prefix, book, copy = (
            clean(number.get(key))
            for key in (CALL_NUMBER_PREFIX_KEY, CALL_NUMBER_BOOK_KEY, CALL_NUMBER_COPY_KEY)
        )
        if not (prefix or book or copy):
            numbers.append(None)
            continue
        joined = " ".join(part for part in (prefix, kdc, book, copy) if part)
        numbers.append(fit(joined, CALL_NUMBER_MAX_LENGTH))
    return numbers
