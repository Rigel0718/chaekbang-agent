"""연체 대출을 문자에서 빼는 까닭과 그 대출의 마지막 문자.

연체 문자 묶음(`overdue_messages.py`)과 연체 안내 목록(`overdue_notices.py`)이 같은 함수를 써서
화면의 줄 표시와 실제 묶음이 어긋나지 않는다.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.library.models.overdue_message import (
    ExclusionReason,
    MessageStatus,
    OverdueMessage,
    OverdueMessageBatch,
)

RESEND_AFTER_DAYS = 7  # 12월 1일에 보냈으면 7일까지 빼고 8일부터 다시 넣는다
_MOBILE = re.compile(r"01[016789]\d{7,8}")


@dataclass(frozen=True)
class LastMessage:
    on: date  # 묶음 날짜
    status: MessageStatus  # sent, failed, unknown


async def last_messages(
    session: AsyncSession, library_id: int, sender_name: str
) -> dict[int, LastMessage]:
    """대출마다 그 발송기로 마지막으로 보낸 문자. 보내지 않은 건은 세지 않는다."""
    rows = await session.execute(
        select(OverdueMessage.loan_id, OverdueMessageBatch.target_date, OverdueMessage.status)
        .join(
            OverdueMessageBatch,
            and_(
                OverdueMessageBatch.library_id == OverdueMessage.library_id,
                OverdueMessageBatch.id == OverdueMessage.batch_id,
            ),
        )
        .where(
            OverdueMessage.library_id == library_id,
            OverdueMessageBatch.sender == sender_name,
            OverdueMessage.status.in_(
                (MessageStatus.SENT, MessageStatus.FAILED, MessageStatus.UNKNOWN)
            ),
        )
        .ext(distinct_on(OverdueMessage.loan_id))
        .order_by(OverdueMessage.loan_id, OverdueMessage.batch_id.desc())
    )
    return {row.loan_id: LastMessage(on=row.target_date, status=row.status) for row in rows}


def exclusion_of(
    *, opted_out: bool, phone: str | None, last: LastMessage | None, today: date
) -> ExclusionReason | None:
    """문자에서 빼는 까닭 하나(먼저 맞는 것). 없으면 보낼 수 있는 대출이다.

    보낸 뒤 7일 안에는 새로 보내지 않으므로 마지막 문자만 봐도 된다.
    """
    if opted_out:
        return ExclusionReason.OPTED_OUT
    if not phone:
        return ExclusionReason.NO_PHONE
    if _MOBILE.fullmatch(phone) is None:
        return ExclusionReason.NOT_MOBILE
    if (
        last is not None
        and last.status in (MessageStatus.SENT, MessageStatus.UNKNOWN)
        and last.on > today - timedelta(days=RESEND_AFTER_DAYS)
    ):
        return ExclusionReason.RECENTLY_SENT
    return None
