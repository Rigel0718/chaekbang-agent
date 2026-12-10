import re
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, BeforeValidator

from app.core.schemas import NonEmpty, PatchModel, ReadModel

_PHONE_SEPARATORS = re.compile(r"[-.\s]")
_PHONE = re.compile(r"0\d{8,10}")


def normalize_phone(value: object) -> object:
    """전화번호를 하이픈·공백·점을 지운 숫자로 맞춘다. 빈 값은 None, 형식이 틀리면 ValueError."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("전화번호는 문자열이어야 합니다")
    digits = _PHONE_SEPARATORS.sub("", value)
    if not digits:
        return None
    if not _PHONE.fullmatch(digits):
        raise ValueError("전화번호는 0으로 시작하는 9~11자리 숫자여야 합니다")
    return digits


Phone = Annotated[str | None, BeforeValidator(normalize_phone)]
# 새 회원의 번호는 필수다(키오스크 회원 로그인의 열쇠). 빈 값은 None이 되어 422다.
RequiredPhone = Annotated[str, BeforeValidator(normalize_phone)]


def _blank_to_none(value: object) -> object:
    """빈 회원번호(공백만 포함)는 없음으로 본다. 없으면 서버가 다음 번호를 매긴다."""
    if isinstance(value, str) and not value.strip():
        return None
    return value


class MemberCreate(BaseModel):
    """회원 정보는 회원번호, 이름, 전화번호만 받는다. library_id가 있어도 쓰지 않는다.

    이름·전화번호는 필수다. 회원번호를 빼거나 비우면 서버가 그 기관의 다음 번호를 매긴다.
    """

    member_number: Annotated[NonEmpty | None, BeforeValidator(_blank_to_none)] = None
    name: NonEmpty
    phone: RequiredPhone


class MemberUpdate(PatchModel):
    """번호는 바꿀 수만 있고 지울 수 없다. 번호 없는 기존 회원은 번호 없이 이름만 고친다."""

    NOT_NULL_FIELDS = ("name", "phone", "message_opt_out")

    name: NonEmpty | None = None
    phone: Phone = None
    message_opt_out: bool | None = None  # 문자 수신 거부. 켜면 연체 문자를 보내지 않는다


class MemberRead(ReadModel):
    id: int
    member_number: str
    name: str
    phone: str | None
    message_opt_out: bool
    created_at: datetime


class MemberListRead(MemberRead):
    """회원 목록의 줄. 반납 안 된 대출 수와 그중 연체 수를 더한다(이 기관 대출만)."""

    active_loans: int
    overdue_loans: int


class MemberActivityLoan(BaseModel):
    """회원 한 명의 대출 중인 책. 회원 값·대출일·대출 id는 넣지 않는다."""

    title: str
    accession_number: str
    due_on: date
    overdue_days: int  # 오늘 − 반납 예정일, 연체가 아니면 0


class MemberActivityRequest(BaseModel):
    """회원 한 명의 처리 전 희망도서. 회원 값·ISBN·상태는 넣지 않는다."""

    title: str
    author: str | None
    created_at: datetime


class MemberActivity(BaseModel):
    """회원 한 명의 지금 이용. 반납한 대출과 닫힌 신청은 넣지 않는다(이용 기록이라 민감하다)."""

    loans: list[MemberActivityLoan]
    book_requests: list[MemberActivityRequest]


class LoanCreate(BaseModel):
    """빌리는 회원은 본문이 아니라 회원 세션이 정한다. 보낸 member_number는 무시한다."""

    accession_number: NonEmpty


class LoanReturn(BaseModel):
    accession_number: NonEmpty


class LoanRead(BaseModel):
    id: int
    holding_id: int
    accession_number: str
    library_book_id: int
    title: str
    member_number: str | None  # 회원이 삭제된 반납 기록은 비어 있다
    loaned_on: date
    due_on: date
    returned_on: date | None
    overdue: bool
