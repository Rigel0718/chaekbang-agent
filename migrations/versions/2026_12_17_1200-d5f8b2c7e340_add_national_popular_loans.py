"""add national popular loans

도서관 정보나루의 전국 인기대출도서 순위(add-national-popular-books). 기관 공통 테이블이고 묶음,
순위, ISBN, 대출 수, 받은 날짜만 둔다. 되돌리면 저장된 순위가 사라진다(갱신 스크립트로 다시 받는다).

Revision ID: d5f8b2c7e340
Revises: c2e7a9f4b581
Create Date: 2026-12-17 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d5f8b2c7e340"
down_revision: str | Sequence[str] | None = "c2e7a9f4b581"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "national_popular_loans",
        sa.Column(
            "age_group",
            sa.Enum(
                "all",
                "children",
                name="loan_age_group",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("rank", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("isbn", sa.CHAR(length=13), nullable=False),
        sa.Column("loan_count", sa.Integer(), nullable=True),
        sa.Column("received_on", sa.Date(), nullable=False),
        sa.CheckConstraint("rank >= 1", name=op.f("ck_national_popular_loans_rank_positive")),
        sa.CheckConstraint(
            "isbn ~ '^[0-9]{13}$'", name=op.f("ck_national_popular_loans_isbn_format")
        ),
        sa.PrimaryKeyConstraint("age_group", "rank", name=op.f("pk_national_popular_loans")),
        sa.UniqueConstraint("age_group", "isbn", name="uq_national_popular_loans_age_group_isbn"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("national_popular_loans")
