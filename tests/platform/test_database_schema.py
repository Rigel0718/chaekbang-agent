"""platform/database-schema 스펙 테스트."""

import asyncio
import unicodedata
import uuid
from datetime import UTC, date, datetime, time

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core import clock
from app.core.migrations import alembic_config, require_collation
from app.core.text import JAMO_FUNCTION, KOREAN_COLLATION, compact, jamo_starts
from app.models import OPERATOR_TABLES, SHARED_TABLES, TENANT_TABLES, Base
from tests.conftest import Tenant
from tests.helpers import (
    add_book,
    add_holding,
    add_library,
    add_library_book,
    add_loan,
    add_member,
    assert_rejected,
    assert_sql_rejected,
    insert,
    make_isbn,
)

ALL_TABLES = {
    "libraries",
    "staff_users",
    "staff_sessions",
    "operator_users",
    "operator_sessions",
    "books",
    "book_contributors",
    "official_book_embeddings",
    "national_popular_loans",
    "library_books",
    "library_book_audiences",
    "holdings",
    "holding_imports",
    "registration_candidates",
    "members",
    "member_sessions",
    "loans",
    "agent_runs",
    "agent_steps",
    "chat_sessions",
    "chat_messages",
    "recommendation_events",
    "curations",
    "curation_items",
    "book_requests",
    "purchase_requests",
    "purchase_request_items",
    "library_guides",
    "library_opening_hours",
    "library_closures",
    "library_guide_entries",
    "book_embeddings",
    "basket_items",
    "admin_actions",
    "overdue_message_batches",
    "overdue_messages",
}


