"""[catalog/national-popular-loans] 전국 인기 순위의 저장, 갱신, 실패, 상태, 내보내지 않음.

정보나루는 가짜 응답이다(네트워크 없음).
"""

import argparse
import asyncio
import logging
from collections.abc import Sequence
from copy import deepcopy
from datetime import date, timedelta

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.central import popular_loans as popular_service
from app.central.external.data4library.client import get_books_by_isbn, popular_loans
from app.central.external.data4library.definitions import AGE_ALL, AGE_CHILDREN
from app.central.external.data4library.parsing import PopularLoans
from app.central.models import LoanAgeGroup
from app.central.popular_loans import StoredLoanSignals, replace_rankings, source_text
from app.core import clock
from app.core.config import get_settings
from app.library.sql_analytics.run import analytics_connection
from app.main import app
from scripts.refresh_popular_books import (
    EXIT_OK,
    EXIT_PRECONDITION,
    EXIT_STOPPED,
    execute,
    parse_args,
    run,
    show_status,
)
from tests.conftest import Tenant
from tests.helpers import make_isbn
from tests.source_helpers import (
    TEST_D4L_KEY,
    d4l_error,
    d4l_popular,
    d4l_popular_doc,
    make_d4l_client,
)

TODAY = date(2026, 12, 17)
OLD_DAY = date(2026, 11, 1)
TABLE = "national_popular_loans"


@pytest.fixture(autouse=True)
def _today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "today", lambda: TODAY)


def _books(start: int, count: int) -> httpx.Response:
    return d4l_popular(
        *(d4l_popular_doc(make_isbn(start + n), n + 1, 9000 - n) for n in range(count))
    )


class FakePopular:
    """연령 조건으로 두 묶음을 가르는 가짜 정보나루."""

    def __init__(self, everyone, children) -> None:  # noqa: ANN001
        self.answers = {None: everyone, AGE_CHILDREN.age: children}
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answers[request.url.params.get("age")]
        if isinstance(answer, Exception):
            raise answer
        return answer


async def _store(
    session: AsyncSession, everyone: Sequence[str], children: Sequence[str], day: date = OLD_DAY
) -> None:
    await replace_rankings(
        session,
        {
            LoanAgeGroup.ALL: PopularLoans(tuple(everyone), (None,) * len(everyone)),
            LoanAgeGroup.CHILDREN: PopularLoans(tuple(children), (None,) * len(children)),
        },
        day,
    )
    await session.commit()


async def _rows(session: AsyncSession) -> list[tuple]:
    found = await session.execute(
        text(
            f"SELECT age_group, rank, isbn, loan_count, received_on FROM {TABLE}"
            " ORDER BY age_group, rank"
        )
    )
    return [tuple(row) for row in found]


# --- 저장 ---


async def test_stores_only_five_values(session: AsyncSession) -> None:
    """[catalog/national-popular-loans] 전국 인기 순위 저장

    저장하는 값, 공식 서지를 만들지 않음
    """
    before = await session.scalar(text("SELECT count(*) FROM books"))
    fake = FakePopular(_books(0, 1600), _books(5000, 1600))
    body = fake.answers[None].json()["response"]["docs"][0]["doc"]
    assert body["bookname"] and body["bookImageURL"]  # 응답에는 도서명과 표지가 있다
    assert await execute(session, make_d4l_client(fake)) == EXIT_OK
    rows = await _rows(session)
    assert rows[0] == ("all", 1, make_isbn(0), 9000, TODAY)
    assert len(rows) == 3200
    stored = " ".join(str(value) for row in rows for value in row)
    assert body["bookname"] not in stored and "http" not in stored
    assert await session.scalar(text("SELECT count(*) FROM books")) == before


