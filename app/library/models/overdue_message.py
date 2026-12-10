"""연체 문자(기관별): 승인받아 보내는 묶음과 건별 기록.

상태는 공통 승인 틀의 확정하는 종류(`CONFIRMING`)를 따르되, 만들 때부터 `pending_approval`이고
승인을 먼저 저장한 뒤 보낸다: `approved`는 보내는 중이거나 멈춘 묶음, `confirmed`는 남은 건이 없는
묶음이다(`services/overdue_messages.py`).

이름, 회원번호, 전화번호, 채운 문안, 회원 id를 두지 않는다. 누구에게 보냈는지는 대출로만 알 수
있고, 회원을 지우면 대출의 회원 연결이 끊겨 알 수 없게 된다.
"""

from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base, TimestampMixin, str_enum
from app.library.approval import ApprovalMixin
from app.library.overdue_template import BODY_LIMIT


class MessageStatus(StrEnum):
    QUEUED = "queued"  # 아직 보내지 않음
    SENDING = "sending"  # 발송기를 부르는 중(서버가 꺼지면 이대로 남는다)
    SENT = "sent"
    FAILED = "failed"  # 발송기가 거절함
    SKIPPED = "skipped"  # 보내기 전에 빠짐
    UNKNOWN = "unknown"  # 보냈는지 알 수 없음. 다시 보내지 않는다


class ExclusionReason(StrEnum):
    """연체 대출이 새 묶음에서 빠지는 까닭. 위에서부터 먼저 맞는 하나만 쓴다."""

    OPTED_OUT = "opted_out"
    NO_PHONE = "no_phone"
    NOT_MOBILE = "not_mobile"
    RECENTLY_SENT = "recently_sent"


class MessageReason(StrEnum):
    """건별 기록의 까닭(`failed`, `skipped`)."""

    RETURNED = "returned"  # 이미 반납했거나 더는 연체가 아님
    OPTED_OUT = "opted_out"
    NO_PHONE = "no_phone"
    NOT_MOBILE = "not_mobile"
    REJECTED = "rejected"
    EXPIRED = "expired"  # 날이 지나 보내지 않고 닫음


class OverdueMessageBatch(ApprovalMixin, TimestampMixin, Base):
    __tablename__ = "overdue_message_batches"
    __table_args__ = (
        UniqueConstraint("library_id", "id", name="uq_overdue_message_batches_library_id_id"),
        CheckConstraint(f"length(body) BETWEEN 1 AND {BODY_LIMIT}", name="body_length"),
        # 기관마다 진행 중인 묶음은 하나다
        Index(
            "uq_overdue_message_batches_open",
            "library_id",
            unique=True,
            postgresql_where=text("status IN ('pending_approval', 'approved')"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    library_id: Mapped[int] = mapped_column(ForeignKey("libraries.id", ondelete="RESTRICT"))
    body: Mapped[str] = mapped_column(String(BODY_LIMIT))  # 만들 때의 양식(자리표시 그대로)
    target_date: Mapped[date] = mapped_column(Date)  # 만든 날. 이날만 승인하고 보낸다
    sender: Mapped[str] = mapped_column(String(32))  # 발송기 이름
    opted_out_count: Mapped[int] = mapped_column(Integer, server_default="0")
    no_phone_count: Mapped[int] = mapped_column(Integer, server_default="0")
    not_mobile_count: Mapped[int] = mapped_column(Integer, server_default="0")
    recently_sent_count: Mapped[int] = mapped_column(Integer, server_default="0")


class OverdueMessage(Base):
    """묶음의 대출 한 건. 같은 기관의 묶음과 대출만 가리킨다."""

    __tablename__ = "overdue_messages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["library_id", "batch_id"],
            ["overdue_message_batches.library_id", "overdue_message_batches.id"],
            name="fk_overdue_messages_library_id_batch_id_batches",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["library_id", "loan_id"],
            ["loans.library_id", "loans.id"],
            name="fk_overdue_messages_library_id_loan_id_loans",
            ondelete="CASCADE",
        ),
        UniqueConstraint("batch_id", "loan_id", name="uq_overdue_messages_batch_id_loan_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    library_id: Mapped[int] = mapped_column(ForeignKey("libraries.id", ondelete="RESTRICT"))
    batch_id: Mapped[int] = mapped_column(Integer)
    loan_id: Mapped[int] = mapped_column(Integer, index=True)
    status: Mapped[MessageStatus] = mapped_column(
        str_enum(MessageStatus, "overdue_message_status"),
        server_default=MessageStatus.QUEUED.value,
    )
    reason: Mapped[MessageReason | None] = mapped_column(
        str_enum(MessageReason, "overdue_message_reason")
    )
    attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
