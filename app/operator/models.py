"""운영자 계정과 로그인 세션. 어느 기관에도 속하지 않는다(`library_id`가 없다)."""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base, TimestampMixin


class OperatorUser(TimestampMixin, Base):
    __tablename__ = "operator_users"
    __table_args__ = (CheckConstraint("length(login_id) > 0", name="login_id_not_empty"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    login_id: Mapped[str] = mapped_column(String(100), unique=True)
    password_hash: Mapped[str] = mapped_column(String(300))
    is_active: Mapped[bool] = mapped_column(server_default="true")


class OperatorSession(TimestampMixin, Base):
    __tablename__ = "operator_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    operator_user_id: Mapped[int] = mapped_column(
        ForeignKey("operator_users.id", ondelete="RESTRICT"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


__all__ = ["OperatorSession", "OperatorUser"]
