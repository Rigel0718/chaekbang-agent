"""[platform/operator-dashboard] 기간, 기관 현황."""

from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import Tenant
from tests.helpers import add_holding, add_library_book, add_loan, add_member, add_staff
from tests.operator.dashboard_helpers import TODAY, add_run, kst


async def _libraries(client: AsyncClient, period: str | None = None) -> dict:
    res = await client.get("/operator/libraries", params={"period": period} if period else {})
    assert res.status_code == 200, res.text
    return res.json()


def _row(body: dict, library: Tenant) -> dict:
    return next(row for row in body["libraries"] if row["library_id"] == library.id)


async def test_default_period(fixed_today: None, operator_client: AsyncClient) -> None:
    """[platform/operator-dashboard] 기간 / 기본 기간"""
    body = await _libraries(operator_client)
    assert (body["period"], body["start_date"], body["end_date"]) == (
        "7d",
        "2026-12-04",
        "2026-12-10",
    )
    month = await _libraries(operator_client, "30d")
    assert (month["start_date"], month["end_date"]) == ("2026-11-11", "2026-12-10")


async def test_bad_period(fixed_today: None, operator_client: AsyncClient) -> None:
    """[platform/operator-dashboard] 기간 / 틀린 기간"""
    for path in ("/operator/libraries", "/operator/agents"):
        assert (await operator_client.get(path, params={"period": "90d"})).status_code == 422


async def test_period_boundary(
    fixed_today: None, operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 기간 / 기간 경계 (기관 시간대 자정)"""
    await add_run(session, library_a.id, started_at=kst(2026, 12, 3, 23, 59))
    await add_run(session, library_a.id, started_at=kst(2026, 12, 4, 0, 0))
    body = await _libraries(operator_client)
    assert _row(body, library_a)["runs"] == 1
    agents = (await operator_client.get("/operator/agents")).json()
    assert agents["profiles"][0]["run_count"] == 1


async def test_two_libraries(
    fixed_today: None,
    operator_client: AsyncClient,
    session: AsyncSession,
    library_a: Tenant,
    library_b: Tenant,
) -> None:
    """[platform/operator-dashboard] 기관 현황 / 두 기관"""
    book = await add_library_book(session, library_a.id)
    h1 = await add_holding(session, library_a.id, book["id"], "R-1")
    h2 = await add_holding(session, library_a.id, book["id"], "R-2")
    await add_holding(session, library_a.id, book["id"], "R-3", status="withdrawn")
    m1 = await add_member(session, library_a.id, "M1", "가", "01000000001")
    m2 = await add_member(session, library_a.id, "M2", "나", "01000000002")
    # 기간 안 대출 둘(하나는 연체), 기간 밖 대출 하나(이미 반납)
    await add_loan(session, h1, m1, loaned_on=date(2026, 12, 5), due_on=date(2026, 12, 8))
    await add_loan(session, h2, m2, loaned_on=date(2026, 12, 6), due_on=date(2026, 12, 20))
    await add_loan(
        session,
        h1,
        m2,
        loaned_on=date(2026, 12, 1),
        due_on=date(2026, 12, 3),
        returned_on=date(2026, 12, 2),
    )
    await add_run(session, library_a.id, started_at=kst(2026, 12, 9))
    body = await _libraries(operator_client)
    a, b = _row(body, library_a), _row(body, library_b)
    assert (a["holdings"], a["members"], a["loans"], a["overdue_loans"]) == (2, 2, 2, 1)
    assert a["runs"] == 1
    assert a["last_loan_on"] == "2026-12-06"
    assert a["last_run_at"] is not None
    assert (b["holdings"], b["members"], b["loans"], b["overdue_loans"], b["runs"]) == (0,) * 5
    assert b["last_run_at"] is None and b["last_loan_on"] is None
    assert [row["library_id"] for row in body["libraries"]] == sorted(
        row["library_id"] for row in body["libraries"]
    )


async def test_staff_account_counts(
    fixed_today: None, operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 기관 현황 / 직원 계정 수"""
    await add_staff(session, library_a.id, "a-stopped", role="admin", is_active=False)
    row = _row(await _libraries(operator_client), library_a)
    assert (row["admin_accounts"], row["kiosk_accounts"]) == (1, 1)


async def test_loan_outside_period(
    fixed_today: None, operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 기관 현황 / 기간 밖 대출"""
    book = await add_library_book(session, library_a.id)
    holding = await add_holding(session, library_a.id, book["id"], "R-1")
    member = await add_member(session, library_a.id, "M1", "가", "01000000001")
    before = TODAY - timedelta(days=7)
    await add_loan(
        session,
        holding,
        member,
        loaned_on=before,
        due_on=before + timedelta(days=14),
        returned_on=before + timedelta(days=1),
    )
    row = _row(await _libraries(operator_client), library_a)
    assert row["loans"] == 0
    assert row["last_loan_on"] == before.isoformat()


@pytest.mark.parametrize("path", ["/operator/libraries", "/operator/catalog", "/operator/agents"])
async def test_requires_operator(_app: None, library_a: Tenant, path: str) -> None:
    """[platform/operator-auth] 운영자 토큰 검증과 로그아웃 / 직원 토큰으로 운영자 API"""
    from tests.conftest import make_client

    async with make_client() as anonymous:
        assert (await anonymous.get(path)).status_code == 401
    async with make_client(library_a.admin_token) as staff:
        assert (await staff.get(path)).status_code == 401
