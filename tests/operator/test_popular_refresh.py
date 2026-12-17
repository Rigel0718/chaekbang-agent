"""[platform/operator-dashboard] 전국 인기 순위 갱신 시작, 서지 현황의 순위 상태.

정보나루는 가짜 응답이다(네트워크 없음).
"""

import logging
from collections.abc import AsyncIterator
from datetime import date, timedelta

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.central.external.data4library.definitions import AGE_CHILDREN
from app.central.external.data4library.parsing import PopularLoans
from app.central.models import LoanAgeGroup
from app.central.popular_loans import REFRESH_LOCK, replace_rankings
from app.core.config import get_settings
from app.main import app
from app.models import Base
from app.operator.deps import get_data4library
from tests.helpers import make_isbn
from tests.operator.dashboard_helpers import TODAY
from tests.source_helpers import (
    TEST_D4L_KEY,
    d4l_error,
    d4l_popular,
    d4l_popular_doc,
    make_d4l_client,
)

URL = "/operator/popular-books/refresh"
TABLE = "national_popular_loans"
YESTERDAY = TODAY - timedelta(days=1)

pytestmark = pytest.mark.usefixtures("fixed_today")


def _books(start: int, count: int) -> httpx.Response:
    return d4l_popular(
        *(d4l_popular_doc(make_isbn(start + n), n + 1, 9000 - n) for n in range(count))
    )


class FakePopular:
    def __init__(self) -> None:
        self.everyone: httpx.Response | Exception = _books(0, 1700)
        self.children: httpx.Response | Exception = _books(3000, 1600)
        self.calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        is_children = request.url.params.get("age") == AGE_CHILDREN.age
        answer = self.children if is_children else self.everyone
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
async def fake(_app: None) -> AsyncIterator[FakePopular]:
    """서버가 쓰는 정보나루를 가짜로 바꾼다."""
    popular = FakePopular()
    app.dependency_overrides[get_data4library] = lambda: make_d4l_client(popular)
    yield popular
    app.dependency_overrides.pop(get_data4library, None)


async def _store(session: AsyncSession, received_on: date, everyone: int = 3) -> None:
    """작은 순위를 저장하고 확정한다. 실패한 갱신이 되돌려도 여기까지는 남는다."""
    isbns = tuple(make_isbn(8000 + n) for n in range(everyone))
    await replace_rankings(
        session,
        {
            LoanAgeGroup.ALL: PopularLoans(isbns, (None,) * everyone),
            LoanAgeGroup.CHILDREN: PopularLoans(isbns[:2], (None, None)),
        },
        received_on,
    )
    await session.commit()


async def _rows(session: AsyncSession) -> list[tuple]:
    found = await session.execute(
        text(f"SELECT age_group, rank, isbn, received_on FROM {TABLE} ORDER BY age_group, rank")
    )
    return [tuple(row) for row in found]


async def _other_counts(session: AsyncSession) -> dict[str, int]:
    return {
        table: await session.scalar(text(f"SELECT count(*) FROM {table}"))
        for table in sorted(Base.metadata.tables)
        if table != TABLE
    }


NEW_GROUPS = [
    {"age_group": "all", "count": 1700, "received_on": "2026-12-10", "days_since": 0},
    {"age_group": "children", "count": 1600, "received_on": "2026-12-10", "days_since": 0},
]


async def test_refresh(
    operator_client: AsyncClient, session: AsyncSession, fake: FakePopular
) -> None:
    """[platform/operator-dashboard] 전국 인기 순위 갱신 시작 / 갱신"""
    await _store(session, YESTERDAY)
    before = await _other_counts(session)
    res = await operator_client.post(URL)
    assert res.status_code == 200, res.text
    assert res.json() == NEW_GROUPS
    assert fake.calls == 2
    assert {row[3] for row in await _rows(session)} == {TODAY}
    assert await _other_counts(session) == before


async def test_first_refresh(
    operator_client: AsyncClient, session: AsyncSession, fake: FakePopular
) -> None:
    """[platform/operator-dashboard] 전국 인기 순위 갱신 시작 / 처음 받기"""
    res = await operator_client.post(URL)
    assert res.status_code == 200 and res.json() == NEW_GROUPS
    assert len(await _rows(session)) == 3300


