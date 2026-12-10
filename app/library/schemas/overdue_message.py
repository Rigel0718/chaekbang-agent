"""연체 문자 묶음의 응답 스키마. 회원 값과 대출 id를 넣지 않는다(허용 목록 테스트가 고정한다)."""

from datetime import date, datetime

from pydantic import BaseModel

from app.library.approval import ApprovalStatus


class ExcludedCounts(BaseModel):
    """묶음을 만들 때 까닭별로 뺀 건수."""

    opted_out: int
    no_phone: int
    not_mobile: int
    recently_sent: int


class MessageCounts(BaseModel):
    """상태별 건수. 합이 받을 건수다."""

    queued: int = 0
    sending: int = 0
    sent: int = 0
    failed: int = 0
    skipped: int = 0
    unknown: int = 0


class OverdueMessageBatchRead(BaseModel):
    id: int
    status: ApprovalStatus
    target_date: date
    can_approve: bool
    can_resume: bool
    is_practice: bool  # 아무 데도 보내지 않는 연습용 발송기인지
    body: str  # 자리표시가 든 양식 문장. 채운 문안이 아니다
    recipient_count: int
    excluded: ExcludedCounts
    counts: MessageCounts
    created_at: datetime
    approved_at: datetime | None
    confirmed_at: datetime | None
