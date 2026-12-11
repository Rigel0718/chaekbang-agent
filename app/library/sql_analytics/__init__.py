"""운영 에이전트가 쓴 분석 SQL을 믿지 않고 실행하는 길(`library/sql-analytics` 스펙).

막는 층은 셋이고 하나가 뚫려도 나머지가 막는다.

1. DB 권한: 로그인하지 않는 역할 `chaekbang_analytics`는 `analytics` 스키마 view의 SELECT만 하고,
   읽기 전용 트랜잭션에서 돈다. `set_config`를 부를 수 없다(마이그레이션 `add_analytics_views`).
2. view의 기관 범위: view가 `current_setting('app.library_id')`로 현재 기관의 행만 내놓고 기관 칸이
   없다. 그 값은 실행 코드(`run.py`)가 역할을 바꾸기 전에 정한다.
3. 코드 검사(`check.py`): 문장 하나, SELECT만, analytics view만, 허용 함수만, 맨 바깥 결과에 회원
   한 명씩의 줄 없음.

`query_analytics`가 검사와 실행을 묶는다. tool(`app/library/sql_tools.py`)이 이 함수만 부른다.
"""

from typing import Literal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.library.sql_analytics.check import Passed, Reason, check_sql
from app.library.sql_analytics.run import Cell, QueryFailed, load_catalog, run_checked

Status = Literal["ok", "rejected", "failed"]


class AnalyticsResult(BaseModel):
    """분석 SQL 하나의 결과: 표이거나 거절·실패 이유 하나."""

    status: Status
    reason: str | None  # 거절이면 `Reason`, 실패면 timeout·error
    message: str | None
    columns: list[str]
    rows: list[list[Cell]]
    row_count: int
    truncated: bool


async def query_analytics(session: AsyncSession, library_id: int, sql: str) -> AnalyticsResult:
    checked = check_sql(sql, await load_catalog(session), clock.today())
    if not isinstance(checked, Passed):
        return AnalyticsResult(
            status="rejected",
            reason=checked.reason.value,
            message=checked.message,
            columns=[],
            rows=[],
            row_count=0,
            truncated=False,
        )
    try:
        found = await run_checked(session, library_id, checked.sql)
    except QueryFailed as exc:
        return AnalyticsResult(
            status="failed",
            reason=exc.kind,
            message=exc.message,
            columns=[],
            rows=[],
            row_count=0,
            truncated=False,
        )
    return AnalyticsResult(
        status="ok",
        reason=None,
        message=None,
        columns=found.columns,
        rows=found.rows,
        row_count=len(found.rows),
        truncated=found.truncated,
    )


__all__ = ["AnalyticsResult", "Reason", "query_analytics"]
