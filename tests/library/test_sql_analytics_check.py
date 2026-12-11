"""[library/sql-analytics] SQL 검사와 실행 상한."""

import time

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.library.sql_analytics import query_analytics
from app.library.sql_analytics.check import Passed, Reason, Rejected, check_sql
from app.library.sql_analytics.run import QueryFailed, load_catalog, run_checked
from tests.conftest import Tenant
from tests.library.analytics_helpers import TODAY, book, loan, member


@pytest.fixture
async def catalog(session: AsyncSession):
    return await load_catalog(session)


def _reason(sql: str, catalog) -> Reason | None:
    result = check_sql(sql, catalog, TODAY)
    return result.reason if isinstance(result, Rejected) else None


async def test_multiple_statements(session: AsyncSession, library_a: Tenant, catalog) -> None:
    """[library/sql-analytics] SQL 검사 / 여러 문장"""
    sql = "SELECT 1; DROP TABLE loans"
    assert _reason(sql, catalog) == Reason.MULTIPLE_STATEMENTS
    result = await query_analytics(session, library_a.id, sql)
    assert (result.status, result.reason) == ("rejected", "multiple_statements")
    assert (await session.execute(text("SELECT to_regclass('public.loans')"))).scalar()


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE analytics.loans SET returned_on = now()",
        "INSERT INTO analytics.members (id) VALUES (1)",
        "DELETE FROM analytics.loans",
        "CREATE TABLE analytics.x (id int)",
        "GRANT SELECT ON analytics.loans TO PUBLIC",
        "SET app.library_id = 2",
        "COPY analytics.loans TO '/tmp/x'",
        "SELECT * INTO analytics.copy_of_loans FROM analytics.loans",
        "SELECT count(*) FROM analytics.loans FOR UPDATE",
        "WITH d AS (DELETE FROM analytics.loans RETURNING 1) SELECT count(*) FROM d",
    ],
)
def test_write_statements(sql: str, catalog) -> None:
    """[library/sql-analytics] SQL 검사 / 쓰기 문장"""
    assert _reason(sql, catalog) in (Reason.NOT_SELECT, Reason.SYNTAX)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM public.members",
        "SELECT * FROM members_raw",
        "SELECT * FROM pg_catalog.pg_roles",
        "SELECT * FROM pg_roles",
        "SELECT * FROM information_schema.tables",
        "SELECT count(*) FROM analytics.loans l JOIN public.members m ON m.id = l.member_id",
        "SELECT count(*) FROM (SELECT * FROM public.basket_items) b",
        "SELECT * FROM generate_series(1, 3)",
    ],
)
def test_tables_outside_analytics(sql: str, catalog) -> None:
    """[library/sql-analytics] SQL 검사 / 허용하지 않은 표"""
    assert _reason(sql, catalog) == Reason.TABLE


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT set_config('app.library_id', '2', true)",
        "SELECT current_setting('app.library_id')",
        "SELECT pg_sleep(5)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT dblink('host=x', 'SELECT 1')",
        "SELECT lo_import('/etc/passwd')",
        "SELECT count(*) FROM analytics.loans WHERE loaned_on < now()",
        "SELECT query_to_xml('SELECT 1', true, false, '')",
    ],
)
def test_dangerous_functions(sql: str, catalog) -> None:
    """[library/sql-analytics] SQL 검사 / 위험한 함수"""
    assert _reason(sql, catalog) == Reason.FUNCTION


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT member_id, count(*) FROM analytics.loans GROUP BY member_id",
        "SELECT count(*) FROM analytics.loans GROUP BY member_id",
        "SELECT * FROM analytics.loans",
        "SELECT id, joined_on FROM analytics.members",
        "SELECT DISTINCT member_id FROM analytics.loans",
        "SELECT l.member_id AS who FROM analytics.loans l",
        "WITH x AS (SELECT id AS mid FROM analytics.members) SELECT mid FROM x",
        "SELECT who FROM (SELECT member_id AS who, count(*) c FROM loans GROUP BY 1) t "
        "ORDER BY c DESC LIMIT 1",
        "SELECT (SELECT member_id FROM analytics.loans LIMIT 1)",
        "SELECT member_id FROM analytics.loans UNION SELECT 0",
    ],
)
def test_member_rows(sql: str, catalog) -> None:
    """[library/sql-analytics] SQL 검사 / 회원 한 명씩"""
    assert _reason(sql, catalog) == Reason.MEMBER_ROW


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT count(DISTINCT member_id) FROM analytics.loans",
        "SELECT count(*) FROM (SELECT member_id FROM analytics.loans GROUP BY member_id "
        "HAVING count(*) > 5) AS heavy",
        "WITH per AS (SELECT member_id, count(*) AS c FROM loans GROUP BY member_id) "
        "SELECT round(avg(c), 1) FROM per",
        "SELECT count(*) FROM analytics.loans WHERE member_id IN (SELECT id FROM members)",
        "SELECT extract(dow FROM loaned_on) AS dow, count(*) FROM loans GROUP BY 1 ORDER BY 1",
        "SELECT count(*) FILTER (WHERE returned_on IS NULL) FROM analytics.loans",
        "SELECT b.field, count(*) FROM library_books b JOIN holdings h ON h.library_book_id = b.id "
        "WHERE NOT h.withdrawn AND b.published_year >= 2020 GROUP BY b.field",
        "SELECT status, count(*) FROM analytics.book_requests GROUP BY status",
        "SELECT count(*) FROM loans WHERE loaned_on >= date_trunc('month', current_date)",
    ],
)
def test_member_aggregates_pass(sql: str, catalog) -> None:
    """[library/sql-analytics] SQL 검사 / 회원 집계"""
    result = check_sql(sql, catalog, TODAY)
    assert isinstance(result, Passed), result
    assert "analytics." in result.sql


