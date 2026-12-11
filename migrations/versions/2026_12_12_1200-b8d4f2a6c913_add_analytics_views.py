"""add analytics views

자연어 SQL(add-admin-sql-analytics)이 읽는 `analytics` 스키마의 view 다섯과 읽기 전용 역할.

- view는 `current_setting('app.library_id')`(실행 코드가 트랜잭션 안에서 정함)로 기관을 거르고
  기관 칸을 내놓지 않는다. 값이 없으면 행이 0이다. `security_barrier`를 켠다.
- 역할 `chaekbang_analytics`(NOLOGIN)는 이 스키마 view의 SELECT만 한다. 역할은 클러스터 단위라
  없을 때만 만들고 downgrade에서 지우지 않는다(같은 클러스터의 테스트 DB와 개발 DB가 함께 쓴다).
  앱 계정에 역할을 주는 것도 클러스터 단위라 downgrade에서 거두지 않는다.
- `set_config`의 PUBLIC 실행 권한을 거둔다. 분석 역할이 기관 값이나 `session_authorization`을
  바꾸지 못하게 한다. 데이터베이스 단위이고 downgrade가 되돌린다. 앱 계정은 슈퍼유저라 그대로다.
- 분야 칸은 `app/library/analytics/fields.py`의 규칙을 SQL로 굳힌 것이다. 규칙이 바뀌면 새
  리비전으로 view를 다시 만든다(`tests/library/test_sql_analytics_views.py`가 비교한다).

어린이 구분 view는 어린이 기능의 리비전(`add_children_analytics_view`)이 만든다.

Revision ID: b8d4f2a6c913
Revises: a7c3e9d1f204
Create Date: 2026-12-12 12:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b8d4f2a6c913"
down_revision: str | Sequence[str] | None = "a7c3e9d1f204"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROLE = "chaekbang_analytics"
LIBRARY = "nullif(current_setting('app.library_id', true), '')::int"
SET_CONFIG = "pg_catalog.set_config(text, text, boolean)"
# `app/core/kdc.py`의 KDC_MAIN_CLASSES와 `fields.py`의 분류 없음(이 리비전 때의 값)
MAIN_CLASSES = (
    "총류",
    "철학",
    "종교",
    "사회과학",
    "자연과학",
    "기술과학",
    "예술",
    "언어",
    "문학",
    "역사",
)
UNCLASSIFIED = "분류 없음"
READABLE = r"'^\s*[0-9]{3}([^0-9]|$)'"


def _digit(value: str) -> str:
    return f"substr(ltrim({value}), 1, 1)"


def _field() -> str:
    digit = (
        "CASE"
        f" WHEN b.kdc ~ {READABLE} THEN {_digit('b.kdc')}"
        f" WHEN lb.kdc ~ {READABLE} THEN {_digit('lb.kdc')}"
        f" WHEN fc.call_number ~ {READABLE} THEN {_digit('fc.call_number')}"
        " END"
    )
    names = " ".join(f"WHEN '{i}' THEN '{name}'" for i, name in enumerate(MAIN_CLASSES))
    return f"CAST(CASE {digit} {names} ELSE '{UNCLASSIFIED}' END AS varchar)"


VIEWS = {
    "library_books": f"""
        WITH fc AS (
            SELECT DISTINCT ON (h.library_book_id) h.library_book_id, h.call_number
            FROM public.holdings h
            WHERE h.library_id = {LIBRARY}
            ORDER BY h.library_book_id, (h.status = 'withdrawn'), h.id
        )
        SELECT
            lb.id,
            coalesce(b.title, lb.title) AS title,
            coalesce(b.author, lb.author) AS author,
            coalesce(b.publisher, lb.publisher) AS publisher,
            CAST(extract(year FROM coalesce(b.published_date, lb.published_date)) AS int)
                AS published_year,
            coalesce(b.isbn, lb.isbn) AS isbn,
            {_field()} AS field,
            CAST(lb.created_at AS date) AS registered_on
        FROM public.library_books lb
        LEFT JOIN public.books b ON b.id = lb.book_id
        LEFT JOIN fc ON fc.library_book_id = lb.id
        WHERE lb.library_id = {LIBRARY}
    """,
    "holdings": f"""
        SELECT
            h.id,
            h.library_book_id,
            h.status,
            h.acquisition_type,
            h.status = 'withdrawn' AS withdrawn,
            CAST(h.created_at AS date) AS registered_on
        FROM public.holdings h
        WHERE h.library_id = {LIBRARY}
    """,
    "loans": f"""
        SELECT l.id, l.holding_id, l.member_id, l.loaned_on, l.due_on, l.returned_on
        FROM public.loans l
        WHERE l.library_id = {LIBRARY}
    """,
    "members": f"""
        SELECT m.id, CAST(m.created_at AS date) AS joined_on
        FROM public.members m
        WHERE m.library_id = {LIBRARY}
    """,
    "book_requests": f"""
        SELECT r.id, r.title, r.isbn, r.status, CAST(r.created_at AS date) AS requested_on
        FROM public.book_requests r
        WHERE r.library_id = {LIBRARY}
    """,
}


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{ROLE}') THEN
                CREATE ROLE {ROLE} NOLOGIN;
            END IF;
        END
        $$
        """
    )
    op.execute(f"GRANT {ROLE} TO CURRENT_USER")
    op.execute("CREATE SCHEMA analytics")
    op.execute("REVOKE ALL ON SCHEMA analytics FROM PUBLIC")
    op.execute(f"GRANT USAGE ON SCHEMA analytics TO {ROLE}")
    for name, body in VIEWS.items():
        op.execute(f"CREATE VIEW analytics.{name} WITH (security_barrier = true) AS {body}")
        op.execute(f"GRANT SELECT ON analytics.{name} TO {ROLE}")
    op.execute(f"REVOKE EXECUTE ON FUNCTION {SET_CONFIG} FROM PUBLIC")


def downgrade() -> None:
    """Downgrade schema. 역할과 역할 부여는 클러스터 단위라 남긴다."""
    op.execute(f"GRANT EXECUTE ON FUNCTION {SET_CONFIG} TO PUBLIC")
    for name in reversed(VIEWS):
        op.execute(f"DROP VIEW analytics.{name}")
    op.execute(f"REVOKE USAGE ON SCHEMA analytics FROM {ROLE}")
    op.execute("DROP SCHEMA analytics")
