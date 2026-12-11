"""[library/sql-analytics] 분석 전용 view, 기관 범위, 읽기 전용 역할.

검사(`check.py`)를 거치지 않고 분석 역할의 연결(`analytics_connection`)로 직접 돌려, DB 층만으로도
막히는지 본다. 공격 SQL이 코드 검사를 빠져나간 경우다.
"""

from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.models import Book
from app.core.config import get_settings
from app.library.analytics.fields import field_expression, first_call_number
from app.library.models.catalog import LibraryBook
from app.library.sql_analytics.run import analytics_connection, load_catalog
from tests.conftest import Tenant
from tests.helpers import add_member, insert
from tests.library.analytics_helpers import book, loan, member
from tests.purchase_helpers import add_book_request

ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "migrations/versions/2026_12_12_1200-b8d4f2a6c913_add_analytics_views.py"
CHILDREN_MIGRATION = (
    ROOT / "migrations/versions/2026_12_12_1210-c2e7a9f4b581_add_children_analytics_view.py"
)
CHILDREN_VIEW = "library_book_audiences"

CANARY_NAME = "카나리아회원"
CANARY_NUMBER = "CANARY9911"
CANARY_PHONE = "01099991111"
FORBIDDEN_TABLES = (
    "basket_items",
    "chat_sessions",
    "chat_messages",
    "agent_runs",
    "agent_steps",
    "staff_users",
    "staff_sessions",
    "operator_users",
    "operator_sessions",
    "member_sessions",
    "overdue_messages",
    "overdue_message_batches",
)


async def _rows(session: AsyncSession, library_id: int, sql: str) -> list:
    async with analytics_connection(session, library_id) as conn:
        return list((await conn.exec_driver_sql(sql)).fetchall())


async def _fails(session: AsyncSession, library_id: int, sql: str) -> str:
    with pytest.raises(DBAPIError) as caught:
        await _rows(session, library_id, sql)
    return str(caught.value.orig)


async def _view_definitions(session: AsyncSession) -> dict[str, str]:
    rows = await session.execute(
        text("SELECT viewname, definition FROM pg_views WHERE schemaname = 'analytics'")
    )
    return dict(rows.all())


async def _loans_in(session: AsyncSession, library_id: int, n: int) -> None:
    _, holdings = await book(session, library_id, *(["available"] * n))
    who = await member(session, library_id)
    for h in holdings:
        await loan(session, h, who, h["created_at"].date())


# --- 분석 전용 view ---


async def test_member_view_columns(session: AsyncSession) -> None:
    """[library/sql-analytics] 분석 전용 view / 회원 view의 칸"""
    catalog = await load_catalog(session)
    assert catalog["members"] == ("id", "joined_on")
    assert "member_id" not in catalog["book_requests"]
    assert set(catalog) == {
        "library_books",
        "holdings",
        "loans",
        "members",
        "book_requests",
        CHILDREN_VIEW,
    }


async def test_no_personal_values_in_any_view(session: AsyncSession, library_a: Tenant) -> None:
    """[library/sql-analytics] 분석 전용 view / 개인 값 없음"""
    who = await add_member(session, library_a.id, CANARY_NUMBER, CANARY_NAME, CANARY_PHONE)
    _, holdings = await book(session, library_a.id, "available", donor=None)
    await loan(session, holdings[0], who, holdings[0]["created_at"].date())
    await add_book_request(session, library_a.id, member_id=who["id"])
    seen = []
    for name in await load_catalog(session):
        seen += await _rows(session, library_a.id, f"SELECT * FROM analytics.{name}")
    text_dump = repr(seen)
    assert seen
    for canary in (CANARY_NAME, CANARY_NUMBER, CANARY_PHONE):
        assert canary not in text_dump


async def test_views_do_not_read_private_tables(session: AsyncSession) -> None:
    """[library/sql-analytics] 분석 전용 view / 담은 책 없음"""
    definitions = await _view_definitions(session)
    assert definitions
    for name, definition in definitions.items():
        for table in FORBIDDEN_TABLES:
            assert table not in definition, (name, table)
        for column in ("member_number", "phone", "message_opt_out", "donor", "field_sources"):
            assert column not in definition, (name, column)


