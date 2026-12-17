"""finish registration review

finish-registration-review
- 등록 후보의 소개 칸: 관리자가 고친 소개. 비면 고치지 않은 것이다.
- 등록 후보의 권수 칸: 등록하면 그 수만큼 사본을 만든다. 여러 권이면 등록번호를 비운다.
- 예전 파일 등록의 기록(`holding_imports`)을 지운다. 등록한 책은 `holdings`에 있다. 기록은 되돌려도
  살아나지 않으므로 배포 전에 백업한다.

Revision ID: f7b3d9e1a264
Revises: e6a1c4d8b253
Create Date: 2026-12-18 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "f7b3d9e1a264"
down_revision: str | Sequence[str] | None = "e6a1c4d8b253"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CANDIDATES = "registration_candidates"
DESCRIPTION_LENGTH = f"ck_{CANDIDATES}_description_length"
COPIES_RANGE = f"ck_{CANDIDATES}_copies_range"
COPIES_UNNUMBERED = f"ck_{CANDIDATES}_copies_unnumbered"


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(CANDIDATES, sa.Column("description", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f(DESCRIPTION_LENGTH), CANDIDATES, "char_length(description) BETWEEN 1 AND 800"
    )
    op.add_column(CANDIDATES, sa.Column("copies", sa.Integer(), server_default="1", nullable=False))
    op.create_check_constraint(op.f(COPIES_RANGE), CANDIDATES, "copies BETWEEN 1 AND 99")
    op.create_check_constraint(
        op.f(COPIES_UNNUMBERED), CANDIDATES, "copies = 1 OR accession_number IS NULL"
    )
    op.drop_table("holding_imports")


def downgrade() -> None:
    """Downgrade schema. `holding_imports`는 빈 테이블로 다시 만든다."""
    op.create_table(
        "holding_imports",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("library_id", sa.Integer(), nullable=False),
        sa.Column("staff_user_id", sa.Integer(), nullable=False),
        sa.Column("filename", sa.String(length=300), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "preview",
                "applied",
                name="import_status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            server_default="preview",
            nullable=False,
        ),
        sa.Column("column_mapping", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("rows", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["library_id", "staff_user_id"],
            ["staff_users.library_id", "staff_users.id"],
            name="fk_holding_imports_library_id_staff_user_id_staff_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["library_id"],
            ["libraries.id"],
            name=op.f("fk_holding_imports_library_id_libraries"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_holding_imports")),
        sa.UniqueConstraint("library_id", "id", name="uq_holding_imports_library_id_id"),
    )
    op.drop_constraint(op.f(COPIES_UNNUMBERED), CANDIDATES, type_="check")
    op.drop_constraint(op.f(COPIES_RANGE), CANDIDATES, type_="check")
    op.drop_column(CANDIDATES, "copies")
    op.drop_constraint(op.f(DESCRIPTION_LENGTH), CANDIDATES, type_="check")
    op.drop_column(CANDIDATES, "description")
