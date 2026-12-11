"""add children analytics view

어린이 기능(`app/features/children/`)의 분석 view. 기관 도서마다 어린이 구분 하나이고, 저장된
근거가 없으면 `general`이다(어린이 기능의 기본값). 공통 코드는 이 view 이름을 모른다. 자연어 SQL의
검사는 `analytics` 스키마의 view 목록을 DB에서 읽는다.

Revision ID: c2e7a9f4b581
Revises: b8d4f2a6c913
Create Date: 2026-12-12 12:10:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c2e7a9f4b581"
down_revision: str | Sequence[str] | None = "b8d4f2a6c913"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROLE = "chaekbang_analytics"
LIBRARY = "nullif(current_setting('app.library_id', true), '')::int"


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
        f"""
        CREATE VIEW analytics.library_book_audiences WITH (security_barrier = true) AS
        SELECT lb.id AS library_book_id, coalesce(a.audience, 'general') AS audience
        FROM public.library_books lb
        LEFT JOIN public.library_book_audiences a
            ON a.library_id = lb.library_id AND a.library_book_id = lb.id
        WHERE lb.library_id = {LIBRARY}
        """
    )
    op.execute(f"GRANT SELECT ON analytics.library_book_audiences TO {ROLE}")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP VIEW analytics.library_book_audiences")
