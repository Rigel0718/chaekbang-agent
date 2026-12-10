"""add overdue messages

연체 문자(add-overdue-message-send): 승인받아 보내는 묶음과 건별 기록, 회원의 문자 수신 거부 칸.
회원 값과 채운 문안은 저장하지 않는다. 되돌리면 발송 기록과 수신 거부 표시가 사라진다.

Revision ID: a7c3e9d1f204
Revises: f1a2c3d4e5b6
Create Date: 2026-12-11 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7c3e9d1f204"
down_revision: str | Sequence[str] | None = "f1a2c3d4e5b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=32)


def _time(name: str, **kwargs) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), **kwargs)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "members",
        sa.Column("message_opt_out", sa.Boolean(), server_default="false", nullable=False),
    )
    op.create_unique_constraint("uq_loans_library_id_id", "loans", ["library_id", "id"])
    op.create_table(
        "overdue_message_batches",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("library_id", sa.Integer(), nullable=False),
        sa.Column("body", sa.String(length=300), nullable=False),
        sa.Column("target_date", sa.Date(), nullable=False),
        sa.Column("sender", sa.String(length=32), nullable=False),
        sa.Column("opted_out_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("no_phone_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("not_mobile_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("recently_sent_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "status",
            _enum(
                "approval_status",
                "draft",
                "pending_approval",
                "approved",
                "published",
                "confirmed",
                "archived",
            ),
            server_default="draft",
            nullable=False,
        ),
        sa.Column("approved_by", sa.Integer(), nullable=True),
        _time("approved_at", nullable=True),
        _time("executed_at", nullable=True),
        sa.Column("rejected_reason", sa.String(length=200), nullable=True),
        _time("created_at", server_default=sa.text("now()"), nullable=False),
        _time("updated_at", server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "length(body) BETWEEN 1 AND 300",
            name=op.f("ck_overdue_message_batches_body_length"),
        ),
        sa.ForeignKeyConstraint(
            ["approved_by"],
            ["staff_users.id"],
            name=op.f("fk_overdue_message_batches_approved_by_staff_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["library_id"],
            ["libraries.id"],
            name=op.f("fk_overdue_message_batches_library_id_libraries"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_overdue_message_batches")),
        sa.UniqueConstraint("library_id", "id", name="uq_overdue_message_batches_library_id_id"),
    )
    op.create_index(
        "uq_overdue_message_batches_open",
        "overdue_message_batches",
        ["library_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending_approval', 'approved')"),
    )
    op.create_table(
        "overdue_messages",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("library_id", sa.Integer(), nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("loan_id", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            _enum(
                "overdue_message_status",
                "queued",
                "sending",
                "sent",
                "failed",
                "skipped",
                "unknown",
            ),
            server_default="queued",
            nullable=False,
        ),
        sa.Column(
            "reason",
            _enum(
                "overdue_message_reason",
                "returned",
                "opted_out",
                "no_phone",
                "not_mobile",
                "rejected",
                "expired",
            ),
            nullable=True,
        ),
        _time("attempted_at", nullable=True),
        sa.ForeignKeyConstraint(
            ["library_id", "batch_id"],
            ["overdue_message_batches.library_id", "overdue_message_batches.id"],
            name="fk_overdue_messages_library_id_batch_id_batches",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["library_id", "loan_id"],
            ["loans.library_id", "loans.id"],
            name="fk_overdue_messages_library_id_loan_id_loans",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["library_id"],
            ["libraries.id"],
            name=op.f("fk_overdue_messages_library_id_libraries"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_overdue_messages")),
        sa.UniqueConstraint("batch_id", "loan_id", name="uq_overdue_messages_batch_id_loan_id"),
    )
    op.create_index(
        op.f("ix_overdue_messages_loan_id"), "overdue_messages", ["loan_id"], unique=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_overdue_messages_loan_id"), table_name="overdue_messages")
    op.drop_table("overdue_messages")
    op.drop_index(
        "uq_overdue_message_batches_open",
        table_name="overdue_message_batches",
        postgresql_where=sa.text("status IN ('pending_approval', 'approved')"),
    )
    op.drop_table("overdue_message_batches")
    op.drop_constraint("uq_loans_library_id_id", "loans", type_="unique")
    op.drop_column("members", "message_opt_out")