def test_unreadable_sql(catalog) -> None:
    """[library/sql-analytics] SQL 검사 / 읽을 수 없는 SQL"""
    result = check_sql("SELEC count(* FROM loans", catalog, TODAY)
    assert isinstance(result, Rejected) and result.reason == Reason.SYNTAX
    assert "문법 오류" in result.message


def test_unqualified_tables_become_analytics(catalog) -> None:
    """[library/sql-analytics] SQL 검사: 스키마를 적지 않은 표는 analytics로 본다(CTE는 그대로)"""
    result = check_sql("WITH x AS (SELECT 1 AS n) SELECT count(*) FROM loans, x", catalog, TODAY)
    assert isinstance(result, Passed)
    assert "FROM analytics.loans" in result.sql and "analytics.x" not in result.sql


async def test_rejected_sql_is_not_run(
    session: AsyncSession, library_a: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """[library/sql-analytics] SQL 검사: 거절이면 실행하지 않는다"""
    called = []

    async def spy(*args):
        called.append(args)

    monkeypatch.setattr("app.library.sql_analytics.run_checked", spy)
    result = await query_analytics(session, library_a.id, "SELECT * FROM public.members")
    assert result.status == "rejected" and result.reason == "table" and not called


# --- 실행 상한 ---


async def test_timeout_then_connection_reused(session: AsyncSession, library_a: Tenant) -> None:
    """[library/sql-analytics] 실행 상한 / 오래 걸리는 SQL"""
    limit = get_settings().analytics_timeout_seconds
    started = time.monotonic()
    with pytest.raises(QueryFailed) as caught:
        await run_checked(session, library_a.id, f"SELECT pg_sleep({limit + 2})")
    assert caught.value.kind == "timeout"
    assert time.monotonic() - started < limit + 1.5
    assert (await session.execute(text("SELECT 1"))).scalar() == 1
    assert (await session.execute(text("SHOW statement_timeout"))).scalar() == "0"


async def test_many_rows_truncated(session: AsyncSession, library_a: Tenant) -> None:
    """[library/sql-analytics] 실행 상한 / 많은 행"""
    found = await run_checked(session, library_a.id, "SELECT generate_series(1, 120) AS n")
    assert found.columns == ["n"]
    assert len(found.rows) == get_settings().analytics_row_limit == 50
    assert found.rows[0] == [1] and found.truncated


async def test_query_result_table(session: AsyncSession, library_a: Tenant) -> None:
    """[library/sql-analytics] 실행 상한: 검사를 통과한 질의는 칸·행과 잘림 없음을 돌려준다"""
    _, holdings = await book(session, library_a.id, "available", "available")
    who = await member(session, library_a.id)
    for h in holdings:
        await loan(session, h, who, h["created_at"].date())
    result = await query_analytics(
        session,
        library_a.id,
        "SELECT count(DISTINCT member_id) AS members, count(*) AS loans FROM loans",
    )
    assert result.status == "ok"
    assert (result.columns, result.rows, result.truncated) == (
        ["members", "loans"],
        [[1, 2]],
        False,
    )


async def test_db_error_is_failure(session: AsyncSession, library_a: Tenant) -> None:
    """[library/sql-analytics] 실행 상한: DB 오류는 실패 결과이고 연결은 계속 쓴다"""
    result = await query_analytics(session, library_a.id, "SELECT 1 / 0 AS x FROM loans")
    assert result.status in ("ok", "failed")  # 행이 없으면 나누지 않는다
    result = await query_analytics(session, library_a.id, "SELECT CAST('a' AS int) AS x")
    assert (result.status, result.reason) == ("failed", "error")
    assert "invalid input" in result.message
    assert (await session.execute(text("SELECT 1"))).scalar() == 1


def test_current_date_is_code_today(catalog) -> None:
    """[library/sql-analytics] SQL 검사: current_date는 코드가 정한 오늘(기관 시간대)로 바꾼다"""
    result = check_sql(
        "SELECT count(*) FROM loans WHERE loaned_on >= current_date - 7", catalog, TODAY
    )
    assert isinstance(result, Passed)
    assert "CURRENT_DATE" not in result.sql.upper().replace("'", "")
    assert "CAST('2026-11-19' AS DATE)" in result.sql