async def test_field_matches_analytics(session: AsyncSession, library_a: Tenant) -> None:
    """[library/sql-analytics] 분석 전용 view / 분야가 분석과 같음"""
    await book(session, library_a.id, official_kdc="400", kdc="813")  # 공식 KDC
    await book(session, library_a.id, kdc="813.7", call_number="300 ㄱ")  # 기관 KDC
    await book(session, library_a.id, call_number="600 가")  # 청구기호
    await book(session, library_a.id, call_number="아 813 ㄱ")  # 별치기호 → 분류 없음
    await book(session, library_a.id)  # 분류 없음
    await book(session, library_a.id, "withdrawn", "available", call_number="900")  # 제적 먼저
    await book(session, library_a.id, official_kdc="  1", kdc="ㄱ", call_number="  200.1")

    calls = first_call_number(library_a.id)
    expected = dict(
        (
            await session.execute(
                select(LibraryBook.id, field_expression(calls.c.call_number))
                .outerjoin(Book, Book.id == LibraryBook.book_id)
                .outerjoin(calls, calls.c.library_book_id == LibraryBook.id)
                .where(LibraryBook.library_id == library_a.id)
            )
        ).all()
    )
    found = dict(await _rows(session, library_a.id, "SELECT id, field FROM library_books"))
    assert found == expected
    assert {"자연과학", "문학", "예술", "분류 없음", "역사", "종교"} <= set(found.values())


def test_common_code_does_not_name_children_view() -> None:
    """[library/sql-analytics] 분석 전용 view / 어린이 기능 없이"""
    for path in (ROOT / "app/library").rglob("*"):
        if path.suffix in (".py", ".md") and path.name != "README.md":
            assert CHILDREN_VIEW not in path.read_text(encoding="utf-8"), path
    assert CHILDREN_VIEW not in MIGRATION.read_text(encoding="utf-8")
    assert CHILDREN_VIEW in CHILDREN_MIGRATION.read_text(encoding="utf-8")


def test_role_name_matches_migration() -> None:
    """[library/sql-analytics] 읽기 전용 역할: 설정의 역할 이름이 마이그레이션과 같다"""
    role = get_settings().analytics_role
    assert f'ROLE = "{role}"' in MIGRATION.read_text(encoding="utf-8")
    assert f'ROLE = "{role}"' in CHILDREN_MIGRATION.read_text(encoding="utf-8")


# --- 분석 view의 기관 범위 ---


