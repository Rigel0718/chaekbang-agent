"""연체 문자 service: 묶음 만들기, 승인, 한 건씩 보내기, 이어서 보내기.

관리 REST(`api/overdue_messages.py`)가 모두 부르고 운영 에이전트의 tool은 만들기만 부른다.

- 만들기는 지금의 연체 대출에서 뺄 것(`overdue_exclusion.py`)을 뺀 전체를 승인 대기로 저장하고
  아무것도 보내지 않는다. 기관 행을 잠가 진행 중인 묶음을 하나로 지킨다.
- 승인은 다른 종류와 달리 먼저 커밋하고 보낸다. 보낸 문자는 되돌릴 수 없어서다.
- 보내기는 건마다 `queued → sending`을 조건부로 잡아 커밋하고, 트랜잭션 밖에서 발송기를 부르고,
  결과를 커밋한다. 그래서 겹쳐 불러도 같은 건이 두 번 나가지 않는다. 스스로 다시 보내지 않는다.

이름, 번호, 채운 문안은 보내는 동안 지역 변수로만 있고 저장하거나 기록(로그)에 쓰지 않는다. 발송기
오류는 문구에 번호가 섞일 수 있어 종류 이름만 남긴다.
"""

import logging
from collections import Counter
from datetime import date
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.errors import ConflictError, NotFoundError
from app.core.tenancy import not_found_message
from app.library.approval import CONFIRMING, Action, ApprovalStatus, mark_executed, transition
from app.library.messaging import MessageSender, SenderUnavailable, SendResult, is_practice
from app.library.models.library import Library
from app.library.models.overdue_message import (
    ExclusionReason,
    MessageReason,
    MessageStatus,
    OverdueMessage,
    OverdueMessageBatch,
)
from app.library.schemas.overdue_message import (
    ExcludedCounts,
    MessageCounts,
    OverdueMessageBatchRead,
)
from app.library.services.overdue_exclusion import exclusion_of, last_messages
from app.library.services.overdue_notices import current_body, fill_message, overdue_loans

logger = logging.getLogger(__name__)

LABEL = "연체 문자"

EXCLUSION_WORDS = {
    ExclusionReason.OPTED_OUT: "수신 거부",
    ExclusionReason.NO_PHONE: "번호 없음",
    ExclusionReason.NOT_MOBILE: "휴대폰 번호 아님",
    ExclusionReason.RECENTLY_SENT: "최근에 보냄",
}

NO_OVERDUE = "지금 연체 중인 책이 없어요."
STOPPED = "오늘 보내다 멈춘 연체 문자가 있어요. 이어서 보내기로 마쳐 주세요."
PAST = "만든 날이 지난 연체 문자예요. 새로 만들어 주세요."
NOT_RESUMABLE = "이어서 보낼 수 있는 연체 문자가 아니에요."


# --- 읽기 ---


async def _reads(
    session: AsyncSession, library_id: int, batches: list[OverdueMessageBatch]
) -> list[OverdueMessageBatchRead]:
    rows = await session.execute(
        select(OverdueMessage.batch_id, OverdueMessage.status, func.count())
        .where(
            OverdueMessage.library_id == library_id,
            OverdueMessage.batch_id.in_([batch.id for batch in batches]),
        )
        .group_by(OverdueMessage.batch_id, OverdueMessage.status)
    )
    counts: dict[int, dict[str, int]] = {batch.id: {} for batch in batches}
    for batch_id, status, count in rows:
        counts[batch_id][status.value] = count
    today = clock.today()
    return [
        OverdueMessageBatchRead(
            id=batch.id,
            status=batch.status,
            target_date=batch.target_date,
            can_approve=batch.status == ApprovalStatus.PENDING_APPROVAL
            and batch.target_date == today,
            can_resume=batch.status == ApprovalStatus.APPROVED and batch.target_date == today,
            is_practice=is_practice(batch.sender),
            body=batch.body,
            recipient_count=sum(counts[batch.id].values()),
            excluded=ExcludedCounts(
                opted_out=batch.opted_out_count,
                no_phone=batch.no_phone_count,
                not_mobile=batch.not_mobile_count,
                recently_sent=batch.recently_sent_count,
            ),
            counts=MessageCounts(**counts[batch.id]),
            created_at=batch.created_at,
            approved_at=batch.approved_at,
            confirmed_at=batch.executed_at,
        )
        for batch in batches
    ]