async def test_ranks_are_cleaned(session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """[catalog/national-popular-loans] 전국 인기 순위 저장 / 정리한 순위"""
    monkeypatch.setattr(popular_service, "MIN_POPULAR_BOOKS", 1)
    a, b, c = make_isbn(1), make_isbn(2), make_isbn(3)
    raw = [a, "12345", b, a, c]
    answer = d4l_popular(*(d4l_popular_doc(isbn, n, 10) for n, isbn in enumerate(raw, start=1)))
    assert await execute(session, make_d4l_client(FakePopular(answer, _books(9, 1)))) == EXIT_OK
    ranks = [(rank, isbn) for group, rank, isbn, *_ in await _rows(session) if group == "all"]
    assert ranks == [(1, a), (2, b), (3, c)]


# --- 갱신 ---


async def test_refresh_replaces_both(
    session: AsyncSession, capsys: pytest.CaptureFixture[str]
) -> None:
    """[catalog/national-popular-loans] 전국 인기 순위 갱신 / 갱신"""
    old = [make_isbn(8000 + n) for n in range(3)]
    await _store(session, old, old)
    fake = FakePopular(_books(0, 1700), _books(3000, 1600))
    assert await execute(session, make_d4l_client(fake)) == EXIT_OK
    rows = await _rows(session)
    assert not {row[2] for row in rows} & set(old)
    assert {row[4] for row in rows} == {TODAY}
    out = capsys.readouterr().out
    assert "전체: 1700권, 받은 날짜 2026-12-17" in out
    assert "어린이: 1600권, 받은 날짜 2026-12-17" in out


async def test_refresh_calls(session: AsyncSession) -> None:
    """[catalog/national-popular-loans] 전국 인기 순위 갱신 / 부르는 조건"""
    fake = FakePopular(_books(0, 1600), _books(3000, 1600))
    await execute(session, make_d4l_client(fake))
    params = [r.url.params for r in fake.requests]
    assert [p.get("age") for p in params] == [None, "0;6;8"]
    assert {(p["startDt"], p["endDt"], p["pageSize"]) for p in params} == {
        ("2025-12-17", "2026-12-16", "2000")
    }


async def test_readers_see_old_ranking_until_commit(engine: AsyncEngine) -> None:
    """[catalog/national-popular-loans] 전국 인기 순위 갱신 / 갱신 중의 조회

    연결 둘이 필요해 실제로 확정하고 끝에 지운다.
    """
    old, new = [make_isbn(8100)], [make_isbn(8200)]
    try:
        async with AsyncSession(engine) as writer, AsyncSession(engine) as reader:
            await _store(writer, old, old)
            rankings = {group: PopularLoans(tuple(new), (1,)) for group in LoanAgeGroup}
            await replace_rankings(writer, rankings, TODAY)
            signals = StoredLoanSignals(reader)
            assert list(await signals.popular("all")) == old
            assert list(await signals.popular("children")) == old
            await writer.commit()
            assert list(await signals.popular("all")) == new
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f"DELETE FROM {TABLE}"))


async def test_second_refresh_stops(
    engine: AsyncEngine, capsys: pytest.CaptureFixture[str]
) -> None:
    """[catalog/national-popular-loans] 전국 인기 순위 갱신 / 동시에 두 번

    첫 갱신이 정보나루를 기다리는 동안 다른 연결에서 시작한다. 실제로 확정하고 끝에 지운다.
    """
    waiting, go_on = asyncio.Event(), asyncio.Event()
    first_calls = FakePopular(_books(0, 1600), _books(3000, 1600))
    second_calls = FakePopular(_books(0, 1600), _books(3000, 1600))

    async def slow(request: httpx.Request) -> httpx.Response:
        waiting.set()
        await go_on.wait()
        return first_calls(request)

    try:
        async with AsyncSession(engine) as first, AsyncSession(engine) as second:
            running = asyncio.create_task(execute(first, make_d4l_client(slow)))
            await asyncio.wait_for(waiting.wait(), 5)
            assert await execute(second, make_d4l_client(second_calls)) == EXIT_PRECONDITION
            assert "이미 받는 중" in capsys.readouterr().err
            assert second_calls.requests == []
            go_on.set()
            assert await running == EXIT_OK
            assert len(await _rows(second)) == 3200
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f"DELETE FROM {TABLE}"))


async def test_only_popular_call_waits_longer() -> None:
    """[catalog/national-popular-loans] 전국 인기 순위 갱신 (이 호출만 시간 제한 60초)"""
    fake = FakePopular(d4l_popular(), d4l_popular())
    client = make_d4l_client(fake)
    client._http.timeout = httpx.Timeout(10.0)
    await popular_loans(client, AGE_ALL, TODAY, TODAY, 10)
    await get_books_by_isbn(client, make_isbn(1))
    assert [r.extensions["timeout"]["read"] for r in fake.requests] == [60.0, 10.0]


