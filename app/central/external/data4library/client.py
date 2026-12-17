"""정보나루 호출: 키 전달, 호출 간격, 응답 해석, 오류 구분.

이 API는 키를 쿼리 파라미터로만 받는다. 키를 붙이는 곳은 이 모듈 하나다. `httpx` 예외는 URL을
담고 있어 사슬 없이 `SourceStopped`로 바꾼다(키가 오류 메시지에 남지 않게).
"""

import logging
import time
from datetime import date
from json import JSONDecodeError
from typing import Any

import httpx

from app.central.external.data4library.definitions import (
    AGE_PARAM,
    API_KEY_PARAM,
    AUTH_ERROR_WORDS,
    BOOK_DETAIL,
    BOOK_KEY,
    DETAIL_KEY,
    END_PARAM,
    ERROR_CODE_KEY,
    ERROR_KEY,
    FORMAT_JSON,
    FORMAT_PARAM,
    ISBN_PARAM,
    ITEM_PAGE_SIZE,
    ITEM_REQUEST_TIMEOUT_SECONDS,
    ITEM_TYPE_ALL,
    ITEM_TYPE_PARAM,
    LIBRARY_CODE_PARAM,
    LIBRARY_ITEMS,
    LIBRARY_LIST,
    LIBRARY_PAGE_SIZE,
    LIMIT_ERROR_WORDS,
    MIN_CALL_INTERVAL_SECONDS,
    NOT_FOUND_ERROR_CODES,
    PAGE_NO_PARAM,
    PAGE_SIZE_PARAM,
    POPULAR_LOANS,
    POPULAR_REQUEST_TIMEOUT_SECONDS,
    RESPONSE_KEY,
    SOURCE_NAME,
    START_PARAM,
    USAGE_ANALYSIS,
    AgeGroup,
    Endpoint,
)
from app.central.external.data4library.parsing import (
    Data4LibraryRecord,
    ItemPage,
    LibraryPage,
    PopularLoans,
    UsageAnalysis,
    parse_book,
    parse_items,
    parse_libraries,
    parse_popular,
    parse_usage,
)
from app.central.external.http import RateLimiter, SourceStopped, StopReason

logger = logging.getLogger(__name__)


def _stopped(reason: StopReason) -> SourceStopped:
    return SourceStopped(SOURCE_NAME, reason)


class Data4LibraryClient:
    def __init__(
        self, http: httpx.AsyncClient, api_key: str, limiter: RateLimiter | None = None
    ) -> None:
        self._http = http
        self._api_key = api_key
        self._limiter = limiter or RateLimiter(MIN_CALL_INTERVAL_SECONDS)

    def _without_key(self, text: str) -> str:
        """로그에 남길 응답 글. 자르기 전에 가려야 키 일부도 남지 않는다."""
        return text.replace(self._api_key, "(키)")

    async def get(
        self, endpoint: Endpoint, params: dict[str, str], *, timeout_seconds: float | None = None
    ) -> dict[str, Any]:
        """응답의 `response`를 돌려준다. 멈춰야 하면 SourceStopped다.

        `timeout_seconds`를 주면 이 호출만 그 시간 제한을 쓴다(큰 쪽을 받는 소장 도서 조회).
        """
        await self._limiter.wait()
        query = {**params, FORMAT_PARAM: FORMAT_JSON, API_KEY_PARAM: self._api_key}
        options = {} if timeout_seconds is None else {"timeout": timeout_seconds}
        started = time.monotonic()

        def unavailable(cause: str) -> SourceStopped:
            # 원인과 키를 뺀 조건만 남긴다. 예외 메시지와 주소에는 키가 있을 수 있다
            seconds = time.monotonic() - started
            logger.warning(
                "정보나루 실패 %s %s: %s (%.1f초)", endpoint.path, params, cause, seconds
            )
            return _stopped(StopReason.UPSTREAM_UNAVAILABLE)

        try:
            response = await self._http.get(endpoint.path, params=query, **options)
        except httpx.HTTPError as exc:
            raise unavailable(type(exc).__name__) from None

        if response.status_code == httpx.codes.TOO_MANY_REQUESTS:
            raise _stopped(StopReason.RATE_LIMITED)
        if response.status_code in (httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN):
            raise _stopped(StopReason.AUTH_FAILED)
        if response.status_code != httpx.codes.OK:
            raise unavailable(f"HTTP {response.status_code}")
        try:
            body = response.json()
        except ValueError as exc:
            # 무엇이 왔는지 알 만큼만: 형식, 크기, 깨진 자리와 앞부분
            broken = f"{exc.msg} {exc.pos}" if isinstance(exc, JSONDecodeError) else "글자 깨짐"
            head = self._without_key(response.text)[:120]
            raise unavailable(
                f"JSON이 아닌 응답 [{response.headers.get('content-type')},"
                f" {len(response.content)}바이트, {broken}] {head!r}"
            ) from None
        data = body.get(RESPONSE_KEY) if isinstance(body, dict) else None
        if not isinstance(data, dict):
            raise unavailable("response가 없는 응답")
        error = data.get(ERROR_KEY)
        if error:
            if data.get(ERROR_CODE_KEY) in NOT_FOUND_ERROR_CODES:
                return {}  # 찾지 못함: 도서가 없는 응답과 같다
            reason = _error_reason(str(error))
            if reason is StopReason.UPSTREAM_UNAVAILABLE:
                raise unavailable(self._without_key(str(error))[:200])
            raise _stopped(reason)
        return data


