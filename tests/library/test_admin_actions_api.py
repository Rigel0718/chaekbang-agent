"""작업 요청 API (library/admin-actions)."""

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.library.models.catalog import HoldingStatus
from app.library.services import admin_actions as svc
from app.main import app
from tests.conftest import Tenant, make_client
from tests.helpers import add_holding, add_library_book, add_loan, add_member, fetch
from tests.operator.helpers import add_operator, add_operator_session

READ_KEYS = {
    "id",
    "kind",
    "status",
    "title",
    "accession_number",
    "expected_status",
    "target_status",
    "closes_loan",
    "created_at",
    "expires_at",
    "executed_at",
    "cancelled_at",
}


async def _action(session: AsyncSession, library_id: int, accession: str = "A0001", **values):
    book = await add_library_book(session, library_id, None, title="API 작업 책")
    holding = await add_holding(session, library_id, book["id"], accession, **values)
    action = await svc.propose_holding_status(session, library_id, accession, HoldingStatus.DAMAGED)
    return holding, action


async def test_read(admin_client: AsyncClient, session: AsyncSession, library_a: Tenant) -> None:
    """[library/admin-actions] 작업 요청 API / 읽기"""
    _, action = await _action(session, library_a.id)
    res = await admin_client.get(f"/admin-actions/{action.id}")
    assert res.status_code == 200
    body = res.json()
    assert set(body) == READ_KEYS
    assert body["title"] == "API 작업 책"
    assert body["accession_number"] == "A0001"
    assert body["expected_status"] == "available"
    assert body["target_status"] == "damaged"
    assert body["closes_loan"] is False
    assert body["status"] == "proposed"


async def test_confirm_and_cancel(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/admin-actions] 작업 확인과 실행 / 훼손 실행(REST), 작업 취소(REST)"""
    holding, action = await _action(session, library_a.id)
    res = await admin_client.post(f"/admin-actions/{action.id}/confirm")
    assert res.status_code == 200
    assert res.json()["status"] == "executed"
    assert (await fetch(session, "holdings", holding["id"]))["status"] == "damaged"
    assert (await admin_client.post(f"/admin-actions/{action.id}/cancel")).status_code == 409

    _, other = await _action(session, library_a.id, "A0002")
    res = await admin_client.post(f"/admin-actions/{other.id}/cancel")
    assert res.status_code == 200
    assert res.json()["status"] == "cancelled"


async def test_only_three_routes() -> None:
    """[library/admin-actions] 작업 요청 API / 만드는 경로 없음"""
    routes = {
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        if path.startswith("/admin-actions")
        for method in operations
    }
    assert routes == {
        ("GET", "/admin-actions/{action_id}"),
        ("POST", "/admin-actions/{action_id}/confirm"),
        ("POST", "/admin-actions/{action_id}/cancel"),
    }


async def test_kiosk_forbidden(
    kiosk_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/admin-actions] 작업 요청의 권한과 기관 범위 / 키오스크 토큰"""
    holding, action = await _action(session, library_a.id)
    assert (await kiosk_client.post(f"/admin-actions/{action.id}/confirm")).status_code == 403
    assert (await kiosk_client.get(f"/admin-actions/{action.id}")).status_code == 403
    row = await fetch(session, "admin_actions", action.id)
    assert row["status"] == "proposed"
    assert (await fetch(session, "holdings", holding["id"]))["status"] == "available"


async def test_no_token_and_operator(
    client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/admin-actions] 작업 요청의 권한과 기관 범위 / 토큰 없음·운영자 토큰 401"""
    _, action = await _action(session, library_a.id)
    assert (await client.post(f"/admin-actions/{action.id}/confirm")).status_code == 401
    operator = await add_operator(session, "ops")
    token = await add_operator_session(session, operator)
    async with make_client(token) as operator_client:
        res = await operator_client.post(f"/admin-actions/{action.id}/confirm")
    assert res.status_code == 401


async def test_other_library(
    admin_client: AsyncClient, session: AsyncSession, library_b: Tenant
) -> None:
    """[library/admin-actions] 작업 요청의 권한과 기관 범위 / 다른 기관"""
    holding, action = await _action(session, library_b.id, "B0001")
    assert (await admin_client.get(f"/admin-actions/{action.id}")).status_code == 404
    assert (await admin_client.post(f"/admin-actions/{action.id}/confirm")).status_code == 404
    assert (await admin_client.post(f"/admin-actions/{action.id}/cancel")).status_code == 404
    assert (await fetch(session, "holdings", holding["id"]))["status"] == "available"


async def test_no_member_values(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/admin-actions] 작업 요청의 상태 / 회원 값 없음"""
    book = await add_library_book(session, library_a.id, None, title="잃어버린 책")
    holding = await add_holding(session, library_a.id, book["id"], "L0001")
    member = await add_member(
        session, library_a.id, "CANARY0001", name="카나리아회원", phone="01099990000"
    )
    await add_loan(session, holding, member)
    action = await svc.propose_holding_status(session, library_a.id, "L0001", HoldingStatus.LOST)
    confirmed = await admin_client.post(f"/admin-actions/{action.id}/confirm")
    read = await admin_client.get(f"/admin-actions/{action.id}")
    row = (
        (
            await session.execute(
                text("SELECT * FROM admin_actions WHERE id = :id"), {"id": action.id}
            )
        )
        .mappings()
        .one()
    )
    for blob in (confirmed.text, read.text, str(dict(row))):
        for value in ("카나리아회원", "CANARY0001", "01099990000"):
            assert value not in blob
    assert confirmed.json()["closes_loan"] is True