# --- 실패 ---


@pytest.mark.parametrize(
    ("children", "message"),
    [
        (httpx.ReadTimeout("시간 초과"), "data4library upstream_unavailable"),
        (d4l_error("일일 호출 건수를 초과했습니다."), "data4library rate_limited"),
        (d4l_error("인증정보가 일치하지 않습니다."), "data4library auth_failed"),
        (_books(3000, 1599), "1599권"),
    ],
)
async def test_failure_keeps_old_ranking(
    session: AsyncSession,
    children,  # noqa: ANN001
    message: str,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """[catalog/national-popular-loans] 갱신 실패와 이전 순위

    두 번째 묶음에서 실패, 모자란 응답, 키 보호
    """
    await _store(session, [make_isbn(8001), make_isbn(8002)], [make_isbn(8003)])
    before = await _rows(session)
    fake = FakePopular(_books(0, 1600), children)
    with caplog.at_level(logging.DEBUG):
        assert await execute(session, make_d4l_client(fake)) == EXIT_STOPPED
    assert await _rows(session) == before
    assert len(fake.requests) == 2  # 스스로 다시 부르지 않는다
    captured = capsys.readouterr()
    assert message in captured.err
    assert "이전 순위는 그대로입니다." in captured.err
    assert TEST_D4L_KEY not in captured.out + captured.err + caplog.text


@pytest.mark.parametrize(
    ("answer", "cause"),
    [
        (httpx.ReadTimeout(f"authKey={TEST_D4L_KEY}"), "ReadTimeout"),
        (httpx.Response(502, text="bad gateway"), "HTTP 502"),
        (httpx.Response(200, text=f"<html>{TEST_D4L_KEY}"), "0] '<html>(키)'"),
        (d4l_error(f"알 수 없는 오류 {TEST_D4L_KEY}"), "알 수 없는 오류 (키)"),
    ],
)
async def test_failure_cause_is_logged_without_key(
    session: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    answer,  # noqa: ANN001
    cause: str,
) -> None:
    """[catalog/national-popular-loans] 갱신 실패와 이전 순위 / 실패 원인 기록"""
    fake = FakePopular(answer, _books(0, 1600))
    assert await execute(session, make_d4l_client(fake)) == EXIT_STOPPED
    assert cause in caplog.text and TEST_D4L_KEY not in caplog.text
    assert "'pageSize': '2000'" in caplog.text  # 어느 요청인지


async def test_storage_error_keeps_old_ranking(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """[catalog/national-popular-loans] 갱신 실패와 이전 순위 (지운 뒤의 저장 오류)"""
    await _store(session, [make_isbn(8001)], [make_isbn(8002)])
    before = await _rows(session)
    real = popular_service.replace_rankings

    async def broken(db: AsyncSession, rankings, day: date) -> None:  # noqa: ANN001
        await real(db, rankings, day)
        await db.execute(text("SELECT 1 / 0"))

    monkeypatch.setattr(popular_service, "replace_rankings", broken)
    fake = FakePopular(_books(0, 1600), _books(3000, 1600))
    assert await execute(session, make_d4l_client(fake)) == EXIT_PRECONDITION
    assert await _rows(session) == before
    assert "저장하지 못했습니다" in capsys.readouterr().err


async def test_missing_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """[catalog/national-popular-loans] 갱신 실패와 이전 순위 / 키 없음"""

    def no_network(*args, **kwargs):
        raise AssertionError("키가 없으면 외부를 부르지 않는다")

    monkeypatch.setattr(httpx.AsyncClient, "get", no_network)
    for key in (None, SecretStr("")):
        monkeypatch.setattr(get_settings(), "library_bigdata_key", key)
        assert await run(argparse.Namespace(status=False)) == EXIT_PRECONDITION
        assert "LIBRARY_BIGDATA_KEY" in capsys.readouterr().err


def test_arguments(capsys: pytest.CaptureFixture[str]) -> None:
    """[catalog/national-popular-loans] 전국 인기 순위 갱신 (인자)"""
    assert not parse_args([]).status
    assert parse_args(["--status"]).status
    with pytest.raises(SystemExit) as caught:
        parse_args(["--limit", "3"])
    assert caught.value.code == EXIT_PRECONDITION
    assert capsys.readouterr().err


# --- 상태, 조회 ---


async def test_status(session: AsyncSession, capsys: pytest.CaptureFixture[str]) -> None:
    """[catalog/national-popular-loans] 저장된 순위의 상태 보기 / 저장된 상태"""
    isbns = [make_isbn(n) for n in range(3)]
    await _store(session, isbns, isbns[:2], TODAY - timedelta(days=40))
    assert await show_status(session) == EXIT_OK
    out = capsys.readouterr().out
    assert "전체: 3권, 받은 날짜 2026-11-07 (40일 지남)" in out
    assert "어린이: 2권, 받은 날짜 2026-11-07 (40일 지남)" in out
    assert not [isbn for isbn in isbns if isbn in out]


async def test_status_run_needs_no_key_or_network(
    migrated_db: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """[catalog/national-popular-loans] 저장된 순위의 상태 보기 / 저장된 순위 없음"""

    def no_network(*args, **kwargs):
        raise AssertionError("상태 보기는 외부를 부르지 않는다")

    monkeypatch.setattr(httpx.AsyncClient, "get", no_network)
    monkeypatch.setattr(get_settings(), "library_bigdata_key", None)
    monkeypatch.setattr(get_settings(), "database_url", migrated_db)
    assert await run(argparse.Namespace(status=True)) == EXIT_OK
    assert "저장된 전국 인기 순위가 없습니다." in capsys.readouterr().out


async def test_stored_signals(session: AsyncSession) -> None:
    """[catalog/national-popular-loans] 오래된 순위도 씀 (조회: 순서, 빈 테이블)"""
    signals = StoredLoanSignals(session)
    assert list(await signals.popular("all")) == []
    assert await source_text(session) is None
    isbns = [make_isbn(n) for n in (5, 2, 9, 1)]
    await _store(session, isbns, isbns[2:], TODAY - timedelta(days=400))
    assert list(await signals.popular("all")) == isbns
    assert list(await signals.popular("children")) == isbns[2:]
    assert await signals.co_loans(isbns[0]) == ()
    assert await source_text(session) == "국립중앙도서관 도서관 정보나루 (2025년 11월 기준)"


# --- 순위표를 내보내지 않음 ---


def test_no_route_exposes_ranking() -> None:
    """[catalog/national-popular-loans] 순위표를 내보내지 않음 / API 경로 없음"""
    spec = deepcopy(app.openapi())
    assert "/librarian/messages" in spec["paths"]  # 경로가 모였는지
    start = "/operator/popular-books/refresh"
    assert {p: set(v) for p, v in spec["paths"].items() if "popular" in p} == {start: {"post"}}
    # 갱신이라는 이름의 다른 경로는 어린이 [도서 분류]뿐이다
    assert {p for p in spec["paths"] if "refresh" in p} == {start, "/children/refresh"}
    # 운영자 현황판에는 묶음의 권수와 받은 날짜만 나간다
    group = spec["components"]["schemas"].pop("PopularGroup")
    assert set(group["properties"]) == {"age_group", "count", "received_on", "days_since"}
    # 응답 스키마에서 전국 인기를 말하는 칸은 AI 사서 답의 출처 문구뿐이다(SSE라 설명서에 없다)
    for name, schema in spec["components"]["schemas"].items():
        fields = set(schema.get("properties", {}))
        assert not {f for f in fields if "national" in f or "received_on" in f}, name
        assert not {"rank", "loan_count"} <= fields, name


async def test_analytics_cannot_read_ranking(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/national-popular-loans] 순위표를 내보내지 않음 / 분석 SQL"""
    with pytest.raises(DBAPIError, match="permission denied"):
        async with analytics_connection(session, library_a.id) as conn:
            await conn.exec_driver_sql(f"SELECT isbn FROM public.{TABLE}")
    definitions = await session.scalars(
        text("SELECT definition FROM pg_views WHERE schemaname = 'analytics'")
    )
    views = definitions.all()
    assert views and not [v for v in views if TABLE in v]