async def _table_names(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as conn:
        names = await conn.run_sync(lambda c: inspect(c).get_table_names())
    return set(names) - {"alembic_version"}


async def test_upgrade_creates_all_tables(engine: AsyncEngine) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 빈 DB에 upgrade

    conftest의 migrated_db가 base로 내린 뒤 head까지 올린 DB다.
    """
    assert await _table_names(engine) == ALL_TABLES
    assert len(ALL_TABLES) == 36
    async with engine.connect() as conn:
        extensions = set(await conn.scalars(text("select extname from pg_extension")))
        functions = set(await conn.scalars(text("select proname from pg_proc")))
    assert "fuzzystrmatch" in extensions
    assert "vector" in extensions
    assert JAMO_FUNCTION in functions


async def test_korean_collation_present(engine: AsyncEngine) -> None:
    """[platform/database-schema] 한국어 정렬 규칙 확인 / 정렬 규칙이 있는 DB

    head까지 올린 DB(migrated_db)의 테이블 수는 test_upgrade_creates_all_tables가 본다.
    """
    async with engine.connect() as conn:
        await conn.run_sync(lambda c: require_collation(c, KOREAN_COLLATION))
    assert len(await _table_names(engine)) == 36


async def test_korean_collation_missing(engine: AsyncEngine) -> None:
    """[platform/database-schema] 한국어 정렬 규칙 확인 / 정렬 규칙이 없는 DB"""
    async with engine.connect() as conn:
        with pytest.raises(RuntimeError, match="ko-x-nonexistent-icu"):
            await conn.run_sync(lambda c: require_collation(c, "ko-x-nonexistent-icu"))


async def test_lookup_keys_follow_title(session: AsyncSession, library_a: Tenant) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 찾기 키 열의 자동 계산"""
    book = await add_library_book(session, library_a.id, None, title="데미안", author="헤세")
    assert book["title_jamo_starts"] == jamo_starts("데미안")
    await session.execute(
        text("UPDATE library_books SET title = '최소한의 한국사' WHERE id = :id"),
        {"id": book["id"]},
    )
    changed = await session.scalar(
        text("SELECT title_jamo_starts FROM library_books WHERE id = :id"), {"id": book["id"]}
    )
    assert changed == jamo_starts("최소한의 한국사")
    official = await add_book(session, make_isbn(77), title="싯다르타", author="헤르만 헤세")
    assert official["author_jamo_starts"] == jamo_starts("헤르만 헤세")


async def test_chat_messages_note_column(engine: AsyncEngine) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 대화 메시지의 책 표시 칸"""

    def columns(sync_conn):
        return {c["name"]: c for c in inspect(sync_conn).get_columns("chat_messages")}

    async with engine.connect() as conn:
        found = await conn.run_sync(columns)
    assert found["note"]["nullable"] is True


async def test_chat_messages_book_ids_column(engine: AsyncEngine, migrated_db: str) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 대화 메시지의 책 id 칸"""
    config = alembic_config(migrated_db)
    await asyncio.to_thread(command.downgrade, config, "-1")
    try:
        async with engine.begin() as conn:
            library_id = await conn.scalar(
                text(
                    "INSERT INTO libraries (name, type, default_loan_days) "
                    "VALUES ('책 id 칸 도서관', 'small_library', 14) RETURNING id"
                )
            )
            session_id = uuid.uuid4()
            await conn.execute(
                text(
                    "INSERT INTO chat_sessions (id, library_id, last_active_at) "
                    "VALUES (:id, :library, now())"
                ),
                {"id": session_id, "library": library_id},
            )
            await conn.execute(
                text(
                    "INSERT INTO chat_messages (library_id, session_id, role, content) "
                    "VALUES (:library, :session, 'user', '옛 행')"
                ),
                {"library": library_id, "session": session_id},
            )
    finally:
        await asyncio.to_thread(command.upgrade, config, "head")

    def columns(sync_conn):
        return {c["name"]: c for c in inspect(sync_conn).get_columns("chat_messages")}

    async with engine.begin() as conn:
        found = await conn.run_sync(columns)
        old = await conn.scalar(
            text("SELECT library_book_ids FROM chat_messages WHERE library_id = :id"),
            {"id": library_id},
        )
        await conn.execute(
            text("DELETE FROM chat_sessions WHERE library_id = :id"), {"id": library_id}
        )
        await conn.execute(text("DELETE FROM libraries WHERE id = :id"), {"id": library_id})
    assert found["library_book_ids"]["nullable"] is False
    assert old == []


async def test_members_phone_column(engine: AsyncEngine, migrated_db: str) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 회원 전화번호 칸"""
    config = alembic_config(migrated_db)
    await asyncio.to_thread(command.downgrade, config, "-1")
    try:
        async with engine.begin() as conn:
            library_id = await conn.scalar(
                text(
                    "INSERT INTO libraries (name, type, default_loan_days) "
                    "VALUES ('전화번호 칸 도서관', 'small_library', 14) RETURNING id"
                )
            )
            await conn.execute(
                text(
                    "INSERT INTO members (library_id, member_number, name) "
                    "VALUES (:library, 'M0001', '옛 회원')"
                ),
                {"library": library_id},
            )
    finally:
        await asyncio.to_thread(command.upgrade, config, "head")

    def columns(sync_conn):
        return {c["name"]: c for c in inspect(sync_conn).get_columns("members")}

    async with engine.begin() as conn:
        found = await conn.run_sync(columns)
        old = await conn.scalar(
            text("SELECT phone FROM members WHERE library_id = :id"), {"id": library_id}
        )
        await conn.execute(text("DELETE FROM members WHERE library_id = :id"), {"id": library_id})
        await conn.execute(text("DELETE FROM libraries WHERE id = :id"), {"id": library_id})
    assert found["phone"]["nullable"] is True
    assert old is None


async def test_member_phone_unique_per_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[circulation/members] 전화번호 유일성 / 저장 계층의 중복 거부

    다른 기관의 같은 번호와 번호 없는 회원 여럿은 허용한다.
    """
    await add_member(session, library_a.id, "M0001", phone="01012345678")
    await assert_rejected(
        session,
        "members",
        library_id=library_a.id,
        member_number="M0002",
        name="다른 회원",
        phone="01012345678",
        match="uq_members_library_id_phone",
    )
    await add_member(session, library_b.id, "M0001", phone="01012345678")
    await add_member(session, library_a.id, "M0003")
    await add_member(session, library_a.id, "M0004")


async def test_member_session_deleted_with_member(session: AsyncSession, library_a: Tenant) -> None:
    """[circulation/member-login] 회원을 지우면 세션도 지운다 / 로그인 중인 회원 삭제"""
    member = await add_member(session, library_a.id, "M0001", phone="01012345678")
    staff_session = await session.scalar(
        text("SELECT id FROM staff_sessions WHERE library_id = :id LIMIT 1"),
        {"id": library_a.id},
    )
    await insert(
        session,
        "member_sessions",
        library_id=library_a.id,
        staff_session_id=staff_session,
        member_id=member["id"],
        token_hash="a" * 64,
        expires_at=clock.now(),
    )
    await session.execute(text("DELETE FROM members WHERE id = :id"), {"id": member["id"]})
    left = await session.scalar(
        text("SELECT count(*) FROM member_sessions WHERE member_id = :id"), {"id": member["id"]}
    )
    assert left == 0


async def test_member_session_rejects_member_of_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[platform/database-schema] 기관 간 참조 금지 / 다른 기관 회원으로 회원 세션 직접 저장"""
    member_b = await add_member(session, library_b.id, "M0001", phone="01012345678")
    staff_session = await session.scalar(
        text("SELECT id FROM staff_sessions WHERE library_id = :id LIMIT 1"),
        {"id": library_a.id},
    )
    await assert_rejected(
        session,
        "member_sessions",
        library_id=library_a.id,
        staff_session_id=staff_session,
        member_id=member_b["id"],
        token_hash="b" * 64,
        expires_at=clock.now(),
        match="fk_member_sessions_library_id_member_id_members",
    )


async def test_overdue_notice_template_rules(session: AsyncSession, library_a: Tenant) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 안내문 틀의 저장 계층 규칙"""
    sql = "UPDATE libraries SET overdue_notice_body = :body WHERE id = :id"
    await assert_sql_rejected(
        session, sql, match="overdue_notice_body_length", body="", id=library_a.id
    )
    await assert_sql_rejected(
        session,
        sql,
        error=DBAPIError,
        body="{서명} {반납예정일}" + "가" * 290,
        id=library_a.id,
    )
    await session.execute(text(sql), {"body": None, "id": library_a.id})
    await session.execute(text(sql), {"body": "{서명} {반납예정일}", "id": library_a.id})


# 연체 안내 양식 칸을 만든 마이그레이션(47a98d1cd8dd) 바로 앞 revision
BEFORE_OVERDUE_BODY = "5faa8215618f"


async def _insert_library(conn, name: str) -> int:
    return await conn.scalar(
        text(
            "INSERT INTO libraries (name, type, default_loan_days) "
            "VALUES (:name, 'small_library', 14) RETURNING id"
        ),
        {"name": name},
    )


async def _insert_template(
    conn, library_id: int, body: str, status: str, executed: datetime | None
) -> None:
    await conn.execute(
        text(
            "INSERT INTO overdue_notice_templates (library_id, body, status, executed_at) "
            "VALUES (:library, :body, :status, :executed)"
        ),
        {"library": library_id, "body": body, "status": status, "executed": executed},
    )


async def test_overdue_templates_move_to_library_column(
    engine: AsyncEngine, migrated_db: str
) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 확정 틀을 양식으로 옮김"""
    config = alembic_config(migrated_db)
    await asyncio.to_thread(command.downgrade, config, BEFORE_OVERDUE_BODY)
    try:
        async with engine.begin() as conn:
            library_a = await _insert_library(conn, "틀 옮기기 가 도서관")
            library_b = await _insert_library(conn, "틀 옮기기 나 도서관")
            await _insert_template(
                conn,
                library_a,
                "먼저 {서명} {반납예정일}",
                "confirmed",
                datetime(2026, 11, 1, tzinfo=UTC),
            )
            await _insert_template(
                conn,
                library_a,
                "나중 {서명} {반납예정일}",
                "confirmed",
                datetime(2026, 11, 10, tzinfo=UTC),
            )
            await _insert_template(
                conn, library_a, "대기 {서명} {반납예정일}", "pending_approval", None
            )
            await _insert_template(conn, library_b, "초안 {서명} {반납예정일}", "draft", None)
    finally:
        await asyncio.to_thread(command.upgrade, config, "head")

    async with engine.begin() as conn:
        rows = await conn.execute(
            text("SELECT id, overdue_notice_body FROM libraries WHERE id IN (:a, :b)"),
            {"a": library_a, "b": library_b},
        )
        bodies = {row.id: row.overdue_notice_body for row in rows}
        await conn.execute(
            text("DELETE FROM libraries WHERE id IN (:a, :b)"), {"a": library_a, "b": library_b}
        )
    assert bodies == {library_a: "나중 {서명} {반납예정일}", library_b: None}
    assert "overdue_notice_templates" not in await _table_names(engine)


async def test_overdue_template_migration_downgrade(engine: AsyncEngine, migrated_db: str) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 양식 마이그레이션 되돌리기"""
    config = alembic_config(migrated_db)
    async with engine.begin() as conn:
        library_id = await _insert_library(conn, "양식 되돌리기 도서관")
        await conn.execute(
            text("UPDATE libraries SET overdue_notice_body = :body WHERE id = :id"),
            {"body": "고친 {서명} {반납예정일}", "id": library_id},
        )
    await asyncio.to_thread(command.downgrade, config, BEFORE_OVERDUE_BODY)
    try:
        async with engine.begin() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT body, status, executed_at IS NOT NULL AS executed "
                        "FROM overdue_notice_templates WHERE library_id = :id"
                    ),
                    {"id": library_id},
                )
            ).all()
            columns = await conn.run_sync(
                lambda c: {col["name"] for col in inspect(c).get_columns("libraries")}
            )
            await conn.execute(
                text("DELETE FROM overdue_notice_templates WHERE library_id = :id"),
                {"id": library_id},
            )
    finally:
        await asyncio.to_thread(command.upgrade, config, "head")
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM libraries WHERE id = :id"), {"id": library_id})
    assert [tuple(r) for r in rows] == [("고친 {서명} {반납예정일}", "confirmed", True)]
    assert "overdue_notice_body" not in columns


