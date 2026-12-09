"""add compact search columns: ko_compact function and generated columns

Revision ID: e3b7a9c15d42
Revises: c4f81a2d7e55
Create Date: 2026-12-10 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e3b7a9c15d42"
down_revision: str | Sequence[str] | None = "c4f81a2d7e55"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# app/core/text.py의 compact와 같은 규칙: NFC, 전각(U+FF01~U+FF5E) → 반각(U+0021~U+007E),
# 공백(\s, U+00A0)과 보이지 않는 글자(U+200B, U+FEFF) 지우기, 소문자.
# 앱 코드를 import하지 않는다. 규칙을 바꾸면 새 리비전으로 함수와 열을 다시 만든다.
# tests/core/test_text.py가 두 쪽의 결과를 DB에서 비교한다.
FULLWIDTH = "".join(chr(code) for code in range(0xFF01, 0xFF5F))
HALFWIDTH = "".join(chr(code) for code in range(0x21, 0x7F))
REMOVED = "[\\s ​﻿]"


def _literal(value: str) -> str:
    """SQL 문자열 상수(standard_conforming_strings: 역슬래시는 그대로, 작은따옴표만 두 번)."""
    return "'" + value.replace("'", "''") + "'"


KO_COMPACT = f"""
CREATE FUNCTION ko_compact(value text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $compact$
    SELECT lower(regexp_replace(
        translate(normalize(value, NFC), {_literal(FULLWIDTH)}, {_literal(HALFWIDTH)}),
        {_literal(REMOVED)}, '', 'g'
    ))
$compact$
"""

COLUMNS = {
    "books": ("title", "subtitle", "series_name", "author", "description"),
    "library_books": ("title", "author", "description"),
}


def upgrade() -> None:
    op.execute(KO_COMPACT)
    for table, sources in COLUMNS.items():
        for source in sources:
            op.add_column(
                table,
                sa.Column(
                    f"{source}_compact",
                    sa.Text(),
                    sa.Computed(f"ko_compact({source})", persisted=True),
                    nullable=True,
                ),
            )


def downgrade() -> None:
    for table, sources in COLUMNS.items():
        for source in sources:
            op.drop_column(table, f"{source}_compact")
    op.execute("DROP FUNCTION IF EXISTS ko_compact(text)")
