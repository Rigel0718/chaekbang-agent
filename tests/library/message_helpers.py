"""연체 문자 테스트 도우미: 답을 정할 수 있는 발송기와 연체 대출 만들기.

제품 코드의 연습용 발송기는 늘 성공한다. 거절·장애·알 수 없는 오류는 이 발송기로만 흉내 낸다.
"""

import asyncio
from datetime import date, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.library.messaging import SenderUnavailable, SendResult
from tests.helpers import add_holding, add_library_book, add_loan, add_member

TODAY = date(2026, 12, 1)
ACCEPTED, REJECTED = SendResult.ACCEPTED, SendResult.REJECTED


class ScriptedSender:
    """부른 순서대로 정한 답을 준다. 답이 모자라면 받음이다. 받은 (번호, 문안)을 기억한다."""

    def __init__(self, *answers: Any, name: str = "fake", delay: float = 0) -> None:
        self.name = name
        self.answers = list(answers)
        self.delay = delay
        self.calls: list[tuple[str, str]] = []
        self.started = asyncio.Event()

    async def send(self, phone: str, text: str) -> SendResult:
        self.calls.append((phone, text))
        self.started.set()
        answer = self.answers.pop(0) if self.answers else ACCEPTED
        if self.delay:
            await asyncio.sleep(self.delay)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    @property
    def phones(self) -> list[str]:
        return [phone for phone, _ in self.calls]


def unavailable(message: str = "down") -> SenderUnavailable:
    return SenderUnavailable(message)


def phone(n: int) -> str:
    return f"0101111{n:04d}"


async def add_overdue(
    session: AsyncSession,
    library_id: int,
    n: int,
    *,
    title: str | None = None,
    phone_number: str | None = "auto",
    opt_out: bool = False,
    due_on: date = TODAY - timedelta(days=5),
    member: Any = None,
    name: str = "김이용",
    member_number: str | None = None,
) -> tuple[Any, Any]:
    """회원 하나와 연체 대출 하나. (회원, 대출)을 돌려준다."""
    if member is None:
        member = await add_member(
            session,
            library_id,
            member_number or f"M{n:04d}",
            name,
            phone(n) if phone_number == "auto" else phone_number,
        )
        if opt_out:
            await session.execute(
                text("UPDATE members SET message_opt_out = true WHERE id = :id"),
                {"id": member["id"]},
            )
    book = await add_library_book(session, library_id, None, title=title or f"연체 책 {n}")
    holding = await add_holding(session, library_id, book["id"], f"S{n:04d}")
    loan = await add_loan(
        session, holding, member, loaned_on=due_on - timedelta(days=14), due_on=due_on
    )
    return member, loan


async def messages(session: AsyncSession, batch_id: int) -> list[tuple[str, str | None]]:
    """건별 (상태, 까닭). id 순이다."""
    rows = await session.execute(
        text("SELECT status, reason FROM overdue_messages WHERE batch_id = :id ORDER BY id"),
        {"id": batch_id},
    )
    return [tuple(row) for row in rows]


async def statuses(session: AsyncSession, batch_id: int) -> list[str]:
    return [status for status, _ in await messages(session, batch_id)]
