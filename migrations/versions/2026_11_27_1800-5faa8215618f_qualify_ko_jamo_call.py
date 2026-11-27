"""qualify ko_jamo call: 백업이 복원되도록 ko_jamo_starts가 public.ko_jamo를 부른다

pg_restore는 search_path를 비운 채 테이블을 만든다. books·library_books의 생성 열이 쓰는
ko_jamo_starts(SQL 함수)가 ko_jamo를 스키마 이름 없이 부르면 그때 "function ko_jamo(text) does not
exist"로 복원이 멈춘다. 함수 본문의 호출 하나만 바꾸고 결과 값은 같으므로 저장된 찾기 키는 다시
계산하지 않는다. SET search_path를 함수에 걸지 않는 것은 SQL 함수 인라인을 막지 않기 위해서다.

Revision ID: 5faa8215618f
Revises: 949a92d2205d
Create Date: 2026-11-27 18:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5faa8215618f"
down_revision: str | Sequence[str] | None = "949a92d2205d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 전각 영문·숫자·기호(U+FF01~U+FF5E)와 같은 자리의 반각. app/core/text.py의 표와 같다.
# 마이그레이션은 그때의 값으로 고정한다(앱 코드를 import하지 않는다).
FULLWIDTH = "".join(chr(code) for code in range(0xFF01, 0xFF5F))
HALFWIDTH = "".join(chr(code) for code in range(0x21, 0x7F))


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


# 49392728f35a의 정의에서 ko_jamo 호출만 public.ko_jamo로 바꿨다. 결과 값은 같다.
KO_JAMO_STARTS = (
    """
CREATE OR REPLACE FUNCTION ko_jamo_starts(value text) RETURNS text[]
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
SELECT coalesce(array_agg(array_to_string(x.words[i:], '') ORDER BY i), ARRAY[]::text[])
FROM (SELECT btrim(regexp_replace(
        regexp_replace(normalize(value, NFC), '[​﻿]', '', 'g'), '[\\s ]+', ' ', 'g'
    ), ' ') AS cleaned) AS c,
LATERAL (SELECT regexp_replace(
    regexp_replace(c.cleaned, '\\[[^]]*\\]', ' ', 'g'), '\\([^)]*\\)', ' ', 'g'
) AS t) AS closed,
LATERAL (SELECT regexp_replace(
    regexp_replace(closed.t, '[(\\[].*$', ' '), ' \\+ .*$', ' '
) AS t) AS rest,
LATERAL (SELECT coalesce(
    nullif(btrim(regexp_replace(rest.t, ' +', ' ', 'g'), ' '), ''), c.cleaned
) AS title) AS e,
LATERAL (SELECT string_to_array(
    nullif(public.ko_jamo(lower(translate(e.title, """
    + _literal(FULLWIDTH)
    + ", "
    + _literal(HALFWIDTH)
    + """))), ''), ' '
) AS words) AS x,
generate_subscripts(x.words, 1) AS i
$$
"""
)

# 되돌릴 때 쓰는 이전 정의(49392728f35a, ko_jamo를 스키마 이름 없이 부른다)
PREVIOUS_KO_JAMO_STARTS = (
    """
CREATE OR REPLACE FUNCTION ko_jamo_starts(value text) RETURNS text[]
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
SELECT coalesce(array_agg(array_to_string(x.words[i:], '') ORDER BY i), ARRAY[]::text[])
FROM (SELECT btrim(regexp_replace(
        regexp_replace(normalize(value, NFC), '[​﻿]', '', 'g'), '[\\s ]+', ' ', 'g'
    ), ' ') AS cleaned) AS c,
LATERAL (SELECT regexp_replace(
    regexp_replace(c.cleaned, '\\[[^]]*\\]', ' ', 'g'), '\\([^)]*\\)', ' ', 'g'
) AS t) AS closed,
LATERAL (SELECT regexp_replace(
    regexp_replace(closed.t, '[(\\[].*$', ' '), ' \\+ .*$', ' '
) AS t) AS rest,
LATERAL (SELECT coalesce(
    nullif(btrim(regexp_replace(rest.t, ' +', ' ', 'g'), ' '), ''), c.cleaned
) AS title) AS e,
LATERAL (SELECT string_to_array(
    nullif(ko_jamo(lower(translate(e.title, """
    + _literal(FULLWIDTH)
    + ", "
    + _literal(HALFWIDTH)
    + """))), ''), ' '
) AS words) AS x,
generate_subscripts(x.words, 1) AS i
$$
"""
)


def upgrade() -> None:
    op.execute(KO_JAMO_STARTS)


def downgrade() -> None:
    op.execute(PREVIOUS_KO_JAMO_STARTS)