async def test_book_request_rules(session: AsyncSession, library_a: Tenant) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 희망도서 테이블의 저장 계층 규칙"""
    await assert_rejected(
        session,
        "book_requests",
        library_id=library_a.id,
        title="",
        title_key="x",
        match="title_not_empty",
    )
    await assert_rejected(
        session,
        "book_requests",
        library_id=library_a.id,
        title="작별하지 않는다",
        title_key="작별하지않는다",
        status="ordered",
        match="book_request_status",
    )


async def test_book_request_rejects_member_of_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[platform/database-schema] 기관 간 참조 금지 / 다른 기관 회원으로 희망도서 직접 저장"""
    member_b = await add_member(session, library_b.id, "M0001")
    await assert_rejected(
        session,
        "book_requests",
        library_id=library_a.id,
        member_id=member_b["id"],
        title="작별하지 않는다",
        title_key="작별하지않는다",
        match="fk_book_requests_library_id_member_id_members",
    )


async def test_book_request_open_duplicate_rejected(
    session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 희망도서 테이블의 저장 계층 규칙

    같은 회원의 같은 서명 처리 전 신청은 DB도 하나만 허용한다(동시 요청 방어).
    닫힌 신청은 겹쳐도 된다.
    """
    member = await add_member(session, library_a.id, "M0001")
    values = {
        "library_id": library_a.id,
        "member_id": member["id"],
        "title": "작별하지 않는다",
        "title_key": "작별하지않는다",
    }
    await insert(session, "book_requests", status="closed", **values)
    await insert(session, "book_requests", **values)
    await assert_rejected(
        session, "book_requests", match="uq_book_requests_open_member_title", **values
    )


async def test_book_requests_purchase_request_column(engine: AsyncEngine, migrated_db: str) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 희망도서의 구매 요청서 칸"""
    config = alembic_config(migrated_db)
    await asyncio.to_thread(command.downgrade, config, "-1")
    try:
        async with engine.begin() as conn:
            library_id = await conn.scalar(
                text(
                    "INSERT INTO libraries (name, type, default_loan_days) "
                    "VALUES ('요청서 칸 도서관', 'small_library', 14) RETURNING id"
                )
            )
            await conn.execute(
                text(
                    "INSERT INTO book_requests (library_id, title, title_key) "
                    "VALUES (:library, '옛 신청', '옛신청')"
                ),
                {"library": library_id},
            )
    finally:
        await asyncio.to_thread(command.upgrade, config, "head")

    def columns(sync_conn):
        return {c["name"]: c for c in inspect(sync_conn).get_columns("book_requests")}

    async with engine.begin() as conn:
        found = await conn.run_sync(columns)
        old = await conn.scalar(
            text("SELECT purchase_request_id FROM book_requests WHERE library_id = :id"),
            {"id": library_id},
        )
        await conn.execute(
            text("DELETE FROM book_requests WHERE library_id = :id"), {"id": library_id}
        )
        await conn.execute(text("DELETE FROM libraries WHERE id = :id"), {"id": library_id})
    assert found["purchase_request_id"]["nullable"] is True
    assert old is None


async def test_purchase_request_rules(session: AsyncSession, library_a: Tenant) -> None:
    """[platform/database-schema] 스키마 생성 / 구매 요청서 테이블의 저장 계층 규칙"""
    await assert_rejected(
        session,
        "purchase_requests",
        library_id=library_a.id,
        title="12월 보충 구매",
        status="rejected",
        match="approval_status",
    )
    request = await insert(session, "purchase_requests", library_id=library_a.id, title="요청서")
    item = {
        "library_id": library_a.id,
        "purchase_request_id": request["id"],
        "title": "작별하지 않는다",
        "quantity": 1,
        "reason_kind": "manual",
    }
    await insert(session, "purchase_request_items", position=1, isbn="9788936434120", **item)
    await assert_rejected(
        session,
        "purchase_request_items",
        match="uq_purchase_request_items_request_id_isbn",
        position=2,
        isbn="9788936434120",
        **item,
    )
    await assert_rejected(
        session,
        "purchase_request_items",
        match="quantity_in_range",
        position=3,
        isbn="9788936434137",
        **{**item, "quantity": 0},
    )


async def test_purchase_request_items_reject_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[platform/database-schema] 기관 간 참조 금지 / 다른 기관 요청서로 항목·희망도서 직접 저장

    구매 요청서 항목과 희망도서의 요청서 연결은 같은 기관의 요청서만 가리킨다.
    """
    request = await insert(session, "purchase_requests", library_id=library_a.id, title="요청서")
    await assert_rejected(
        session,
        "purchase_request_items",
        library_id=library_b.id,
        purchase_request_id=request["id"],
        position=1,
        isbn="9788936434120",
        title="작별하지 않는다",
        quantity=1,
        reason_kind="manual",
        match="fk_purchase_request_items_library_id_request_id_requests",
    )
    await assert_rejected(
        session,
        "book_requests",
        library_id=library_b.id,
        purchase_request_id=request["id"],
        title="작별하지 않는다",
        title_key="작별하지않는다",
        match="fk_book_requests_library_id_purchase_request_id_requests",
    )


async def test_downgrade_then_upgrade_again(engine: AsyncEngine, migrated_db: str) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / downgrade 후 재적용"""
    config = alembic_config(migrated_db)
    await asyncio.to_thread(command.downgrade, config, "base")
    assert await _table_names(engine) == set()
    await asyncio.to_thread(command.upgrade, config, "head")
    assert await _table_names(engine) == ALL_TABLES


async def test_models_match_migrations(engine: AsyncEngine) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 모델과 마이그레이션 일치"""

    def diff(sync_conn):
        return compare_metadata(MigrationContext.configure(sync_conn), Base.metadata)

    async with engine.connect() as conn:
        assert await conn.run_sync(diff) == []


async def test_every_table_is_shared_or_tenant(engine: AsyncEngine) -> None:
    """[platform/database-schema] 기관 데이터 테이블 구분 / 구분되지 않은 테이블"""
    groups = [SHARED_TABLES, OPERATOR_TABLES, TENANT_TABLES]
    for i, one in enumerate(groups):
        for other in groups[i + 1 :]:
            assert not one & other, "둘 이상에 속한 테이블이 있다"
    assert await _table_names(engine) == SHARED_TABLES | OPERATOR_TABLES | TENANT_TABLES


async def test_operator_tables_are_not_tenant(engine: AsyncEngine) -> None:
    """[platform/database-schema] 기관 데이터 테이블 구분 / 운영자 테이블은 기관과 무관"""
    assert {"operator_users", "operator_sessions"} == OPERATOR_TABLES

    def collect(sync_conn):
        insp = inspect(sync_conn)
        return {
            table: (
                {c["name"] for c in insp.get_columns(table)},
                {fk["referred_table"] for fk in insp.get_foreign_keys(table)},
            )
            for table in OPERATOR_TABLES
        }

    async with engine.connect() as conn:
        tables = await conn.run_sync(collect)
    for table, (columns, referred) in tables.items():
        assert "library_id" not in columns, table
        assert referred <= OPERATOR_TABLES, f"{table}가 기관 테이블을 가리킨다"


_OPERATOR_USER_INSERT = (
    "INSERT INTO operator_users (login_id, password_hash) VALUES (:login_id, :password_hash)"
)
_OPERATOR_SESSION_INSERT = (
    "INSERT INTO operator_sessions (operator_user_id, token_hash, expires_at) "
    "VALUES (:operator_user_id, :token_hash, now())"
)


async def test_operator_tables_reject_bad_rows(session: AsyncSession) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 운영자 테이블 제약"""
    user = {"login_id": "ops", "password_hash": "x"}
    created = await session.execute(text(_OPERATOR_USER_INSERT + " RETURNING id"), user)
    operator_id = created.scalar_one()
    await assert_sql_rejected(
        session, _OPERATOR_USER_INSERT, match="uq_operator_users_login_id", **user
    )
    await assert_sql_rejected(
        session,
        _OPERATOR_USER_INSERT,
        match="login_id_not_empty",
        **{"login_id": "", "password_hash": "x"},
    )
    token = {"operator_user_id": operator_id, "token_hash": "t1"}
    await session.execute(text(_OPERATOR_SESSION_INSERT), token)
    await assert_sql_rejected(
        session, _OPERATOR_SESSION_INSERT, match="uq_operator_sessions_token_hash", **token
    )
    await assert_sql_rejected(
        session,
        _OPERATOR_SESSION_INSERT,
        match="fk_operator_sessions_operator_user_id_operator_users",
        **{"operator_user_id": operator_id + 100000, "token_hash": "t2"},
    )


async def test_tenant_tables_have_library_id(engine: AsyncEngine) -> None:
    """[platform/database-schema] 기관 데이터 테이블 구분 / library_id 누락"""

    def collect(sync_conn):
        insp = inspect(sync_conn)
        return {
            table: (
                {c["name"]: c for c in insp.get_columns(table)},
                insp.get_foreign_keys(table),
            )
            for table in TENANT_TABLES
        }

    async with engine.connect() as conn:
        tables = await conn.run_sync(collect)
    for table, (columns, fks) in tables.items():
        assert "library_id" in columns, table
        assert columns["library_id"]["nullable"] is False, table
        assert any(
            fk["constrained_columns"] == ["library_id"]
            and fk["referred_table"] == "libraries"
            and fk["referred_columns"] == ["id"]
            for fk in fks
        ), f"{table}에 libraries 외래 키가 없다"


async def test_holding_rejects_library_book_of_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[platform/database-schema] 기관 간 참조 금지 / 다른 기관 도서로 사본 직접 저장"""
    theirs = await add_library_book(session, library_b.id)
    await assert_rejected(
        session,
        "holdings",
        library_id=library_a.id,
        library_book_id=theirs["id"],
        accession_number="A-1",
        acquisition_type="donated",
        match="fk_holdings_library_id_library_book_id",
    )


async def test_audience_rejects_library_book_of_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[platform/database-schema] 기관 간 참조 금지 / 다른 기관 도서로 어린이 구분 직접 저장"""
    theirs = await add_library_book(session, library_b.id)
    await assert_rejected(
        session,
        "library_book_audiences",
        library_id=library_a.id,
        library_book_id=theirs["id"],
        audience="children",
        audience_source="manual",
        match="fk_library_book_audiences_library_id_library_book_id",
    )


async def test_curation_item_rejects_library_book_of_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 큐레이션 포함 도서의 기관"""
    curation = await insert(session, "curations", library_id=library_a.id, title="A 큐레이션")
    theirs = await add_library_book(session, library_b.id)
    await assert_rejected(
        session,
        "curation_items",
        library_id=library_a.id,
        curation_id=curation["id"],
        position=1,
        library_book_id=theirs["id"],
        reason="이유",
        match="fk_curation_items_library_id_library_book_id",
    )


async def test_loan_rejects_holding_of_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[platform/database-schema] 기관 간 참조 금지 / 다른 기관 사본으로 대출 직접 저장"""
    book = await add_library_book(session, library_b.id)
    holding_b = await add_holding(session, library_b.id, book["id"], "EM0001")
    member_a = await add_member(session, library_a.id, "M0001")
    await assert_rejected(
        session,
        "loans",
        library_id=library_a.id,
        holding_id=holding_b["id"],
        member_id=member_a["id"],
        loaned_on=date(2026, 11, 1),
        due_on=date(2026, 11, 15),
        match="fk_loans_library_id_holding_id_holdings",
    )


async def test_loan_rejects_member_of_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[platform/database-schema] 기관 간 참조 금지 / 다른 기관 회원으로 대출 직접 저장"""
    book = await add_library_book(session, library_a.id)
    holding_a = await add_holding(session, library_a.id, book["id"], "EM0001")
    member_b = await add_member(session, library_b.id, "M0001")
    await assert_rejected(
        session,
        "loans",
        library_id=library_a.id,
        holding_id=holding_a["id"],
        member_id=member_b["id"],
        loaned_on=date(2026, 11, 1),
        due_on=date(2026, 11, 15),
        match="fk_loans_library_id_member_id_members",
    )


async def test_step_rejects_run_of_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[platform/database-schema] 기관 간 참조 금지 / 다른 기관 실행으로 단계 직접 저장"""
    run_b = await insert(
        session,
        "agent_runs",
        library_id=library_b.id,
        profile="p",
        profile_version="v1",
        model="m",
        started_at=clock.now(),
    )
    await assert_rejected(
        session,
        "agent_steps",
        library_id=library_a.id,
        run_id=run_b["id"],
        seq=1,
        kind="llm",
        duration_ms=1,
        match="fk_agent_steps_library_id_run_id_agent_runs",
    )


async def _run(session: AsyncSession, library_id: int):
    return await insert(
        session,
        "agent_runs",
        library_id=library_id,
        profile="p",
        profile_version="v1",
        model="m",
        started_at=clock.now(),
    )


async def test_message_rejects_session_of_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[platform/database-schema] 기관 간 참조 금지 / 다른 기관 세션으로 메시지 직접 저장"""
    chat_b = await insert(
        session,
        "chat_sessions",
        id=uuid.uuid4(),
        library_id=library_b.id,
        last_active_at=clock.now(),
    )
    await assert_rejected(
        session,
        "chat_messages",
        library_id=library_a.id,
        session_id=chat_b["id"],
        role="user",
        content="공룡 책",
        match="fk_chat_messages_library_id_session_id_chat_sessions",
    )


async def test_event_rejects_library_book_of_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[platform/database-schema] 기관 간 참조 금지 / 다른 기관 도서로 노출 기록 직접 저장"""
    theirs = await add_library_book(session, library_b.id)
    run_a = await _run(session, library_a.id)
    await assert_rejected(
        session,
        "recommendation_events",
        library_id=library_a.id,
        library_book_id=theirs["id"],
        run_id=run_a["id"],
        position=1,
        was_available=True,
        shown_at=clock.now(),
        match="fk_recommendation_events_library_id_library_book_id",
    )


async def test_event_rejects_run_of_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[platform/database-schema] 기관 간 참조 금지 / 다른 기관 실행으로 노출 기록 직접 저장"""
    ours = await add_library_book(session, library_a.id)
    run_b = await _run(session, library_b.id)
    await assert_rejected(
        session,
        "recommendation_events",
        library_id=library_a.id,
        library_book_id=ours["id"],
        run_id=run_b["id"],
        position=1,
        was_available=True,
        shown_at=clock.now(),
        match="fk_recommendation_events_library_id_run_id_agent_runs",
    )


async def test_guide_tables_reject_bad_rows(session: AsyncSession, library_a: Tenant) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 안내 테이블의 저장 계층 규칙"""
    await assert_rejected(
        session,
        "library_opening_hours",
        library_id=library_a.id,
        weekday=1,
        opens_at=time(18),
        closes_at=time(9),
        match="ck_library_opening_hours_opens_before_closes",
    )
    await insert(session, "library_closures", library_id=library_a.id, closed_on=date(2026, 11, 20))
    await assert_rejected(
        session,
        "library_closures",
        library_id=library_a.id,
        closed_on=date(2026, 11, 20),
        match="uq_library_closures_library_id",
    )


_EMBEDDING_INSERT = (
    "INSERT INTO book_embeddings"
    " (library_id, library_book_id, model_name, text_version, kind, embedding, content_hash)"
    " VALUES (:library_id, :library_book_id, :model_name, 1, :kind,"
    " (:embedding)::text::vector, :hash)"
)


def _vector_text(dim: int) -> str:
    return "[" + ",".join(["0.5"] * dim) + "]"


async def test_embedding_table_rejects_bad_rows(session: AsyncSession, library_a: Tenant) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 임베딩 테이블의 저장 계층 규칙"""
    mine = await add_library_book(session, library_a.id)
    row = {
        "library_id": library_a.id,
        "library_book_id": mine["id"],
        "model_name": "fake",
        "kind": "full",
        "hash": "0" * 64,
    }
    await session.execute(text(_EMBEDDING_INSERT), {**row, "embedding": _vector_text(1024)})
    await assert_sql_rejected(
        session,
        _EMBEDDING_INSERT,
        match="uq_book_embeddings_library_book_model_version_kind",
        **row,
        embedding=_vector_text(1024),
    )
    await assert_sql_rejected(
        session,
        _EMBEDDING_INSERT,
        match="expected 1024 dimensions",
        error=DBAPIError,
        **{**row, "model_name": "other"},
        embedding=_vector_text(3),
    )
    await assert_sql_rejected(
        session,
        _EMBEDDING_INSERT,
        match="ck_book_embeddings_kind_not_empty",
        **{**row, "kind": ""},
        embedding=_vector_text(1024),
    )


async def test_embedding_kinds_coexist(session: AsyncSession, library_a: Tenant) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 종류가 다른 기관 도서 벡터"""
    mine = await add_library_book(session, library_a.id)
    row = {"library_id": library_a.id, "library_book_id": mine["id"], "model_name": "fake"}
    for kind in ("full", "description"):
        await session.execute(
            text(_EMBEDDING_INSERT),
            {**row, "kind": kind, "hash": "0" * 64, "embedding": _vector_text(1024)},
        )
    stored = await session.scalar(
        text("SELECT count(*) FROM book_embeddings WHERE library_book_id = :id"), {"id": mine["id"]}
    )
    assert stored == 2


async def test_embedding_rejects_library_book_of_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[platform/database-schema] 기관 간 참조 금지 / 다른 기관 도서로 임베딩 직접 저장"""
    theirs = await add_library_book(session, library_b.id)
    await assert_sql_rejected(
        session,
        _EMBEDDING_INSERT,
        match="fk_book_embeddings_library_id_library_book_id",
        library_id=library_a.id,
        library_book_id=theirs["id"],
        model_name="fake",
        kind="full",
        hash="0" * 64,
        embedding=_vector_text(1024),
    )


# --- add-official-book-embeddings ---

_OFFICIAL_EMBEDDING_INSERT = (
    "INSERT INTO official_book_embeddings"
    " (book_id, model_name, text_version, kind, embedding, content_hash)"
    " VALUES (:book_id, :model_name, 1, :kind, (:embedding)::text::vector, :hash)"
)


async def test_official_embedding_table_rejects_bad_rows(session: AsyncSession) -> None:
    """[platform/database-schema]
    마이그레이션으로 스키마 생성 / 공식 서지 임베딩 테이블의 저장 계층 규칙
    """
    book = await add_book(session, make_isbn(83))
    row = {"book_id": book["id"], "model_name": "fake", "kind": "full", "hash": "0" * 64}
    await session.execute(
        text(_OFFICIAL_EMBEDDING_INSERT), {**row, "embedding": _vector_text(1024)}
    )
    await assert_sql_rejected(
        session,
        _OFFICIAL_EMBEDDING_INSERT,
        match="uq_official_book_embeddings_book_model_version_kind",
        **row,
        embedding=_vector_text(1024),
    )
    await assert_sql_rejected(
        session,
        _OFFICIAL_EMBEDDING_INSERT,
        match="expected 1024 dimensions",
        error=DBAPIError,
        **{**row, "model_name": "other"},
        embedding=_vector_text(3),
    )
    await assert_sql_rejected(
        session,
        _OFFICIAL_EMBEDDING_INSERT,
        match="fk_official_book_embeddings_book_id_books",
        **{**row, "book_id": book["id"] + 100000},
        embedding=_vector_text(1024),
    )
    await assert_sql_rejected(
        session,
        _OFFICIAL_EMBEDDING_INSERT,
        match="ck_official_book_embeddings_kind_not_empty",
        **{**row, "kind": ""},
        embedding=_vector_text(1024),
    )


async def test_official_embeddings_deleted_with_book(session: AsyncSession) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 공식 서지를 지우면 벡터도 지워짐"""
    book = await add_book(session, make_isbn(84))
    await session.execute(
        text(_OFFICIAL_EMBEDDING_INSERT),
        {
            "book_id": book["id"],
            "model_name": "fake",
            "kind": "full",
            "hash": "0" * 64,
            "embedding": _vector_text(1024),
        },
    )
    await session.execute(text("DELETE FROM books WHERE id = :id"), {"id": book["id"]})
    left = await session.scalar(
        text("SELECT count(*) FROM official_book_embeddings WHERE book_id = :id"),
        {"id": book["id"]},
    )
    assert left == 0


async def test_official_embedding_table_is_shared(engine: AsyncEngine) -> None:
    """[platform/database-schema] 기관 데이터 테이블 구분 / 공식 서지 임베딩 테이블은 기관 공통"""

    def columns(sync_conn):
        found = inspect(sync_conn)
        return (
            {c["name"] for c in found.get_columns("official_book_embeddings")},
            {fk["referred_table"] for fk in found.get_foreign_keys("official_book_embeddings")},
        )

    async with engine.connect() as conn:
        names, referred = await conn.run_sync(columns)
    assert "official_book_embeddings" in SHARED_TABLES
    assert "library_id" not in names
    assert referred == {"books"}


async def test_book_series_keys_default_empty(session: AsyncSession) -> None:
    """[platform/database-schema]
    마이그레이션으로 스키마 생성 / 시리즈 키 없는 공식 서지 직접 저장
    """
    book = await add_book(session, make_isbn(85))
    keys = await session.scalar(
        text("SELECT series_keys FROM books WHERE id = :id"), {"id": book["id"]}
    )
    assert keys == []


# --- add-book-contributors ---

_CONTRIBUTOR_INSERT = (
    "INSERT INTO book_contributors (book_id, position, name, name_key, role) "
    "VALUES (:book_id, :position, :name, :name_key, 'author')"
)


async def test_contributor_table_rejects_bad_rows(session: AsyncSession) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 기여자 테이블의 저장 계층 규칙"""
    book = await add_book(session, make_isbn(81))
    row = {"book_id": book["id"], "position": 0, "name": "김영하", "name_key": "김영하"}
    await session.execute(text(_CONTRIBUTOR_INSERT), row)
    await assert_sql_rejected(
        session, _CONTRIBUTOR_INSERT, match="uq_book_contributors_book_id_position", **row
    )
    await assert_sql_rejected(
        session, _CONTRIBUTOR_INSERT, match="name_not_empty", **{**row, "position": 1, "name": ""}
    )
    await assert_sql_rejected(
        session,
        _CONTRIBUTOR_INSERT,
        match="fk_book_contributors_book_id_books",
        **{**row, "book_id": book["id"] + 100000},
    )


async def test_contributors_deleted_with_book(session: AsyncSession) -> None:
    """[catalog/book-contributors] 공식 서지 기여자 저장 / 공식 서지와 함께 삭제"""
    book = await add_book(session, make_isbn(82))
    await session.execute(
        text(_CONTRIBUTOR_INSERT),
        {"book_id": book["id"], "position": 0, "name": "김영하", "name_key": "김영하"},
    )
    await session.execute(text("DELETE FROM books WHERE id = :id"), {"id": book["id"]})
    left = await session.scalar(
        text("SELECT count(*) FROM book_contributors WHERE book_id = :id"), {"id": book["id"]}
    )
    assert left == 0


async def test_contributor_table_is_shared(engine: AsyncEngine) -> None:
    """[platform/database-schema] 기관 데이터 테이블 구분 / 기여자 테이블은 기관 공통"""

    def columns(sync_conn):
        found = inspect(sync_conn)
        return (
            {c["name"] for c in found.get_columns("book_contributors")},
            {fk["referred_table"] for fk in found.get_foreign_keys("book_contributors")},
        )

    async with engine.connect() as conn:
        names, referred = await conn.run_sync(columns)
    assert "book_contributors" in SHARED_TABLES
    assert "library_id" not in names
    assert referred == {"books"}


async def test_library_book_requires_author_keys(session: AsyncSession, library_a: Tenant) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 저자 키 없는 기관 도서 직접 저장"""
    await assert_rejected(
        session,
        "library_books",
        library_id=library_a.id,
        title="t",
        author="a",
        match="author_keys",
    )
    row = await insert(
        session, "library_books", library_id=library_a.id, title="t", author="a", author_keys=[]
    )
    assert row["author_keys"] == []


async def test_lookup_keys_fullwidth_and_nfd(session: AsyncSession, library_a: Tenant) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 찾기 키 열의 전각·분해형 처리"""
    wide = await add_library_book(session, library_a.id, None, title="ＡＢＣ 살인사건", author="ａ")
    assert wide["title_jamo_starts"] == jamo_starts("ABC 살인사건")
    decomposed = unicodedata.normalize("NFD", "데미안")
    nfd = await add_library_book(session, library_a.id, None, title=decomposed, author="헤세")
    assert nfd["title_jamo_starts"] == jamo_starts("데미안")


async def test_basket_items_rules(session: AsyncSession, library_a: Tenant) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 담은 책 테이블의 저장 계층 규칙"""
    member = await add_member(session, library_a.id, "M0001")
    book = await add_library_book(session, library_a.id)
    values = {
        "library_id": library_a.id,
        "member_id": member["id"],
        "library_book_id": book["id"],
        "added_at": clock.now(),
    }
    await insert(session, "basket_items", **values)
    await assert_rejected(
        session, "basket_items", **values, match="uq_basket_items_library_id_member_id"
    )


async def test_basket_items_reject_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[platform/database-schema] 기관 간 참조 금지 / 다른 기관 회원·도서로 담은 책 직접 저장"""
    member_a = await add_member(session, library_a.id, "M0001")
    member_b = await add_member(session, library_b.id, "M0001")
    book_a = await add_library_book(session, library_a.id)
    book_b = await add_library_book(session, library_b.id)
    await assert_rejected(
        session,
        "basket_items",
        library_id=library_a.id,
        member_id=member_b["id"],
        library_book_id=book_a["id"],
        added_at=clock.now(),
        match="fk_basket_items_library_id_member_id_members",
    )
    await assert_rejected(
        session,
        "basket_items",
        library_id=library_a.id,
        member_id=member_a["id"],
        library_book_id=book_b["id"],
        added_at=clock.now(),
        match="fk_basket_items_library_id_library_book_id_library_books",
    )


async def test_basket_items_deleted_with_member_and_book(
    session: AsyncSession, library_a: Tenant
) -> None:
    """[circulation/member-basket] 회원을 지우면 담은 책도 지운다 / 회원 삭제, 기관 도서 삭제"""
    member = await add_member(session, library_a.id, "M0001")
    book1 = await add_library_book(session, library_a.id)
    book2 = await add_library_book(session, library_a.id, isbn=None, title="다른 책")
    for book in (book1, book2):
        await insert(
            session,
            "basket_items",
            library_id=library_a.id,
            member_id=member["id"],
            library_book_id=book["id"],
            added_at=clock.now(),
        )
    await session.execute(text("DELETE FROM library_books WHERE id = :id"), {"id": book1["id"]})
    left = await session.scalar(text("SELECT count(*) FROM basket_items"))
    assert left == 1
    await session.execute(text("DELETE FROM members WHERE id = :id"), {"id": member["id"]})
    assert await session.scalar(text("SELECT count(*) FROM basket_items")) == 0


async def test_lookup_keys_with_empty_search_path(session: AsyncSession) -> None:
    """[platform/database-schema] 덤프에서 복원 가능 / 검색 경로가 빈 상태의 찾기 키

    pg_restore는 search_path를 비운 채 테이블을 만들고 행을 넣는다. 그때도 생성 열의 함수가
    돌아야 백업이 복원된다.
    """
    title, author = "꼬마 공룡 (개정판) ＡＢＣ", "홍길동 지음"
    await session.execute(text("SET LOCAL search_path = ''"))
    keys = (
        await session.execute(
            text(
                "INSERT INTO public.books (isbn, title, author) VALUES (:isbn, :title, :author)"
                " RETURNING title_jamo_starts, author_jamo_starts"
            ),
            {"isbn": make_isbn(9001), "title": title, "author": author},
        )
    ).one()
    await session.execute(text("SET LOCAL search_path = public"))
    expected = (
        await session.execute(
            text("SELECT ko_jamo_starts(:title), ko_jamo_starts(:author)"),
            {"title": title, "author": author},
        )
    ).one()
    assert tuple(keys) == tuple(expected)
    assert list(keys[0]) == jamo_starts(title)


# 비교용 맞춘 값 열(add-compact-search-columns) 바로 앞 revision
BEFORE_COMPACT_COLUMNS = "c4f81a2d7e55"
BOOK_COMPACT_COLUMNS = {
    "title_compact",
    "subtitle_compact",
    "series_name_compact",
    "author_compact",
    "description_compact",
}
LIBRARY_BOOK_COMPACT_COLUMNS = {"title_compact", "author_compact", "description_compact"}


async def test_compact_columns_follow_value(session: AsyncSession, library_a: Tenant) -> None:
    """[platform/database-schema] 비교용 맞춘 값 열 / 맞춘 값 열의 자동 계산"""
    book = await add_library_book(
        session, library_a.id, None, title="마을 이야기", author="ａ 지음"
    )
    assert book["title_compact"] == compact("마을 이야기")
    assert book["author_compact"] == compact("ａ 지음")
    await session.execute(
        text("UPDATE library_books SET title = 'ＡＢＣ　마을 공룡 이야기' WHERE id = :id"),
        {"id": book["id"]},
    )
    changed = await session.scalar(
        text("SELECT title_compact FROM library_books WHERE id = :id"), {"id": book["id"]}
    )
    assert changed == compact("ＡＢＣ　마을 공룡 이야기") == "abc마을공룡이야기"
    official = await add_book(
        session, make_isbn(78), subtitle="부제 Ｘ", series_name="시리즈 1", description="소개 글"
    )
    assert official["subtitle_compact"] == "부제x"
    assert official["series_name_compact"] == "시리즈1"
    assert official["description_compact"] == "소개글"


async def test_compact_columns_null(session: AsyncSession, library_a: Tenant) -> None:
    """[platform/database-schema] 비교용 맞춘 값 열 / 비어 있는 칸"""
    official = await add_book(session, make_isbn(79))
    assert official["description_compact"] is None
    assert official["subtitle_compact"] is None
    assert official["series_name_compact"] is None
    book = await add_library_book(session, library_a.id, None)
    assert book["description_compact"] is None


async def test_compact_columns_reject_direct_write(
    session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/database-schema] 비교용 맞춘 값 열 / 맞춘 값 열에 직접 쓰기"""
    book = await add_library_book(session, library_a.id, None)
    await assert_sql_rejected(
        session,
        "UPDATE library_books SET title_compact = 'x' WHERE id = :id",
        error=DBAPIError,
        match="title_compact",
        id=book["id"],
    )


async def test_compact_columns_with_empty_search_path(session: AsyncSession) -> None:
    """[platform/database-schema] 비교용 맞춘 값 열 / 검색 경로가 빈 상태의 맞춘 값"""
    title, author = "꼬마 공룡 (개정판) ＡＢＣ", "홍길동\u00a0지음\u200b"
    await session.execute(text("SET LOCAL search_path = ''"))
    row = (
        await session.execute(
            text(
                "INSERT INTO public.books (isbn, title, author, description)"
                " VALUES (:isbn, :title, :author, :description)"
                " RETURNING title_compact, author_compact, description_compact"
            ),
            {"isbn": make_isbn(9002), "title": title, "author": author, "description": title},
        )
    ).one()
    await session.execute(text("SET LOCAL search_path = public"))
    assert tuple(row) == (compact(title), compact(author), compact(title))


async def test_compact_columns_downgrade_then_upgrade(
    engine: AsyncEngine, migrated_db: str
) -> None:
    """[platform/database-schema] 비교용 맞춘 값 열 / 되돌리고 다시 적용"""
    config = alembic_config(migrated_db)
    await asyncio.to_thread(command.downgrade, config, BEFORE_COMPACT_COLUMNS)
    try:
        assert not BOOK_COMPACT_COLUMNS & await _library_columns(engine, "books")
        assert not LIBRARY_BOOK_COMPACT_COLUMNS & await _library_columns(engine, "library_books")
        async with engine.begin() as conn:
            assert await conn.scalar(text("SELECT to_regproc('ko_compact')")) is None
            book = await add_book(conn, make_isbn(9003), title="ＡＢＣ 살인 사건")
    finally:
        await asyncio.to_thread(command.upgrade, config, "head")
    assert await _library_columns(engine, "books") >= BOOK_COMPACT_COLUMNS
    assert await _library_columns(engine, "library_books") >= LIBRARY_BOOK_COMPACT_COLUMNS
    async with engine.begin() as conn:
        filled = await conn.scalar(
            text("SELECT title_compact FROM books WHERE id = :id"), {"id": book["id"]}
        )
        await conn.execute(text("DELETE FROM books WHERE id = :id"), {"id": book["id"]})
    assert filled == "abc살인사건"


# 운영 방식을 없앤 마이그레이션(remove-loan-mode) 바로 앞 revision
BEFORE_REMOVE_LOAN_MODE = "47a98d1cd8dd"


async def _library_columns(engine: AsyncEngine, table: str) -> set[str]:
    async with engine.connect() as conn:
        return await conn.run_sync(lambda c: {col["name"] for col in inspect(c).get_columns(table)})


async def test_loan_mode_columns_removed(engine: AsyncEngine) -> None:
    """[library/libraries] 기관 정보 (운영 방식 칸과 사본의 대출 상태 갱신 시각 칸이 없다)"""
    assert "loan_mode" not in await _library_columns(engine, "libraries")
    assert "last_synced_at" not in await _library_columns(engine, "holdings")


async def test_remove_loan_mode_releases_orphan_loans(
    engine: AsyncEngine, migrated_db: str
) -> None:
    """[library/libraries] 기관 정보 (마이그레이션: 갈 곳 없는 대출 중 사본만 대출 가능)

    예전 외부 대출 기관에서 반납 안 된 대출 행이 없는 대출 중 사본만 바꾼다.

    design D1. 대출 행이 있는 사본과 자체 대출 기관(실험용 도서처럼)의 사본은 그대로다.
    """
    config = alembic_config(migrated_db)
    await asyncio.to_thread(command.downgrade, config, BEFORE_REMOVE_LOAN_MODE)
    try:
        async with engine.begin() as conn:
            external = await add_library(conn, name="옛 외부 대출 도서관", loan_mode="external")
            internal = await add_library(conn, name="옛 자체 대출 도서관", loan_mode="internal")
            ids = {}
            for library, keys in ((external, ("orphan", "loaned", "lost")), (internal, ("own",))):
                book = await add_library_book(conn, library["id"], None)
                for key in keys:
                    status = "lost" if key == "lost" else "on_loan"
                    holding = await add_holding(
                        conn, library["id"], book["id"], f"MIG-{key}", status=status
                    )
                    ids[key] = holding
            member = await add_member(conn, external["id"], "MIG-1")
            await add_loan(conn, ids["loaned"], member)
    finally:
        await asyncio.to_thread(command.upgrade, config, "head")

    async with engine.begin() as conn:
        rows = await conn.execute(
            text(
                "SELECT accession_number, status FROM holdings WHERE accession_number LIKE 'MIG-%'"
            )
        )
        statuses = {row.accession_number: row.status for row in rows}
        library_ids = {"a": external["id"], "b": internal["id"]}
        for table in ("loans", "members", "holdings", "library_books"):
            await conn.execute(
                text(f"DELETE FROM {table} WHERE library_id IN (:a, :b)"), library_ids
            )
        await conn.execute(text("DELETE FROM libraries WHERE id IN (:a, :b)"), library_ids)
    assert statuses == {
        "MIG-orphan": "available",
        "MIG-loaned": "on_loan",
        "MIG-lost": "lost",
        "MIG-own": "on_loan",
    }


# --- 연체 문자(add-overdue-message-send) ---

BEFORE_OVERDUE_MESSAGES = "f1a2c3d4e5b6"


async def _batch(session: AsyncSession, library_id: int, status: str = "pending_approval"):
    return await insert(
        session,
        "overdue_message_batches",
        library_id=library_id,
        status=status,
        body="{서명} {반납예정일}",
        target_date=date(2026, 12, 11),
        sender="fake",
    )


async def _loan(session: AsyncSession, library_id: int, accession: str = "S0001"):
    book = await add_library_book(session, library_id, None, title="문자 책")
    holding = await add_holding(session, library_id, book["id"], accession)
    member = await add_member(session, library_id, f"M{accession}")
    return await add_loan(session, holding, member)


async def test_overdue_message_tables_rules(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 /
    연체 문자 테이블의 저장 계층 규칙"""
    batch = await _batch(session, library_a.id)
    for status in ("pending_approval", "approved"):
        await assert_rejected(
            session,
            "overdue_message_batches",
            library_id=library_a.id,
            status=status,
            body="{서명}",
            target_date=date(2026, 12, 11),
            sender="fake",
            match="uq_overdue_message_batches_open",
        )
    # 다른 기관과 끝난 묶음은 막지 않는다
    await _batch(session, library_b.id)
    await _batch(session, library_a.id, "confirmed")

    loan = await _loan(session, library_a.id)
    values = {"library_id": library_a.id, "batch_id": batch["id"], "loan_id": loan["id"]}
    await insert(session, "overdue_messages", **values)
    await assert_rejected(
        session, "overdue_messages", **values, match="uq_overdue_messages_batch_id_loan_id"
    )
    await session.execute(
        text("DELETE FROM overdue_message_batches WHERE id = :id"), {"id": batch["id"]}
    )
    assert await session.scalar(text("SELECT count(*) FROM overdue_messages")) == 0


async def test_overdue_message_tables_have_no_member_columns(engine: AsyncEngine) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 연체 문자 테이블에 회원 칸 없음"""

    def columns(sync_conn, table):
        return {c["name"] for c in inspect(sync_conn).get_columns(table)}

    async with engine.connect() as conn:
        batches = await conn.run_sync(columns, "overdue_message_batches")
        messages = await conn.run_sync(columns, "overdue_messages")
    assert messages == {
        "id",
        "library_id",
        "batch_id",
        "loan_id",
        "status",
        "reason",
        "attempted_at",
    }
    for name in batches | messages:
        assert not any(word in name for word in ("member", "phone_number", "text", "message_body"))
    assert "name" not in batches and "phone" not in batches


async def test_existing_members_have_opt_out_off(engine: AsyncEngine, migrated_db: str) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 기존 회원의 수신 거부 칸"""
    config = alembic_config(migrated_db)
    await asyncio.to_thread(command.downgrade, config, BEFORE_OVERDUE_MESSAGES)
    try:
        async with engine.begin() as conn:
            library_id = await conn.scalar(
                text(
                    "INSERT INTO libraries (name, type, default_loan_days) "
                    "VALUES ('수신 거부 칸 도서관', 'small_library', 14) RETURNING id"
                )
            )
            await conn.execute(
                text(
                    "INSERT INTO members (library_id, member_number, name) "
                    "VALUES (:library, 'M0001', '옛 회원')"
                ),
                {"library": library_id},
            )
    finally:
        await asyncio.to_thread(command.upgrade, config, "head")
    async with engine.begin() as conn:
        value = await conn.scalar(
            text("SELECT message_opt_out FROM members WHERE library_id = :id"), {"id": library_id}
        )
        await conn.execute(text("DELETE FROM members WHERE library_id = :id"), {"id": library_id})
        await conn.execute(text("DELETE FROM libraries WHERE id = :id"), {"id": library_id})
    assert value is False


async def test_overdue_messages_reject_other_library_loan(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[platform/database-schema] 기관 간 참조 금지 / 다른 기관 대출로 연체 문자 직접 저장"""
    batch = await _batch(session, library_a.id)
    loan_b = await _loan(session, library_b.id)
    await assert_rejected(
        session,
        "overdue_messages",
        library_id=library_a.id,
        batch_id=batch["id"],
        loan_id=loan_b["id"],
        match="fk_overdue_messages_library_id_loan_id_loans",
    )


# --- 전국 인기 순위 ---

_POPULAR_INSERT = (
    "INSERT INTO national_popular_loans (age_group, rank, isbn, loan_count, received_on)"
    " VALUES (:age_group, :rank, :isbn, 10, '2026-12-17')"
)


async def test_national_popular_loans_reject_bad_rows(session: AsyncSession) -> None:
    """[catalog/national-popular-loans] 전국 인기 순위 저장 / 저장 계층 규칙"""
    good = {"age_group": "all", "rank": 1, "isbn": make_isbn(501)}
    await session.execute(text(_POPULAR_INSERT), good)
    # 다른 묶음에는 같은 순위와 같은 ISBN이 있을 수 있다
    await session.execute(text(_POPULAR_INSERT), {**good, "age_group": "children"})
    for change, constraint in (
        ({"isbn": make_isbn(502)}, "pk_national_popular_loans"),
        ({"rank": 2}, "uq_national_popular_loans_age_group_isbn"),
        ({"rank": 0, "isbn": make_isbn(503)}, "ck_national_popular_loans_rank_positive"),
        ({"rank": 3, "isbn": "97911000005"}, "ck_national_popular_loans_isbn_format"),
        ({"age_group": "teen"}, "ck_national_popular_loans_loan_age_group"),
    ):
        await assert_sql_rejected(session, _POPULAR_INSERT, match=constraint, **{**good, **change})


async def test_national_popular_loans_table_is_shared(engine: AsyncEngine) -> None:
    """[platform/database-schema] 기관 데이터 테이블 구분 / 전국 인기 순위는 기관 공통

    [catalog/national-popular-loans] 전국 인기 순위 저장 / 저장하는 값 (열)
    """

    def columns(sync_conn):
        found = inspect(sync_conn)
        return (
            {c["name"] for c in found.get_columns("national_popular_loans")},
            found.get_foreign_keys("national_popular_loans"),
        )

    async with engine.connect() as conn:
        names, foreign_keys = await conn.run_sync(columns)
    assert "national_popular_loans" in SHARED_TABLES
    assert names == {"age_group", "rank", "isbn", "loan_count", "received_on"}
    assert foreign_keys == []
