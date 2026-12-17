"""[platform/operator-dashboard] 현황 API는 읽기만 하고 운영자만 쓴다."""

import json

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.models import Base
from tests.conftest import Tenant
from tests.helpers import (
    add_holding,
    add_library_book,
    add_loan,
    add_member,
    add_staff,
    insert,
)
from tests.operator.dashboard_helpers import add_run, kst

PATHS = ["/operator/libraries", "/operator/catalog", "/operator/agents"]
SECRETS = ["김회원", "01012345678", "010-1234-5678", "M0001", "비밀희망도서", "a-admin", "a-kiosk"]


async def _fill_library(session: AsyncSession, library: Tenant) -> None:
    member = await add_member(session, library.id, "M0001", "김회원", "01012345678")
    book = await add_library_book(session, library.id)
    holding = await add_holding(session, library.id, book["id"], "R-1")
    await add_loan(session, holding, member)
    await insert(
        session,
        "book_requests",
        library_id=library.id,
        member_id=member["id"],
        title="비밀희망도서",
        title_key="비밀희망도서",
    )
    await add_run(session, library.id, started_at=kst(2026, 12, 9))


async def test_no_member_values(
    fixed_today: None, operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 현황 API는 읽기만 하고 운영자만 쓴다 / 회원 값 없음"""
    await _fill_library(session, library_a)
    for path in PATHS:
        res = await operator_client.get(path)
        assert res.status_code == 200, path
        body = json.dumps(res.json(), ensure_ascii=False)
        for secret in SECRETS:
            assert secret not in body, (path, secret)


async def _row_counts(session: AsyncSession) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in sorted(Base.metadata.tables):
        counts[table] = await session.scalar(text(f"SELECT count(*) FROM {table}"))
    return counts


async def test_read_only(
    fixed_today: None, operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 현황 API는 읽기만 하고 운영자만 쓴다 / 읽기만 함"""
    await _fill_library(session, library_a)
    await add_staff(session, library_a.id, "a-extra", role="admin")
    before = await _row_counts(session)
    for path in PATHS:
        assert (await operator_client.get(path)).status_code == 200
    assert await _row_counts(session) == before


def test_no_write_paths() -> None:
    """[platform/operator-dashboard] 현황 API는 읽기만 하고 운영자만 쓴다 / 쓰기 경로 없음"""
    writes = {
        (method, path)
        for path, item in app.openapi()["paths"].items()
        if path.startswith("/operator")
        for method in item
        if method != "get"
    }
    assert writes == {
        ("post", "/operator/auth/login"),
        ("post", "/operator/auth/logout"),
        ("post", "/operator/popular-books/refresh"),
    }
