"""문자 발송기 접점과 연습용 발송기.

보내기(`services/overdue_messages.py`)는 이 접점만 부른다. 진짜 업체를 붙일 때는 발송기 구현을
더하고 `current_sender()`를 바꾼다. 지금은 아무 데도 보내지 않는 연습용뿐이다. 번호와 문안은
인자로만 오가고 저장하거나 기록(로그)에 쓰지 않는다.
"""

from enum import StrEnum
from typing import Protocol


class SendResult(StrEnum):
    ACCEPTED = "accepted"  # 발송기가 받음
    REJECTED = "rejected"  # 번호 문제로 거절함. 다음 건은 계속 보낸다


class SenderUnavailable(Exception):
    """발송기를 쓸 수 없고, 이 건을 보내지 않은 것이 확실하다. 그 밖의 예외는 보냈는지 모른다."""


class MessageSender(Protocol):
    """`name`은 묶음에 저장되어 중복 계산과 연습용 표시를 발송기별로 나눈다."""

    name: str

    async def send(self, phone: str, text: str) -> SendResult: ...


class FakeSender:
    """연습용 발송기. 어디에도 보내거나 쓰지 않고 늘 받았다고 답한다."""

    name = "fake"

    async def send(self, phone: str, text: str) -> SendResult:
        return SendResult.ACCEPTED


_SENDER = FakeSender()
PRACTICE_SENDERS = frozenset({FakeSender.name})


def is_practice(sender_name: str) -> bool:
    """그 이름의 발송기가 연습용인지. 지난 묶음도 그때의 발송기로 답한다."""
    return sender_name in PRACTICE_SENDERS


def current_sender() -> MessageSender:
    return _SENDER
