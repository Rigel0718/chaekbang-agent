"""분석 SQL 실행. 검사(`check.py`)를 통과한 SQL만 받는다.

부르는 쪽 세션의 트랜잭션 안에 SAVEPOINT를 열고, 그 안에서 읽기 전용·시간 상한·기관 값·검색
경로를 정한 뒤 분석 역할로 바꿔 한 번 돌리고, 결과와 관계없이 SAVEPOINT로 되돌린다. 되돌리면
역할, 기관 값, 시간 상한, 읽기 전용이 모두 전과 같아진다(design 결정 1).

    SAVEPOINT
    SET LOCAL transaction_read_only = on
    SET LOCAL statement_timeout = '3s'
    SELECT set_config('app.library_id', <코드가 정한 기관>, true)   -- 역할을 바꾸기 전, 앱 계정으로
    SET LOCAL search_path = analytics
    SET LOCAL ROLE chaekbang_analytics
    SELECT * FROM (<SQL>) AS q LIMIT 51
    ROLLBACK TO SAVEPOINT

SQL은 드라이버의 준비된 문장(asyncpg)으로 보내므로 문장이 둘이면 DB가 거절한다. 전체 행 수는 세지
않는다(비싼 질의를 두 번 돌지 않게). 상한을 하나 넘겨 읽어 잘렸는지만 안다.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.core.config import get_settings
from app.library.sql_analytics.check import SCHEMA, Catalog

Cell = str | int | float | None

LIBRARY_SETTING = "app.library_id"
TIMEOUT_SQLSTATE = "57014"  # query_canceled (statement_timeout)


@dataclass(frozen=True)
class QueryRows:
    columns: list[str]
    rows: list[list[Cell]]
    truncated: bool


class QueryFailed(Exception):
    """실행 중 DB 오류. `timeout`이면 시간 상한을 넘었다."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


_catalog: dict[str, tuple[str, ...]] | None = None


async def load_catalog(session: AsyncSession) -> Catalog:
    """`analytics` 스키마의 view와 칸. 프로세스에서 한 번 읽는다(마이그레이션으로만 바뀐다)."""
    global _catalog
    if _catalog is None:
        rows = await session.execute(
            text(
                "SELECT c.table_name, c.column_name FROM information_schema.columns c"
                " JOIN information_schema.views v"
                " ON v.table_schema = c.table_schema AND v.table_name = c.table_name"
                " WHERE c.table_schema = :schema ORDER BY c.table_name, c.ordinal_position"
            ),
            {"schema": SCHEMA},
        )
        catalog: dict[str, list[str]] = {}
        for table, column in rows:
            catalog.setdefault(table, []).append(column)
        _catalog = {name: tuple(cols) for name, cols in catalog.items()}
    return _catalog


def _cell(value: Any) -> Cell:
    if value is None or isinstance(value, str | int | float) and not isinstance(value, bool):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, date | datetime):
        return value.isoformat()
    return str(value)


def _pg_message(exc: DBAPIError) -> tuple[str | None, str]:
    orig = exc.orig
    sqlstate = getattr(orig, "sqlstate", None) or getattr(
        getattr(orig, "__cause__", None), "sqlstate", None
    )
    cause = getattr(orig, "__cause__", None) or orig
    message = str(cause).strip().splitlines()[0] if str(cause).strip() else type(cause).__name__
    return sqlstate, message[:300]


@asynccontextmanager
async def analytics_connection(
    session: AsyncSession, library_id: int
) -> AsyncIterator[AsyncConnection]:
    """분석 역할로 바꾼 연결. 나갈 때 결과와 관계없이 SAVEPOINT로 되돌린다.

    검사를 거치지 않으므로 `run_checked`와 DB 층만 보는 테스트만 쓴다.
    """
    settings = get_settings()
    savepoint = await session.begin_nested()
    try:
        conn = await session.connection()
        await conn.exec_driver_sql("SET LOCAL transaction_read_only = on")
        await conn.exec_driver_sql(
            f"SET LOCAL statement_timeout = '{int(settings.analytics_timeout_seconds)}s'"
        )
        await conn.execute(
            text("SELECT set_config(:name, :value, true)"),
            {"name": LIBRARY_SETTING, "value": str(int(library_id))},
        )
        await conn.exec_driver_sql(f"SET LOCAL search_path = {SCHEMA}")
        await conn.exec_driver_sql(f'SET LOCAL ROLE "{settings.analytics_role}"')
        yield conn
    finally:
        await savepoint.rollback()


async def run_checked(session: AsyncSession, library_id: int, sql: str) -> QueryRows:
    """검사를 통과한 SQL을 분석 역할로 돌린다. 실패하면 `QueryFailed`."""
    settings = get_settings()
    limit = settings.analytics_row_limit
    try:
        async with analytics_connection(session, library_id) as conn:
            result = await conn.exec_driver_sql(f"SELECT * FROM ({sql}) AS q LIMIT {limit + 1}")
            columns = list(result.keys())
            fetched = result.fetchall()
    except DBAPIError as exc:
        sqlstate, message = _pg_message(exc)
        if sqlstate == TIMEOUT_SQLSTATE:
            raise QueryFailed(
                "timeout", f"{settings.analytics_timeout_seconds}초 안에 끝나지 않았어요."
            ) from None
        raise QueryFailed("error", message) from None
    rows = [[_cell(v) for v in row] for row in fetched[:limit]]
    return QueryRows(columns=columns, rows=rows, truncated=len(fetched) > limit)