async def _batch(session: AsyncSession, library_id: int, batch_id: int) -> OverdueMessageBatch:
    """Core UPDATE로 바뀐 값까지 다시 읽는다. 없거나 다른 기관이면 404.

    한 번에 읽는다. 찾은 뒤 따로 refresh하면 그 사이 새 묶음이 대신했을 때 404가 아니라 오류가 된다.
    """
    batch = await session.scalar(
        select(OverdueMessageBatch)
        .where(OverdueMessageBatch.id == batch_id, OverdueMessageBatch.library_id == library_id)
        .execution_options(populate_existing=True)
    )
    if batch is None:
        raise NotFoundError(not_found_message(LABEL))
    return batch


async def read_batch(
    session: AsyncSession, library_id: int, batch_id: int
) -> OverdueMessageBatchRead:
    [read] = await _reads(session, library_id, [await _batch(session, library_id, batch_id)])
    return read


async def list_batches(
    session: AsyncSession, library_id: int, limit: int
) -> list[OverdueMessageBatchRead]:
    """최근에 만든 묶음부터."""
    batches = await session.scalars(
        select(OverdueMessageBatch)
        .where(OverdueMessageBatch.library_id == library_id)
        .order_by(OverdueMessageBatch.id.desc())
        .limit(limit)
        .execution_options(populate_existing=True)
    )
    return await _reads(session, library_id, list(batches))


# --- 만들기 ---


async def create_batch(
    session: AsyncSession, library_id: int, sender: MessageSender
) -> OverdueMessageBatchRead:
    """지금의 연체 대출로 승인 대기 묶음을 만든다. 만들지 못하면 있던 묶음도 바뀌지 않는다."""
    try:
        batch_id = await _create(session, library_id, sender.name)
    except ConflictError:
        await session.rollback()  # 기관 행 잠금을 풀고 지난 묶음을 닫은 것도 되돌린다
        raise
    # 커밋하면 잠금이 풀려 다른 만들기가 이 묶음을 바로 대신할 수 있다. 응답은 그 전에 읽는다
    created = await read_batch(session, library_id, batch_id)
    await session.commit()
    return created


