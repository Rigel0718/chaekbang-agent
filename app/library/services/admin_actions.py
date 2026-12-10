"""작업 요청 service: 운영 에이전트가 제안하고(tool), 관리자가 확인·취소한다(REST).

제안은 사본 상태를 바꾸지 않는다. 확인은 조건부 갱신(`WHERE status = 'proposed' AND expires_at >
지금`)으로 한 번만 통과시키고, 같은 트랜잭션에서 사본을 잠가 제안 때의 상태와 맞는지 본 뒤 실행한다.
맞지 않으면 롤백해 요청은 `proposed`로 남는다. 만료는 저장하지 않고 읽을 때 계산한다. 회원 값은
이 service 밖으로 나가지 않는다(대출 중 분실도 대출 행만 닫는다).
"""

from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.errors import ConflictError, NotFoundError
from app.core.tenancy import not_found_message
from app.library.models.action import (
    TARGET_STATUSES,
    ActionKind,
    ActionState,
    ActionStatus,
    AdminAction,
)
from app.library.models.catalog import Holding, HoldingStatus
from app.library.schemas.admin_action import AdminActionRead
from app.library.services.loans import close_open_loan

ACTION_TTL = timedelta(minutes=10)
LABEL = "처리 요청"

STATUS_WORDS = {
    HoldingStatus.AVAILABLE: "이용 가능",
    HoldingStatus.ON_LOAN: "대출 중",
    HoldingStatus.LOST: "분실",
    HoldingStatus.DAMAGED: "훼손",
    HoldingStatus.WITHDRAWN: "제적",
}

ON_LOAN = "대출 중인 책이에요. 먼저 반납해 주세요."
EXPIRED = "처리 요청이 만료됐어요. 다시 부탁해 주세요."
EXECUTED = "이미 처리한 요청이에요."
CANCELLED = "취소한 요청이에요."
CHANGED = "책 상태가 바뀌었어요. 다시 부탁해 주세요."


def state_of(action: AdminAction, now: datetime | None = None) -> ActionState:
    now = now or clock.now()
    if action.status == ActionStatus.PROPOSED and now >= action.expires_at:
        return ActionState.EXPIRED
    return ActionState(action.status.value)


async def _holding_by_accession(
    session: AsyncSession, library_id: int, accession_number: str
) -> Holding:
    holding = await session.scalar(
        select(Holding).where(
            Holding.library_id == library_id, Holding.accession_number == accession_number
        )
    )
    if holding is None:
        raise NotFoundError(f"등록번호 {accession_number}인 책을 찾을 수 없어요.")
    return holding


async def propose_holding_status(
    session: AsyncSession, library_id: int, accession_number: str, target: HoldingStatus
) -> AdminActionRead:
    """사본 상태 작업을 제안한다. 사본은 바꾸지 않는다. 규칙을 어기면 요청을 만들지 않는다."""
    if target not in TARGET_STATUSES:
        raise ConflictError("분실, 훼손, 제적으로만 바꿀 수 있어요.")
    accession_number = accession_number.strip()
    holding = await _holding_by_accession(session, library_id, accession_number)
    if holding.status == target:
        raise ConflictError(f"이미 {STATUS_WORDS[target]} 상태예요.")
    closes_loan = holding.status == HoldingStatus.ON_LOAN
    if closes_loan and target != HoldingStatus.LOST:
        raise ConflictError(ON_LOAN)
    now = clock.now()
    action = AdminAction(
        library_id=library_id,
        kind=ActionKind.HOLDING_STATUS,
        status=ActionStatus.PROPOSED,
        holding_id=holding.id,
        target_status=target,
        expected_status=holding.status,
        closes_loan=closes_loan,
        created_at=now,
        expires_at=now + ACTION_TTL,
    )
    session.add(action)
    await session.commit()
    return await get_action(session, library_id, action.id)


async def _load(session: AsyncSession, library_id: int, action_id: int) -> AdminAction:
    action = await session.scalar(
        select(AdminAction)
        .where(AdminAction.id == action_id, AdminAction.library_id == library_id)
        .execution_options(populate_existing=True)
    )
    if action is None:
        raise NotFoundError(not_found_message(LABEL))
    return action


def _read(action: AdminAction, holding: Holding) -> AdminActionRead:
    return AdminActionRead(
        id=action.id,
        kind=action.kind,
        status=state_of(action),
        title=holding.library_book.shown("title"),
        accession_number=holding.accession_number,
        expected_status=action.expected_status,
        target_status=action.target_status,
        closes_loan=action.closes_loan,
        created_at=action.created_at,
        expires_at=action.expires_at,
        executed_at=action.executed_at,
        cancelled_at=action.cancelled_at,
    )


async def get_action(session: AsyncSession, library_id: int, action_id: int) -> AdminActionRead:
    action = await _load(session, library_id, action_id)
    holding = await session.scalar(
        select(Holding).where(Holding.library_id == library_id, Holding.id == action.holding_id)
    )
    assert holding is not None  # 사본을 지우면 요청도 지워진다(CASCADE)
    return _read(action, holding)


async def _not_proposed(session: AsyncSession, library_id: int, action_id: int) -> ConflictError:
    """조건부 갱신이 아무 행도 바꾸지 못한 까닭. 없으면 404를 올린다."""
    action = await _load(session, library_id, action_id)
    state = state_of(action)
    return ConflictError(
        {
            ActionState.EXPIRED: EXPIRED,
            ActionState.EXECUTED: EXECUTED,
            ActionState.CANCELLED: CANCELLED,
        }.get(state, CHANGED)
    )


async def _claim(
    session: AsyncSession, library_id: int, action_id: int, values: dict
) -> AdminAction | None:
    now = clock.now()
    return await session.scalar(
        update(AdminAction)
        .where(
            AdminAction.id == action_id,
            AdminAction.library_id == library_id,
            AdminAction.status == ActionStatus.PROPOSED,
            AdminAction.expires_at > now,
        )
        .values(**values)
        .returning(AdminAction)
        .execution_options(synchronize_session=False)
    )


async def confirm_action(
    session: AsyncSession, library_id: int, action_id: int, staff_id: int
) -> AdminActionRead:
    """확인하면 같은 트랜잭션에서 실행한다. 없거나 다른 기관이면 404, 상태가 맞지 않으면 409."""
    now = clock.now()
    action = await _claim(
        session,
        library_id,
        action_id,
        {"status": ActionStatus.EXECUTED, "executed_by": staff_id, "executed_at": now},
    )
    if action is None:
        raise await _not_proposed(session, library_id, action_id)
    holding = await session.scalar(
        select(Holding)
        .where(Holding.library_id == library_id, Holding.id == action.holding_id)
        .with_for_update(of=Holding)
    )
    if holding is None or holding.status != action.expected_status:
        await session.rollback()
        raise ConflictError(CHANGED)
    if action.closes_loan:
        await close_open_loan(session, library_id, holding)
    holding.status = action.target_status
    await session.commit()
    return await get_action(session, library_id, action_id)


async def cancel_action(session: AsyncSession, library_id: int, action_id: int) -> AdminActionRead:
    action = await _claim(
        session,
        library_id,
        action_id,
        {"status": ActionStatus.CANCELLED, "cancelled_at": clock.now()},
    )
    if action is None:
        raise await _not_proposed(session, library_id, action_id)
    await session.commit()
    return await get_action(session, library_id, action_id)
