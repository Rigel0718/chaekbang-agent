"""작업 요청 service (library/admin-actions)."""

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.errors import ConflictError, NotFoundError
from app.library.models.action import ActionState
from app.library.models.catalog import HoldingStatus
from app.library.services import admin_actions as svc
from app.library.services import holdings as holdings_svc
from app.library.services import loans as loans_svc
from tests.conftest import Tenant
from tests.helpers import (
    add_holding,
    add_library_book,
    add_loan,
    add_member,
    assert_sql_rejected,
    fetch,
)

LOST, DAMAGED, WITHDRAWN = HoldingStatus.LOST, HoldingStatus.DAMAGED, HoldingStatus.WITHDRAWN


async def _copy(session: AsyncSession, library_id: int, accession: str = "A0001", **values):
    book = await add_library_book(session, library_id, None, title="작업 테스트 책")
    return await add_holding(session, library_id, book["id"], accession, **values)


async def _on_loan(session: AsyncSession, library_id: int, accession: str = "A0001"):
    holding = await _copy(session, library_id, accession)
    member = await add_member(session, library_id, "M0001")
    loan = await add_loan(session, holding, member)
    return holding, loan


async def _count(session: AsyncSession) -> int:
    return await session.scalar(text("SELECT count(*) FROM admin_actions"))


async def _holding_status(session: AsyncSession, holding_id: int) -> str:
    return (await fetch(session, "holdings", holding_id))["status"]


# --- 작업 요청의 상태 ---


async def test_status_values_only(session: AsyncSession, library_a: Tenant) -> None:
    """[library/admin-actions] 작업 요청의 상태 / 정한 상태만"""
    await _copy(session, library_a.id)
    action = await svc.propose_holding_status(session, library_a.id, "A0001", DAMAGED)
    await assert_sql_rejected(
        session,
        "UPDATE admin_actions SET status = 'approved' WHERE id = :id",
        id=action.id,
    )