async def _create(session: AsyncSession, library_id: int, sender_name: str) -> int:
    today = clock.today()
    library = await session.scalar(
        select(Library)
        .where(Library.id == library_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert library is not None
    await _clear_open_batch(session, library_id, today)

    loans = await overdue_loans(session, library_id, today)
    if not loans:
        raise ConflictError(NO_OVERDUE)
    last = await last_messages(session, library_id, sender_name)
    recipients: list[int] = []
    excluded: Counter[ExclusionReason] = Counter()
    for loan in loans:
        reason = exclusion_of(
            opted_out=loan.message_opt_out,
            phone=loan.phone,
            last=last.get(loan.loan_id),
            today=today,
        )
        if reason is None:
            recipients.append(loan.loan_id)
        else:
            excluded[reason] += 1
    if not recipients:
        words = ", ".join(
            f"{EXCLUSION_WORDS[reason]} {excluded[reason]}건"
            for reason in ExclusionReason
            if excluded[reason]
        )
        raise ConflictError(f"문자를 보낼 연체가 없어요({words}).")

    batch = OverdueMessageBatch(
        library_id=library_id,
        status=ApprovalStatus.PENDING_APPROVAL,
        body=current_body(library),
        target_date=today,
        sender=sender_name,
        opted_out_count=excluded[ExclusionReason.OPTED_OUT],
        no_phone_count=excluded[ExclusionReason.NO_PHONE],
        not_mobile_count=excluded[ExclusionReason.NOT_MOBILE],
        recently_sent_count=excluded[ExclusionReason.RECENTLY_SENT],
    )
    session.add(batch)
    await session.flush()
    session.add_all(
        OverdueMessage(library_id=library_id, batch_id=batch.id, loan_id=loan_id)
        for loan_id in recipients
    )
    await session.flush()
    return batch.id


async def _clear_open_batch(session: AsyncSession, library_id: int, today: date) -> None:
    """진행 중인 묶음을 치운다: 승인 대기는 지우고, 지난 날에 멈춘 것은 닫고, 오늘 멈춘 것은 409.

    행을 잠그고 읽으므로 겹친 승인은 먼저 끝나거나(여기서 409) 나중에 404가 된다.
    """
    row = (
        await session.execute(
            select(
                OverdueMessageBatch.id, OverdueMessageBatch.status, OverdueMessageBatch.target_date
            )
            .where(
                OverdueMessageBatch.library_id == library_id,
                OverdueMessageBatch.status.in_(
                    (ApprovalStatus.PENDING_APPROVAL, ApprovalStatus.APPROVED)
                ),
            )
            .with_for_update()
        )
    ).one_or_none()
    if row is None:
        return
    if row.status == ApprovalStatus.PENDING_APPROVAL:
        await session.execute(
            delete(OverdueMessageBatch)
            .where(OverdueMessageBatch.id == row.id)
            .execution_options(synchronize_session=False)
        )
        return
    if row.target_date == today:
        raise ConflictError(STOPPED)
    await _set_status(session, row.id, MessageStatus.SENDING, MessageStatus.UNKNOWN)
    await _set_status(
        session, row.id, MessageStatus.QUEUED, MessageStatus.SKIPPED, MessageReason.EXPIRED
    )
    await _confirm(session, library_id, row.id)


async def _set_status(
    session: AsyncSession,
    batch_id: int,
    source: MessageStatus,
    target: MessageStatus,
    reason: MessageReason | None = None,
) -> None:
    await session.execute(
        update(OverdueMessage)
        .where(OverdueMessage.batch_id == batch_id, OverdueMessage.status == source)
        .values(status=target, reason=reason)
        .execution_options(synchronize_session=False)
    )


async def _confirm(session: AsyncSession, library_id: int, batch_id: int) -> None:
    await mark_executed(session, OverdueMessageBatch, CONFIRMING, library_id, batch_id, clock.now())


# --- 승인과 이어서 보내기 ---


async def approve_batch(
    session: AsyncSession,
    library_id: int,
    batch_id: int,
    staff_id: int,
    sender: MessageSender,
) -> OverdueMessageBatchRead:
    """승인을 먼저 저장한 뒤 보낸다. 보내다 멈춰도 승인은 남고 응답의 건수로 알린다."""
    batch = await _batch(session, library_id, batch_id)
    if batch.status == ApprovalStatus.PENDING_APPROVAL and batch.target_date != clock.today():
        raise ConflictError(PAST)
    await transition(
        session,
        OverdueMessageBatch,
        CONFIRMING,
        library_id,
        batch_id,
        Action.APPROVE,
        label=LABEL,
        values={"approved_by": staff_id, "approved_at": clock.now()},
    )
    await session.commit()
    await _deliver(session, library_id, batch_id, sender)
    return await read_batch(session, library_id, batch_id)


async def resume_batch(
    session: AsyncSession, library_id: int, batch_id: int, sender: MessageSender
) -> OverdueMessageBatchRead:
    """멈춘 묶음의 남은 건만 보낸다. 보내는 중이던 건은 알 수 없음으로 두고 다시 보내지 않는다."""
    batch = await _batch(session, library_id, batch_id)
    if batch.status != ApprovalStatus.APPROVED:
        raise ConflictError(NOT_RESUMABLE)
    if batch.target_date != clock.today():
        raise ConflictError(PAST)
    await _set_status(session, batch_id, MessageStatus.SENDING, MessageStatus.UNKNOWN)
    await session.commit()
    await _deliver(session, library_id, batch_id, sender)
    return await read_batch(session, library_id, batch_id)


# --- 보내기 ---


async def _deliver(
    session: AsyncSession, library_id: int, batch_id: int, sender: MessageSender
) -> None:
    """남은 건을 id 순으로 하나씩 보낸다. 발송기를 쓸 수 없거나 결과를 모르면 멈춘다."""
    batch = await _batch(session, library_id, batch_id)
    library_name = await session.scalar(select(Library.name).where(Library.id == library_id))
    assert library_name is not None
    body, target_date = batch.body, batch.target_date
    queued = await session.execute(
        select(OverdueMessage.id, OverdueMessage.loan_id)
        .where(OverdueMessage.batch_id == batch_id, OverdueMessage.status == MessageStatus.QUEUED)
        .order_by(OverdueMessage.id)
    )
    for message_id, loan_id in queued.all():
        outgoing = await _claim(
            session, library_id, message_id, loan_id, body, target_date, library_name
        )
        await session.commit()
        if outgoing is None:
            continue
        status, reason, stop = await _send(sender, batch_id, *outgoing)
        if status == MessageStatus.QUEUED:
            # 이어서 보내기가 이미 알 수 없음으로 바꾼 건은 되돌리지 않는다.
            sources = (MessageStatus.SENDING,)
        else:
            sources = (MessageStatus.SENDING, MessageStatus.UNKNOWN)
        await _finish(session, message_id, sources, status, reason)
        await session.commit()
        if stop:
            break
    left = await session.scalar(
        select(func.count()).where(
            OverdueMessage.batch_id == batch_id,
            OverdueMessage.status.in_((MessageStatus.QUEUED, MessageStatus.SENDING)),
        )
    )
    if not left:
        await _confirm(session, library_id, batch_id)
    await session.commit()


async def _claim(
    session: AsyncSession,
    library_id: int,
    message_id: int,
    loan_id: int,
    body: str,
    target_date: date,
    library_name: str,
) -> tuple[str, str] | None:
    """한 건을 잡고 대출과 회원을 다시 읽는다. 보낼 (번호, 문안)이나 None(남이 잡았거나 빠짐)."""
    claimed = await session.scalar(
        update(OverdueMessage)
        .where(OverdueMessage.id == message_id, OverdueMessage.status == MessageStatus.QUEUED)
        .values(status=MessageStatus.SENDING, attempted_at=clock.now())
        .returning(OverdueMessage.id)
        .execution_options(synchronize_session=False)
    )
    if claimed is None:
        return None
    loans = await overdue_loans(session, library_id, target_date, loan_id=loan_id)
    if not loans:
        reason = MessageReason.RETURNED
    else:
        [loan] = loans
        exclusion = exclusion_of(
            opted_out=loan.message_opt_out, phone=loan.phone, last=None, today=target_date
        )
        if exclusion is None:
            assert loan.phone is not None
            return loan.phone, fill_message(body, loan, library_name)
        reason = MessageReason(exclusion.value)
    await _finish(session, message_id, (MessageStatus.SENDING,), MessageStatus.SKIPPED, reason)
    return None


async def _send(
    sender: MessageSender, batch_id: int, phone: str, text: str
) -> tuple[MessageStatus, MessageReason | None, bool]:
    """발송기를 한 번 부른다. (건의 상태, 까닭, 멈출지)를 돌려준다."""
    try:
        result = await sender.send(phone, text)
    except SenderUnavailable:
        logger.warning("overdue message batch %s stopped: sender unavailable", batch_id)
        return MessageStatus.QUEUED, None, True
    except Exception as exc:  # noqa: BLE001 - 보냈는지 알 수 없는 모든 오류
        logger.warning("overdue message batch %s stopped: %s", batch_id, type(exc).__name__)
        return MessageStatus.UNKNOWN, None, True
    if result == SendResult.REJECTED:
        return MessageStatus.FAILED, MessageReason.REJECTED, False
    return MessageStatus.SENT, None, False


async def _finish(
    session: AsyncSession,
    message_id: int,
    sources: tuple[MessageStatus, ...],
    status: MessageStatus,
    reason: MessageReason | None,
) -> None:
    values: dict[str, Any] = {"status": status, "reason": reason}
    if status in (MessageStatus.QUEUED, MessageStatus.SKIPPED):
        values["attempted_at"] = None  # 발송기에 맡기지 않은 건
    await session.execute(
        update(OverdueMessage)
        .where(OverdueMessage.id == message_id, OverdueMessage.status.in_(sources))
        .values(**values)
        .execution_options(synchronize_session=False)
    )
