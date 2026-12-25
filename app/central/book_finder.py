"""책 한 권을 출처 하나로 찾기: 등록 전의 책(등록 후보)을 확인할 때 쓴다.

채움(`enrichment.py`)은 세 출처를 모두 불러 필드별로 합치고, 여기는 순서대로 불러 먼저 찾은 출처에서
멈춘다. 찾은 값은 그 출처의 값만 쓴다(`sources.merge`에 출처 하나만 넣는다).

- ISBN: YES24 → 카카오 → 정보나루. 같은 ISBN13의 도서명과 저자를 준 첫 출처에서 끝난다.
- 제목: YES24 상품 검색 → 카카오 제목 검색. 검색은 다른 책도 돌려주므로(YES24는 검색어를 스스로
  고치기도 한다) 코드가 제목과 저자로 거른다. 정보나루 제목 검색은 표지와 소개가 없어 쓰지 않는다.

기관 모델을 모르고 저장하지 않는다. 멈춘 출처의 처리는 `FinderRun`(요청 하나)이 기억한다.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any

import httpx

from app.central.contributors import PARSERS
from app.central.external.data4library import definitions as data4library_api
from app.central.external.data4library.client import Data4LibraryClient, get_books_by_isbn
from app.central.external.http import SourceStopped, StopReason
from app.central.external.kakao import definitions as kakao_api
from app.central.external.kakao.client import (
    KakaoClient,
    get_documents_by_isbn,
    search_documents_by_title,
)
from app.central.external.kakao.parsing import KakaoRecord
from app.central.external.yes24 import definitions as yes24_api
from app.central.external.yes24.client import Yes24Client
from app.central.external.yes24.goods import get_items_by_isbn, search_items
from app.central.external.yes24.parsing import Yes24Item
from app.central.models import Book, ExternalSource
from app.central.sources import OfficialValues, merge
from app.core.config import Settings
from app.core.contributors import parse_author_text
from app.core.isbn import InvalidIsbnError, normalize_isbn
from app.core.text import match_key, strip_edition

SEARCH_PAGE_SIZE = 20
MAX_CHOICES = 5
FIRST_SOURCE = ExternalSource.YES24


@dataclass(frozen=True)
class FoundBook:
    isbn: str
    values: OfficialValues

    def to_json(self) -> dict[str, Any]:
        """JSONB에 둘 값. 날짜는 ISO 문자열이다."""
        data = asdict(self.values)
        published = self.values.published_date
        data["published_date"] = published.isoformat() if published else None
        data["series_names"] = list(self.values.series_names)
        return {"isbn": self.isbn, **data}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "FoundBook":
        values = {key: value for key, value in data.items() if key != "isbn"}
        published = values["published_date"]
        values["published_date"] = date.fromisoformat(published) if published else None
        values["series_names"] = tuple(values["series_names"])
        values["source"] = ExternalSource(values["source"])
        return cls(data["isbn"], OfficialValues(**values))

    @classmethod
    def from_official(cls, book: Book) -> "FoundBook":
        """이미 있는 공식 서지. 다시 만들지 않으므로 시리즈 목록은 옮기지 않는다."""
        source = book.external_source or ExternalSource.YES24  # 출처가 없는 옛 행은 YES24뿐이다
        values = OfficialValues(
            title=book.title,
            author=book.author,
            source=source,
            publisher=book.publisher,
            published_date=book.published_date,
            list_price=book.list_price,
            description=book.description,
            subtitle=book.subtitle,
            table_of_contents=book.table_of_contents,
            kdc=book.kdc,
            kdc_name=book.kdc_name,
            category=book.external_category,
            addition_symbol=book.addition_symbol,
            volume=book.volume,
            cover_url=book.cover_url,
            url=book.external_url,
            series_name=book.series_name,
            field_sources=book.field_sources or {},
        )
        return cls(book.isbn, values)


def _contains(first: str, second: str) -> bool:
    return bool(first and second) and (first in second or second in first)


def same_book_title(entered: str, found: str) -> bool:
    """ISBN으로 찾은 책이 입력한 제목의 책인가. 부제만 다른 것은 같은 책으로 본다."""
    first, second = match_key(entered), match_key(found)
    return not first or not second or _contains(first, second)


class TitleMatch(StrEnum):
    SAME = "same"
    PARTIAL = "partial"  # 한쪽이 다른 쪽을 포함한다(부제가 붙은 제목 등)


def _match_title(entered: str, found: str) -> TitleMatch | None:
    first, second = match_key(strip_edition(entered)), match_key(strip_edition(found))
    if first and first == second:
        return TitleMatch.SAME
    return TitleMatch.PARTIAL if _contains(first, second) else None


def _match_author(entered: str | None, book: OfficialValues) -> bool:
    wanted = {person.name_key for person in parse_author_text(entered)} if entered else set()
    if not wanted:
        return True
    return bool(wanted & {person.name_key for person in PARSERS[book.source](book.author)})


@dataclass(frozen=True)
class SearchResult:
    """제목으로 찾은 결과. 책이 정해졌으면 `book`, 관리자가 골라야 하면 `choices`만 있다."""

    book: FoundBook | None = None
    choices: tuple[FoundBook, ...] = ()


def pick_books(title: str, author: str | None, books: Sequence[FoundBook]) -> SearchResult:
    """검색 결과에서 맞는 책을 고른다. 제목이 같은 책이 하나일 때만 스스로 정한다."""
    matched: dict[TitleMatch, dict[str, FoundBook]] = {match: {} for match in TitleMatch}
    for book in books:
        match = _match_title(title, book.values.title)
        if match is not None and _match_author(author, book.values):
            matched[match].setdefault(book.isbn, book)
    same = list(matched[TitleMatch.SAME].values())
    if len(same) == 1:
        return SearchResult(book=same[0])
    choices = same or list(matched[TitleMatch.PARTIAL].values())
    return SearchResult(choices=tuple(choices[:MAX_CHOICES]))


def _found(
    isbn: str, *, yes24: Sequence[Yes24Item] = (), kakao: Sequence[KakaoRecord] = (), d4l=()
) -> FoundBook | None:
    """출처 하나의 결과에서 그 ISBN의 책. 도서명이나 저자가 없으면 None이다."""
    values = merge(isbn, d4l, kakao, yes24)
    return FoundBook(isbn, values) if isinstance(values, OfficialValues) else None


def _searched(records: Sequence[Any], source: ExternalSource) -> list[FoundBook]:
    """검색 결과마다 책 하나. ISBN13이 없거나 형식이 틀린 결과와 저자가 없는 결과는 뺀다."""
    books = []
    for record in records:
        try:
            isbn = normalize_isbn(record.isbn13 or "")
        except InvalidIsbnError:
            continue
        book = _found(isbn, **{source.value: [record]})
        if book is not None:
            books.append(book)
    return books


class BookFinder:
    """세 출처의 클라이언트와 잠금. 서버에 하나만 두어 호출 간격과 줄 서기를 함께 쓴다."""

    def __init__(
        self, yes24: Yes24Client, kakao: KakaoClient, data4library: Data4LibraryClient
    ) -> None:
        self.yes24 = yes24
        self.kakao = kakao
        self.data4library = data4library
        self.lock = asyncio.Lock()

    def run(self) -> "FinderRun":
        return FinderRun(self)


@dataclass
class FinderRun:
    """요청 하나 동안의 조회. 한 번 멈춘 출처는 다시 부르지 않고 같은 사유로 멈춘다.

    멈추면 `SourceStopped`다. 뒤 출처로 넘어가지 않는다. 장애를 "없음"으로 보면 값이 적은 출처로
    공식 서지가 굳는다.
    """

    finder: BookFinder
    stopped: dict[ExternalSource, StopReason] = field(default_factory=dict)

    async def _call[T](self, source: ExternalSource, call: Callable[[], Awaitable[T]]) -> T:
        if source in self.stopped:
            raise SourceStopped(source.value, self.stopped[source])
        try:
            return await call()
        except SourceStopped as exc:
            self.stopped[source] = exc.reason
            raise

    async def by_isbn(self, isbn: str) -> FoundBook | None:
        finder = self.finder
        items = await self._call(
            ExternalSource.YES24, lambda: get_items_by_isbn(finder.yes24, isbn)
        )
        if (book := _found(isbn, yes24=items)) is not None:
            return book
        documents = await self._call(
            ExternalSource.KAKAO, lambda: get_documents_by_isbn(finder.kakao, isbn)
        )
        if (book := _found(isbn, kakao=documents)) is not None:
            return book
        records = await self._call(
            ExternalSource.DATA4LIBRARY, lambda: get_books_by_isbn(finder.data4library, isbn)
        )
        return _found(isbn, d4l=records)

    async def by_title(self, title: str, author: str | None) -> SearchResult:
        finder, query = self.finder, strip_edition(title)
        items = await self._call(
            ExternalSource.YES24, lambda: search_items(finder.yes24, query, SEARCH_PAGE_SIZE)
        )
        result = pick_books(title, author, _searched(items, ExternalSource.YES24))
        if result.book is not None or result.choices:
            return result
        documents = await self._call(
            ExternalSource.KAKAO,
            lambda: search_documents_by_title(finder.kakao, query, SEARCH_PAGE_SIZE),
        )
        return pick_books(title, author, _searched(documents, ExternalSource.KAKAO))


def open_book_finder(
    settings: Settings,
) -> tuple[BookFinder, Callable[[], Awaitable[None]]] | None:
    """설정의 키로 만든 조회기와 닫는 함수. 세 키 중 하나라도 없으면 None이다."""
    keys = (settings.yes24_api_key, settings.kakao_rest_api_key, settings.library_bigdata_key)
    if not all(key is not None and key.get_secret_value() for key in keys):
        return None
    yes24_key, kakao_key, data4library_key = (key.get_secret_value() for key in keys)
    yes24 = httpx.AsyncClient(
        base_url=settings.yes24_base_url, timeout=yes24_api.REQUEST_TIMEOUT_SECONDS
    )
    kakao = httpx.AsyncClient(
        base_url=settings.kakao_base_url, timeout=kakao_api.REQUEST_TIMEOUT_SECONDS
    )
    data4library = httpx.AsyncClient(
        base_url=settings.data4library_base_url, timeout=data4library_api.REQUEST_TIMEOUT_SECONDS
    )

    async def close() -> None:
        for http in (yes24, kakao, data4library):
            await http.aclose()

    finder = BookFinder(
        Yes24Client(yes24, yes24_key),
        KakaoClient(kakao, kakao_key),
        Data4LibraryClient(data4library, data4library_key),
    )
    return finder, close