def _error_reason(message: str) -> StopReason:
    """오류 문구로 사유를 가른다. 이 API는 오류도 200으로 돌려준다."""
    if any(word in message for word in LIMIT_ERROR_WORDS):
        return StopReason.RATE_LIMITED
    if any(word in message for word in AUTH_ERROR_WORDS):
        return StopReason.AUTH_FAILED
    return StopReason.UPSTREAM_UNAVAILABLE


def _books(data: dict[str, Any]) -> list[dict[str, Any]]:
    """`detail` 아래의 도서들. 목록으로도, 한 건으로도 올 수 있다."""
    detail = data.get(DETAIL_KEY)
    entries = detail if isinstance(detail, list) else [detail]
    books = []
    for entry in entries:
        book = entry.get(BOOK_KEY) if isinstance(entry, dict) else None
        if isinstance(book, dict):
            books.append(book)
    return books


async def raw_books_by_isbn(client: Data4LibraryClient, isbn: str) -> list[dict[str, Any]]:
    """ISBN의 도서 상세 원본. 찾지 못하면 빈 목록이다. 원본을 파일에 남길 때 쓴다."""
    return _books(await client.get(BOOK_DETAIL, {ISBN_PARAM: isbn}))


async def get_books_by_isbn(client: Data4LibraryClient, isbn: str) -> list[Data4LibraryRecord]:
    """ISBN으로 도서 상세를 조회한다. 찾지 못하면 빈 목록이다."""
    return [parse_book(book) for book in await raw_books_by_isbn(client, isbn)]


async def usage_analysis(client: Data4LibraryClient, isbn: str) -> UsageAnalysis | None:
    """도서별 이용 분석의 ISBN 순위. 찾지 못한 도서면 None이다."""
    data = await client.get(USAGE_ANALYSIS, {ISBN_PARAM: isbn})
    return parse_usage(data) if data else None


async def popular_loans(
    client: Data4LibraryClient, age: AgeGroup, start: date, end: date, page_size: int
) -> PopularLoans:
    """전국 인기대출도서의 순위. 결과가 없으면 빈 순위다."""
    params = {
        START_PARAM: start.isoformat(),
        END_PARAM: end.isoformat(),
        PAGE_SIZE_PARAM: str(page_size),
    }
    if age.age is not None:
        params[AGE_PARAM] = age.age
    data = await client.get(POPULAR_LOANS, params, timeout_seconds=POPULAR_REQUEST_TIMEOUT_SECONDS)
    return parse_popular(data)


# --- 벤치용 도서 (`add-bench-collection`). 서비스 코드는 부르지 않는다 ---


def _page(page: int, page_size: int) -> dict[str, str]:
    return {PAGE_NO_PARAM: str(page), PAGE_SIZE_PARAM: str(page_size)}


async def library_list(
    client: Data4LibraryClient, page: int, page_size: int = LIBRARY_PAGE_SIZE
) -> LibraryPage:
    """정보공개 도서관 목록의 한 쪽(1부터)."""
    return parse_libraries(await client.get(LIBRARY_LIST, _page(page, page_size)))


async def library_items(
    client: Data4LibraryClient, library_code: str, page: int, page_size: int = ITEM_PAGE_SIZE
) -> ItemPage:
    """도서관 하나의 도서 목록 한 쪽(1부터, 등록일이 최신인 것부터)."""
    params = {
        LIBRARY_CODE_PARAM: library_code,
        ITEM_TYPE_PARAM: ITEM_TYPE_ALL,
        **_page(page, page_size),
    }
    data = await client.get(LIBRARY_ITEMS, params, timeout_seconds=ITEM_REQUEST_TIMEOUT_SECONDS)
    return parse_items(data)
