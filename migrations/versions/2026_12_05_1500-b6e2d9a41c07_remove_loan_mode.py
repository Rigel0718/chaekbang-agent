"""remove loan mode

운영 방식 없애기(remove-loan-mode): 모든 기관이 이 시스템에서 대출한다.
1. 예전 외부 대출 기관(`loan_mode = 'external'`)의 대출 중(`on_loan`) 사본 중 반납 안 된 대출 행이
   없는 것을 대출 가능(`available`)으로 바꾼다. 이 시스템으로는 반납할 수 없던 사본이다. 자체 대출
   기관의 사본(실험 장서의 상태 표본 등)은 건드리지 않는다. 칸이 있을 때 걸러야 해서 먼저 한다.
2. `libraries.loan_mode` 칸과 검사 제약을 지운다.
3. 사본의 대출 상태 갱신 시각 `holdings.last_synced_at`을 지운다(읽는 곳이 없다).

되돌리면 모든 기관이 `internal`이 되고 갱신 시각은 비어 있다.
1에서 바꾼 사본 상태는 되돌리지 않는다.

Revision ID: b6e2d9a41c07
Revises: 47a98d1cd8dd
Create Date: 2026-12-05 15:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b6e2d9a41c07"
down_revision: str | Sequence[str] | None = "47a98d1cd8dd"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONSTRAINT = "ck_libraries_loan_mode"


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
        "UPDATE holdings SET status = 'available', updated_at = now() "
        "FROM libraries "
        "WHERE holdings.library_id = libraries.id "
        "AND libraries.loan_mode = 'external' "
        "AND holdings.status = 'on_loan' "
        "AND NOT EXISTS (SELECT 1 FROM loans "
        "WHERE loans.holding_id = holdings.id AND loans.returned_on IS NULL)"
    )
    op.execute(f"ALTER TABLE libraries DROP CONSTRAINT {CONSTRAINT}")
    op.drop_column("libraries", "loan_mode")
    op.drop_column("holdings", "last_synced_at")


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column("holdings", sa.Column("last_synced_at", sa.DateTime(timezone=True)))
    op.add_column(
        "libraries",
        sa.Column("loan_mode", sa.String(length=32), nullable=False, server_default="internal"),
    )
    op.execute(
        f"ALTER TABLE libraries ADD CONSTRAINT {CONSTRAINT}"
        " CHECK (loan_mode IN ('external', 'internal'))"
    )
