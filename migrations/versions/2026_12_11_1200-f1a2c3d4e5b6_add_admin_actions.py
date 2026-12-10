"""add admin actions

작업 요청(add-admin-action-confirm): 운영 에이전트가 제안하고 관리자가 확인하면 코드가 실행하는
일. 첫 종류는 사본 상태 바꾸기다. 회원 값은 없다. 되돌리면 테이블을 지운다.

Revision ID: f1a2c3d4e5b6
Revises: e3b7a9c15d42
Create Date: 2026-12-11 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f1a2c3d4e5b6"
down_revision: str | Sequence[str] | None = "e3b7a9c15d42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HOLDING_STATUSES = ("available", "on_loan", "lost", "damaged", "withdrawn")


def _holding_status(name: str) -> sa.Enum:
    return sa.Enum(
        *HOLDING_STATUSES, name=name, native_enum=False, create_constraint=True, length=32
    )


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "admin_actions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("library_id", sa.Integer(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "holding_status",
                name="admin_action_kind",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "proposed",
                "executed",
                "cancelled",
                name="admin_action_status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            server_default="proposed",
            nullable=False,
        ),
        sa.Column("holding_id", sa.Integer(), nullable=False),
        sa.Column("target_status", _holding_status("admin_action_target_status"), nullable=False),
        sa.Column(
            "expected_status", _holding_status("admin_action_expected_status"), nullable=False
        ),
        sa.Column("closes_loan", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("executed_by", sa.Integer(), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "target_status IN ('lost', 'damaged', 'withdrawn')",
            name=op.f("ck_admin_actions_target_status_allowed"),
        ),
        sa.CheckConstraint(
            "NOT closes_loan OR (expected_status = 'on_loan' AND target_status = 'lost')",
            name=op.f("ck_admin_actions_closes_loan_only_lost_on_loan"),
        ),
        sa.ForeignKeyConstraint(
            ["executed_by"],
            ["staff_users.id"],
            name=op.f("fk_admin_actions_executed_by_staff_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["library_id", "holding_id"],
            ["holdings.library_id", "holdings.id"],
            name="fk_admin_actions_library_id_holding_id_holdings",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["library_id"],
            ["libraries.id"],
            name=op.f("fk_admin_actions_library_id_libraries"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_admin_actions")),
    )
    op.create_index(
        op.f("ix_admin_actions_holding_id"), "admin_actions", ["holding_id"], unique=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_admin_actions_holding_id"), table_name="admin_actions")
    op.drop_table("admin_actions")
