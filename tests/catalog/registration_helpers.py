"""등록 후보 테스트 도우미: 가짜 출처를 꽂은 조회기와 자주 쓰는 요청."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx
from httpx import AsyncClient

from app.central.book_finder import BookFinder
from app.library.api.registration import get_book_finder
from app.main import app
from tests.catalog.import_helpers import csv_bytes
from tests.source_helpers import FakeSources, d4l_not_found, kakao_document, kakao_ok
from tests.yes24_helpers import error, item, ok

URL = "/registration-candidates"

YES24_NONE = error(404)
KAKAO_NONE = kakao_ok()


class Sources(FakeSources):
    """정하지 않은 ISBN과 검색어는 세 출처 모두 결과가 없는 가짜 출처."""

    def __init__(self) -> None:
        super().__init__()
        for fake, nothing in (
            (self.yes24, YES24_NONE),
            (self.kakao, KAKAO_NONE),
            (self.data4library, d4l_not_found()),
        ):
            fake.responses = _Default(nothing)

    def yes24_has(self, isbn: str, *, query: str | None = None, **values: Any) -> None:
        self.yes24.responses[query or isbn] = ok(item(isbn, **values))

    def kakao_has(self, isbn: str, *, query: str | None = None, **values: Any) -> None:
        self.kakao.responses[query or isbn] = kakao_ok(kakao_document(isbn, **values))

    @property
    def counts(self) -> tuple[int, int, int]:
        """(YES24, 카카오, 정보나루) 호출 수."""
        return (
            len(self.yes24.requests),
            len(self.kakao.requests),
            len(self.data4library.requests),
        )

    def finder(self) -> BookFinder:
        return BookFinder(self.yes24.client(), self.kakao.client(), self.data4library.client())


class _Default(dict):
    def __init__(self, default: httpx.Response) -> None:
        super().__init__()
        self._default = default

    def get(self, key, default=None):  # noqa: ANN001, ANN201
        return super().get(key, self._default)


@contextmanager
def finder_of(finder: BookFinder | None) -> Iterator[None]:
    """서버가 이 조회기를 쓰게 한다. None이면 키가 없는 서버와 같다."""
    app.dependency_overrides[get_book_finder] = lambda: finder
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_book_finder, None)


async def add(client: AsyncClient, **values: Any) -> dict[str, Any]:
    res = await client.post(URL, json=values)
    assert res.status_code == 201, res.text
    return res.json()


async def add_file(client: AsyncClient, *rows: list) -> httpx.Response:
    return await client.post(
        f"{URL}/file", files={"file": ("books.csv", csv_bytes(*rows), "text/csv")}
    )


async def listed(client: AsyncClient, **params: Any) -> dict[str, Any]:
    res = await client.get(URL, params={"limit": 100, **params})
    assert res.status_code == 200, res.text
    return res.json()


async def get_one(client: AsyncClient, candidate_id: int) -> dict[str, Any]:
    return next(i for i in (await listed(client))["items"] if i["id"] == candidate_id)


async def look_up(client: AsyncClient) -> dict[str, Any]:
    res = await client.post(f"{URL}/lookup")
    assert res.status_code == 200, res.text
    return res.json()


async def register(client: AsyncClient) -> int:
    res = await client.post(f"{URL}/register")
    assert res.status_code == 200, res.text
    return res.json()["registered"]
