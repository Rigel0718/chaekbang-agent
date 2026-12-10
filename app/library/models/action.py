"""작업 요청(기관별): 운영 에이전트가 제안하고 관리자가 확인하면 코드가 실행하는 일.

승인 틀(`app/library/approval.py`)과 따로 둔다. 승인 틀은 고칠 수 있는 내용물(큐레이션, 구매
요청서)의 게시·확정이고, 작업 요청은 한 번 누르는 기관 안 작업이다. 저장 상태는 셋이고, 만료는
읽을 때 `expires_at`으로 계산한다(`services/admin_actions.py`). 회원 값은 두지 않는다.
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base, str_enum
from app.library.models.catalog import HoldingStatus


class ActionKind(StrEnum):
    HOLDING_STATUS = "holding_status"


class ActionStatus(StrEnum):
    """저장하는 상태. 읽기 값에는 `expired`가 더 있다(`ActionState`)."""

    PROPOSED = "proposed"
    EXECUTED = "executed"
    CANCELLED = "cancelled"


class ActionState(StrEnum):
    """읽기 값: 저장 상태 + 만료."""

    PROPOSED = "proposed"
    EXECUTED = "executed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


# 사본 상태 작업이 바꿀 수 있는 상태
TARGET_STATUSES = (HoldingStatus.LOST, HoldingStatus.DAMAGED, HoldingStatus.WITHDRAWN)


class AdminAction(Base):
    __tablename__ = "admin_actions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["library_id", "holding_id"],
            ["holdings.library_id", "holdings.id"],
            name="fk_admin_actions_library_id_holding_id_holdings",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "target_status IN ('lost', 'damaged', 'withdrawn')", name="target_status_allowed"
        ),
        CheckConstraint(
            "NOT closes_loan OR (expected_status = 'on_loan' AND target_status = 'lost')",
            name="closes_loan_only_lost_on_loan",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    library_id: Mapped[int] = mapped_column(ForeignKey("libraries.id", ondelete="RESTRICT"))
    kind: Mapped[ActionKind] = mapped_column(str_enum(ActionKind, "admin_action_kind"))
    status: Mapped[ActionStatus] = mapped_column(
        str_enum(ActionStatus, "admin_action_status"),
        server_default=ActionStatus.PROPOSED.value,
    )
    holding_id: Mapped[int] = mapped_column(Integer, index=True)
    target_status: Mapped[HoldingStatus] = mapped_column(
        str_enum(HoldingStatus, "admin_action_target_status")
    )
    expected_status: Mapped[HoldingStatus] = mapped_column(
        str_enum(HoldingStatus, "admin_action_expected_status")
    )
    closes_loan: Mapped[bool] = mapped_column(Boolean, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    executed_by: Mapped[int | None] = mapped_column(
        ForeignKey("staff_users.id", ondelete="SET NULL")
    )
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