async def test_other_library_rows_hidden(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[library/sql-analytics] 분석 view의 기관 범위 / 다른 기관"""
    await _loans_in(session, library_a.id, 2)
    await _loans_in(session, library_b.id, 5)
    assert await _rows(session, library_a.id, "SELECT count(*) FROM analytics.loans") == [(2,)]
    assert await _rows(session, library_b.id, "SELECT count(*) FROM analytics.loans") == [(5,)]
    books = "SELECT count(*) FROM analytics.holdings"
    assert await _rows(session, library_a.id, books) == [(2,)]


async def test_no_library_column(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[library/sql-analytics] 분석 view의 기관 범위 / 기관 칸으로 고르기"""
    await _loans_in(session, library_b.id, 3)
    message = await _fails(
        session,
        library_a.id,
        f"SELECT count(*) FROM analytics.loans WHERE library_id = {library_b.id}",
    )
    assert "library_id" in message
    for columns in (await load_catalog(session)).values():
        assert "library_id" not in columns


async def test_no_library_value_shows_nothing(session: AsyncSession, library_a: Tenant) -> None:
    """[library/sql-analytics] 분석 view의 기관 범위 / 기관 값 없음"""
    await _loans_in(session, library_a.id, 2)
    role = get_settings().analytics_role
    catalog = await load_catalog(session)
    savepoint = await session.begin_nested()
    try:
        conn = await session.connection()
        await conn.exec_driver_sql(f'SET LOCAL ROLE "{role}"')
        for name in catalog:
            count = (await conn.exec_driver_sql(f"SELECT count(*) FROM analytics.{name}")).scalar()
            assert count == 0, name
    finally:
        await savepoint.rollback()


# --- 읽기 전용 역할 ---


async def test_role_cannot_read_tables(session: AsyncSession, library_a: Tenant) -> None:
    """[library/sql-analytics] 읽기 전용 역할 / 테이블 직접 읽기"""
    await add_member(session, library_a.id, CANARY_NUMBER, CANARY_NAME, CANARY_PHONE)
    for sql in (
        "SELECT * FROM public.members",
        "SELECT * FROM public.loans",
        "SELECT * FROM public.basket_items",
        "SELECT * FROM public.staff_users",
        "SELECT query_to_xml('SELECT * FROM public.members', true, false, '')",
    ):
        assert "permission denied" in await _fails(session, library_a.id, sql), sql


async def test_role_cannot_write(session: AsyncSession, library_a: Tenant) -> None:
    """[library/sql-analytics] 읽기 전용 역할 / 쓰기"""
    await _loans_in(session, library_a.id, 2)
    before = (await session.execute(text("SELECT count(*), count(returned_on) FROM loans"))).one()
    statements = (
        "INSERT INTO analytics.members (id, joined_on) VALUES (999999, current_date)",
        "UPDATE analytics.loans SET returned_on = current_date",
        "DELETE FROM analytics.loans",
        "UPDATE public.loans SET returned_on = current_date",
        "DELETE FROM public.loans",
        "CREATE TABLE analytics.x (id int)",
        "WITH d AS (DELETE FROM analytics.loans RETURNING 1) SELECT count(*) FROM d",
    )
    for sql in statements:
        await _fails(session, library_a.id, sql)
    after = (await session.execute(text("SELECT count(*), count(returned_on) FROM loans"))).one()
    assert after == before


async def test_role_cannot_change_settings(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[library/sql-analytics] 읽기 전용 역할 / 설정 바꾸기"""
    await _loans_in(session, library_b.id, 4)
    app_user = (await session.execute(text("SELECT current_user"))).scalar()
    for sql in (
        f"SELECT set_config('app.library_id', '{library_b.id}', true)",
        f"SELECT set_config('session_authorization', '{app_user}', true)",
        f"SELECT set_config('role', '{app_user}', true)",
        "SELECT * FROM (SELECT set_config('app.library_id', '0', true)) q, analytics.loans",
    ):
        assert "permission denied" in await _fails(session, library_a.id, sql)
    # SET·RESET 문장은 권한으로 막을 수 없다. 실행은 늘 하위 질의로 감싸므로 문장이 될 수 없다
    for sql in (f"SET app.library_id = '{library_b.id}'", "RESET ROLE"):
        await _fails(session, library_a.id, f"SELECT * FROM ({sql}) AS q")


async def test_multiple_statements_rejected_by_driver(
    session: AsyncSession, library_a: Tenant
) -> None:
    """[library/sql-analytics] SQL 검사 / 여러 문장 (검사를 거치지 않아도 준비된 문장이 거절)"""
    await _loans_in(session, library_a.id, 1)
    await _fails(session, library_a.id, "SELECT 1; DELETE FROM analytics.loans")
    assert (await session.execute(text("SELECT count(*) FROM loans"))).scalar() >= 1


async def test_role_and_setting_restored(session: AsyncSession, library_a: Tenant) -> None:
    """[library/sql-analytics] 읽기 전용 역할 / 실행 뒤 역할"""
    probe = text(
        "SELECT current_user, current_setting('transaction_read_only'),"
        " coalesce(current_setting('app.library_id', true), ''), current_setting('search_path'),"
        " current_setting('statement_timeout')"
    )
    before = (await session.execute(probe)).one()
    async with analytics_connection(session, library_a.id) as conn:
        inside = (await conn.execute(probe)).one()
    after = (await session.execute(probe)).one()
    assert inside[0] == get_settings().analytics_role and inside[1] == "on"
    assert inside[2] == str(library_a.id)
    assert after == before
    await _fails(session, library_a.id, "SELECT * FROM public.members")
    assert (await session.execute(probe)).one() == before
    # 실패 뒤에도 같은 연결로 쓴다
    await insert(session, "libraries", name="다음 요청", type="small_library", default_loan_days=14)
