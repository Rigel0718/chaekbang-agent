"""연체 안내 양식과 연체 안내 목록의 요청·응답 스키마. 기관 값은 받지 않는다(토큰으로 정한다)."""

from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from app.library.models.overdue_message import ExclusionReason, MessageStatus
from app.library.overdue_template import BODY_LIMIT

__all__ = [
    "LastMessageRead",
    "NoticeLine",
    "NoticeList",
    "OverdueLoanItem",
    "OverdueLoanList",
    "TemplateRead",
    "TemplateWrite",
]


class TemplateWrite(BaseModel):
    """양식 바꾸기(통째로). 자리표시·개인정보 검사는 해요체 문구로 답하려고 service가 한다."""

    model_config = ConfigDict(extra="forbid")

    body: str = Field(min_length=1, max_length=BODY_LIMIT)


class TemplateRead(BaseModel):
    body: str  # 지금 쓰는 문장(저장한 양식, 없으면 기본 양식)
    is_default: bool
    default_body: str


class LastMessageRead(BaseModel):
    sent_on: date  # 묶음 날짜
    status: MessageStatus  # sent, failed, unknown


class NoticeLine(BaseModel):
    """연체 대출 한 건. 회원 값은 이 관리자용 목록에만 있다."""

    member_number: str
    name: str
    phone: str | None
    title: str
    accession_number: str
    due_on: date
    overdue_days: int
    message: str
    exclusion: ExclusionReason | None  # 지금 연체 문자를 보낸다면 빠지는 까닭
    last_message: LastMessageRead | None  # 지금 발송기로 보낸 마지막 문자


class NoticeList(BaseModel):
    today: date
    is_default: bool  # 기본 양식으로 채웠는지
    total: int
    lines: list[NoticeLine]


class OverdueLoanItem(BaseModel):
    """운영 에이전트에 보내는 연체 한 건. 회원 값은 넣지 않는다(허용 목록 테스트가 고정한다)."""

    title: str
    accession_number: str
    due_on: date
    overdue_days: int


class OverdueLoanList(BaseModel):
    total: int
    shown: int
    truncated: bool
    items: list[OverdueLoanItem]