async def test_once_a_day(
    operator_client: AsyncClient, session: AsyncSession, fake: FakePopular
) -> None:
    """[platform/operator-dashboard] 전국 인기 순위 갱신 시작 / 오늘 이미 받음"""
    await _store(session, TODAY)
    before = await _rows(session)
    res = await operator_client.post(URL)
    assert res.status_code == 409
    assert "오늘 이미 받았어요" in res.json()["detail"]
    assert fake.calls == 0
    assert await _rows(session) == before


async def test_already_running(
    operator_client: AsyncClient, session: AsyncSession, engine: AsyncEngine, fake: FakePopular
) -> None:
    """[platform/operator-dashboard] 전국 인기 순위 갱신 시작 / 이미 받는 중"""
    await session.commit()
    async with engine.connect() as other:
        await other.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": REFRESH_LOCK})
        res = await operator_client.post(URL)
        assert res.status_code == 409
        assert "이미 받는 중" in res.json()["detail"]
        assert fake.calls == 0
        await other.rollback()
    assert (await operator_client.post(URL)).status_code == 200  # 끝나면 다시 받을 수 있다


@pytest.mark.parametrize(
    ("children", "message"),
    [
        (httpx.ReadTimeout("시간 초과"), "답하지 않아요"),
        (d4l_error("일일 호출 건수를 초과했습니다."), "하루 호출 한도"),
        (d4l_error("인증정보가 일치하지 않습니다."), "인증키"),
        (_books(3000, 1599), "일부만"),
    ],
)
async def test_source_failure_then_retry(
    operator_client: AsyncClient,
    session: AsyncSession,
    fake: FakePopular,
    caplog: pytest.LogCaptureFixture,
    children,  # noqa: ANN001
    message: str,
) -> None:
    """[platform/operator-dashboard] 전국 인기 순위 갱신 시작 / 정보나루 실패, 실패한 뒤 다시"""
    await _store(session, YESTERDAY)
    before = await _rows(session)
    fake.children = children
    with caplog.at_level(logging.DEBUG):
        res = await operator_client.post(URL)
    assert res.status_code == 503
    detail = res.json()["detail"]
    assert message in detail and "이전 순위를 그대로 써요." in detail
    assert TEST_D4L_KEY not in res.text + caplog.text
    assert "http" not in res.text
    assert await _rows(session) == before

    fake.children = _books(3000, 1600)
    assert (await operator_client.post(URL)).status_code == 200
    assert {row[3] for row in await _rows(session)} == {TODAY}


async def test_missing_key(
    operator_client: AsyncClient, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """[platform/operator-dashboard] 전국 인기 순위 갱신 시작 / 키 없음"""

    def no_network(*args, **kwargs):
        raise AssertionError("키가 없으면 외부를 부르지 않는다")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", no_network)
    monkeypatch.setattr(get_settings(), "library_bigdata_key", None)
    res = await operator_client.post(URL)
    assert res.status_code == 503
    assert "LIBRARY_BIGDATA_KEY" in res.json()["detail"]


async def test_operator_only(
    client: AsyncClient,
    admin_client: AsyncClient,
    kiosk_client: AsyncClient,
    fake: FakePopular,
) -> None:
    """[platform/operator-dashboard] 전국 인기 순위 갱신 시작 / 운영자만"""
    for caller in (client, admin_client, kiosk_client):
        assert (await caller.post(URL)).status_code == 401
    assert fake.calls == 0


async def test_catalog_shows_status(operator_client: AsyncClient, session: AsyncSession) -> None:
    """[platform/operator-dashboard] 서지 현황 / 전국 인기 순위의 상태, 전국 인기 순위 없음"""
    empty = (await operator_client.get("/operator/catalog")).json()
    assert empty["popular_books"] == [] and empty["official_books"] == 0
    await _store(session, date(2026, 12, 1))
    res = await operator_client.get("/operator/catalog")
    assert res.json()["popular_books"] == [
        {"age_group": "all", "count": 3, "received_on": "2026-12-01", "days_since": 9},
        {"age_group": "children", "count": 2, "received_on": "2026-12-01", "days_since": 9},
    ]
    assert make_isbn(8000) not in res.text
