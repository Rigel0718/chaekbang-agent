"""move overdue notice template to library

연체 안내 기본 양식(simplify-overdue-notice-template): 안내문 틀 테이블(승인 흐름)을 기관의 칸
하나(`libraries.overdue_notice_body`, 비면 코드의 기본 양식)로 바꾼다. 기관마다 마지막으로 확정된
틀(`executed_at`이 가장 늦고, 같으면 id가 큰 것)의 문장을 칸으로 옮긴다. 승인 대기·초안·반려 틀은
쓰이지 않던 문장이라 버린다. 되돌리면 칸에 값이 있는 기관마다 그 문장의 확정 틀 한 행을 만든다.

Revision ID: 47a98d1cd8dd
Revises: 5faa8215618f
Create Date: 2026-12-05 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "47a98d1cd8dd"
down_revision: str | Sequence[str] | None = "5faa8215618f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("libraries", sa.Column("overdue_notice_body", sa.String(length=300)))
    op.create_check_constraint(
        op.f("ck_libraries_overdue_notice_body_length"),
        "libraries",
        "overdue_notice_body IS NULL OR length(overdue_notice_body) BETWEEN 1 AND 300",
    )
    op.execute(
        """
        UPDATE libraries AS l
        SET overdue_notice_body = t.body
        FROM (
            SELECT DISTINCT ON (library_id) library_id, body
            FROM overdue_notice_templates
            WHERE status = 'confirmed'
            ORDER BY library_id, executed_at DESC NULLS LAST, id DESC
        ) AS t
        WHERE l.id = t.library_id
        """
    )
    op.drop_index(
        "ix_overdue_notice_templates_library_status_executed", table_name="overdue_notice_templates"
    )
    op.drop_table("overdue_notice_templates")


def downgrade() -> None:
    """Downgrade schema."""
    op.create_table(
        "overdue_notice_templates",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("library_id", sa.Integer(), nullable=False),
        sa.Column("body", sa.String(length=300), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected_reason", sa.String(length=200), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "draft",
                "pending_approval",
                "approved",
                "published",
                "confirmed",
                "archived",
                name="approval_status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            server_default="draft",
            nullable=False,
        ),
        sa.Column("approved_by", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(body) > 0", name=op.f("ck_overdue_notice_templates_body_not_empty")
        ),
        sa.ForeignKeyConstraint(
            ["approved_by"],
            ["staff_users.id"],
            name=op.f("fk_overdue_notice_templates_approved_by_staff_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["staff_users.id"],
            name=op.f("fk_overdue_notice_templates_created_by_staff_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["library_id"],
            ["libraries.id"],
            name=op.f("fk_overdue_notice_templates_library_id_libraries"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_overdue_notice_templates")),
        sa.UniqueConstraint("library_id", "id", name="uq_overdue_notice_templates_library_id_id"),
    )
    op.create_index(
        "ix_overdue_notice_templates_library_status_executed",
        "overdue_notice_templates",
        ["library_id", "status", "executed_at"],
        unique=False,
    )
    op.execute(
        """
        INSERT INTO overdue_notice_templates
            (library_id, body, status, approved_at, executed_at)
        SELECT id, overdue_notice_body, 'confirmed', now(), now()
        FROM libraries
        WHERE overdue_notice_body IS NOT NULL
        """
    )
    op.drop_constraint(op.f("ck_libraries_overdue_notice_body_length"), "libraries", type_="check")
    op.drop_column("libraries", "overdue_notice_body")