async def test_expired_on_read(
    session: AsyncSession, library_a: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """[library/admin-actions] 작업 요청의 상태 / 만료로 보임"""
    await _copy(session, library_a.id)
    action = await svc.propose_holding_status(session, library_a.id, "A0001", DAMAGED)
    later = clock.now() + timedelta(minutes=10, seconds=1)
    monkeypatch.setattr(clock, "now", lambda: later)
    assert (await svc.get_action(session, library_a.id, action.id)).status == ActionState.EXPIRED


# --- 사본 상태 작업 제안 ---


async def test_propose_damaged(session: AsyncSession, library_a: Tenant) -> None:
    """[library/admin-actions] 사본 상태 작업 제안 / 훼손 제안"""
    holding = await _copy(session, library_a.id)
    action = await svc.propose_holding_status(session, library_a.id, " A0001 ", DAMAGED)
    assert action.status == ActionState.PROPOSED
    assert action.target_status == DAMAGED
    assert action.expected_status == HoldingStatus.AVAILABLE
    assert action.title == "작업 테스트 책"
    assert action.expires_at - action.created_at == svc.ACTION_TTL
    assert await _holding_status(session, holding["id"]) == "available"


async def test_propose_unknown_accession(session: AsyncSession, library_a: Tenant) -> None:
    """[library/admin-actions] 사본 상태 작업 제안 / 없는 등록번호"""
    with pytest.raises(NotFoundError):
        await svc.propose_holding_status(session, library_a.id, "NOPE1", LOST)
    assert await _count(session) == 0


async def test_propose_other_library_accession(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[library/admin-actions] 사본 상태 작업 제안 / 다른 기관의 등록번호"""
    await _copy(session, library_b.id, "B0001")
    with pytest.raises(NotFoundError) as other:
        await svc.propose_holding_status(session, library_a.id, "B0001", LOST)
    with pytest.raises(NotFoundError) as missing:
        await svc.propose_holding_status(session, library_a.id, "NOPE1", LOST)
    assert str(other.value).replace("B0001", "X") == str(missing.value).replace("NOPE1", "X")
    assert await _count(session) == 0


async def test_propose_same_status(session: AsyncSession, library_a: Tenant) -> None:
    """[library/admin-actions] 사본 상태 작업 제안 / 이미 그 상태"""
    await _copy(session, library_a.id, status="lost")
    with pytest.raises(ConflictError):
        await svc.propose_holding_status(session, library_a.id, "A0001", LOST)
    assert await _count(session) == 0


@pytest.mark.parametrize("target", [DAMAGED, WITHDRAWN])
async def test_propose_on_loan_damaged(
    session: AsyncSession, library_a: Tenant, target: HoldingStatus
) -> None:
    """[library/admin-actions] 사본 상태 작업 제안 / 대출 중 훼손"""
    await _on_loan(session, library_a.id)
    with pytest.raises(ConflictError, match="먼저 반납"):
        await svc.propose_holding_status(session, library_a.id, "A0001", target)
    assert await _count(session) == 0


async def test_propose_on_loan_lost(session: AsyncSession, library_a: Tenant) -> None:
    """[library/admin-actions] 사본 상태 작업 제안 / 대출 중 분실"""
    holding, loan = await _on_loan(session, library_a.id)
    action = await svc.propose_holding_status(session, library_a.id, "A0001", LOST)
    assert action.closes_loan is True
    assert action.expected_status == HoldingStatus.ON_LOAN
    assert await _holding_status(session, holding["id"]) == "on_loan"
    assert (await fetch(session, "loans", loan["id"]))["returned_on"] is None


# --- 작업 확인과 실행 ---


async def test_confirm_damaged(session: AsyncSession, library_a: Tenant) -> None:
    """[library/admin-actions] 작업 확인과 실행 / 훼손 실행"""
    holding = await _copy(session, library_a.id)
    action = await svc.propose_holding_status(session, library_a.id, "A0001", DAMAGED)
    done = await svc.confirm_action(session, library_a.id, action.id, library_a.admin["id"])
    assert done.status == ActionState.EXECUTED
    assert done.executed_at is not None
    assert await _holding_status(session, holding["id"]) == "damaged"
    row = await fetch(session, "admin_actions", action.id)
    assert row["executed_by"] == library_a.admin["id"]


async def test_confirm_withdrawn(session: AsyncSession, library_a: Tenant) -> None:
    """[library/admin-actions] 작업 확인과 실행 / 제적 실행"""
    holding = await _copy(session, library_a.id)
    action = await svc.propose_holding_status(session, library_a.id, "A0001", WITHDRAWN)
    await svc.confirm_action(session, library_a.id, action.id, library_a.admin["id"])
    assert await _holding_status(session, holding["id"]) == "withdrawn"
    listed, _ = await holdings_svc.list_holdings(session, library_a.id, limit=50, offset=0)
    assert holding["id"] not in {h.id for h in listed}


async def test_confirm_lost_on_loan(session: AsyncSession, library_a: Tenant) -> None:
    """[library/admin-actions] 작업 확인과 실행 / 대출 중 분실 실행"""
    holding, loan = await _on_loan(session, library_a.id)
    action = await svc.propose_holding_status(session, library_a.id, "A0001", LOST)
    await svc.confirm_action(session, library_a.id, action.id, library_a.admin["id"])
    assert await _holding_status(session, holding["id"]) == "lost"
    assert (await fetch(session, "loans", loan["id"]))["returned_on"] == clock.today()
    open_loans = await session.scalar(
        text("SELECT count(*) FROM loans WHERE holding_id = :id AND returned_on IS NULL"),
        {"id": holding["id"]},
    )
    assert open_loans == 0


async def test_confirm_after_return(session: AsyncSession, library_a: Tenant) -> None:
    """[library/admin-actions] 작업 확인과 실행 / 제안 뒤 반납됨"""
    holding, _ = await _on_loan(session, library_a.id)
    action = await svc.propose_holding_status(session, library_a.id, "A0001", LOST)
    await loans_svc.return_loan(session, library_a.id, "A0001")
    with pytest.raises(ConflictError):
        await svc.confirm_action(session, library_a.id, action.id, library_a.admin["id"])
    assert await _holding_status(session, holding["id"]) == "available"
    assert (await svc.get_action(session, library_a.id, action.id)).status == ActionState.PROPOSED


async def test_confirm_expired(
    session: AsyncSession, library_a: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """[library/admin-actions] 작업 확인과 실행 / 만료 뒤 확인"""
    holding = await _copy(session, library_a.id)
    action = await svc.propose_holding_status(session, library_a.id, "A0001", DAMAGED)
    later = clock.now() + timedelta(minutes=10, seconds=1)
    monkeypatch.setattr(clock, "now", lambda: later)
    with pytest.raises(ConflictError, match="만료"):
        await svc.confirm_action(session, library_a.id, action.id, library_a.admin["id"])
    assert await _holding_status(session, holding["id"]) == "available"


# --- 작업 취소 ---


async def test_cancel(session: AsyncSession, library_a: Tenant) -> None:
    """[library/admin-actions] 작업 취소 / 취소"""
    holding = await _copy(session, library_a.id)
    action = await svc.propose_holding_status(session, library_a.id, "A0001", DAMAGED)
    cancelled = await svc.cancel_action(session, library_a.id, action.id)
    assert cancelled.status == ActionState.CANCELLED
    assert cancelled.cancelled_at is not None
    assert await _holding_status(session, holding["id"]) == "available"
    with pytest.raises(ConflictError):
        await svc.confirm_action(session, library_a.id, action.id, library_a.admin["id"])


async def test_cancel_after_execute(session: AsyncSession, library_a: Tenant) -> None:
    """[library/admin-actions] 작업 취소 / 실행한 뒤 취소"""
    holding = await _copy(session, library_a.id)
    action = await svc.propose_holding_status(session, library_a.id, "A0001", DAMAGED)
    await svc.confirm_action(session, library_a.id, action.id, library_a.admin["id"])
    with pytest.raises(ConflictError):
        await svc.cancel_action(session, library_a.id, action.id)
    assert await _holding_status(session, holding["id"]) == "damaged"


async def test_other_library_not_found(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[library/admin-actions] 작업 요청의 권한과 기관 범위 / 다른 기관(service)"""
    holding = await _copy(session, library_b.id, "B0001")
    action = await svc.propose_holding_status(session, library_b.id, "B0001", DAMAGED)
    for call in (
        svc.get_action(session, library_a.id, action.id),
        svc.confirm_action(session, library_a.id, action.id, library_a.admin["id"]),
        svc.cancel_action(session, library_a.id, action.id),
    ):
        with pytest.raises(NotFoundError):
            await call
    assert await _holding_status(session, holding["id"]) == "available"


# --- 한 번만 실행(연결 둘) ---


async def _committed_action(engine):
    from sqlalchemy.ext.asyncio import AsyncSession as Session

    from tests.conftest import _tenant

    async with Session(engine, expire_on_commit=False) as setup:
        tenant = await _tenant(setup, "동시 작업 도서관", "concurrent-action")
        holding = await _copy(setup, tenant.id, "C0001")
        await setup.commit()
        action = await svc.propose_holding_status(setup, tenant.id, "C0001", DAMAGED)
    return tenant, holding, action


async def _drop(engine, library_id: int) -> None:
    from sqlalchemy.ext.asyncio import AsyncSession as Session

    async with Session(engine) as cleanup:
        for table in ("admin_actions", "holdings", "library_books", "staff_sessions"):
            await cleanup.execute(
                text(f"DELETE FROM {table} WHERE library_id = :id"), {"id": library_id}
            )
        await cleanup.execute(
            text("DELETE FROM staff_users WHERE library_id = :id"), {"id": library_id}
        )
        await cleanup.execute(text("DELETE FROM libraries WHERE id = :id"), {"id": library_id})
        await cleanup.commit()


async def _race(engine, *calls):
    from sqlalchemy.ext.asyncio import AsyncSession as Session

    async def run(call):
        async with Session(engine, expire_on_commit=False) as s:
            await call(s)

    return await asyncio.gather(*(run(c) for c in calls), return_exceptions=True)


async def test_concurrent_confirm(engine) -> None:
    """[library/admin-actions] 한 번만 실행 / 겹친 확인"""
    tenant, holding, action = await _committed_action(engine)
    try:
        staff = tenant.admin["id"]
        results = await _race(
            engine,
            lambda s: svc.confirm_action(s, tenant.id, action.id, staff),
            lambda s: svc.confirm_action(s, tenant.id, action.id, staff),
        )
        assert sum(isinstance(r, ConflictError) for r in results) == 1
        assert sum(r is None for r in results) == 1
    finally:
        await _drop(engine, tenant.id)


async def test_concurrent_confirm_and_cancel(engine) -> None:
    """[library/admin-actions] 한 번만 실행 / 확인과 취소가 겹침"""
    tenant, holding, action = await _committed_action(engine)
    try:
        staff = tenant.admin["id"]
        results = await _race(
            engine,
            lambda s: svc.confirm_action(s, tenant.id, action.id, staff),
            lambda s: svc.cancel_action(s, tenant.id, action.id),
        )
        assert sum(isinstance(r, ConflictError) for r in results) == 1
        from sqlalchemy.ext.asyncio import AsyncSession as Session

        async with Session(engine) as check:
            status = await check.scalar(
                text("SELECT status FROM admin_actions WHERE id = :id"), {"id": action.id}
            )
            holding_status = await check.scalar(
                text("SELECT status FROM holdings WHERE id = :id"), {"id": holding["id"]}
            )
        assert status in {"executed", "cancelled"}
        assert holding_status == ("damaged" if status == "executed" else "available")
    finally:
        await _drop(engine, tenant.id)
