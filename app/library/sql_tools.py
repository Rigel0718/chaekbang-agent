"""운영 에이전트의 분석 SQL tool `run_analytics_query`. 검사·실행은 `sql_analytics`가 한다.

정해진 분석 tool로 답할 수 없는 질문(회원 집계, 요일별 대출, 여러 칸을 엮은 집계)에만 쓴다(프롬프트
규칙). 입력은 SQL과 목적 한 줄이고 기관 값은 없다. 결과는 표이거나 거절·실패 이유 하나이고, 거절·
실패도 오류가 아닌 결과로 돌려줘 LLM이 고쳐 다시 부를 수 있다(프롬프트가 한 턴 세 번까지로 둔다).

실행 기록에는 SQL 문장과 목적(입력), 상태·이유 종류·행 수·잘림(결과 요약)을 남기고 결과 행은
남기지 않는다. 화면에는 성공한 결과만 표로 낸다(칸 이름은 SQL의 별칭 그대로).
"""

from typing import Any

from pydantic import Field

from app.agent.tools import Tool, ToolContext, ToolInput
from app.library.schemas.admin_results import TableResult
from app.library.sql_analytics import AnalyticsResult, query_analytics
from app.library.sql_analytics.check import SQL_LIMIT

RUN_ANALYTICS_QUERY = "run_analytics_query"
PURPOSE_LIMIT = 100
RECORDED_OUTPUT = ("status", "reason", "row_count", "truncated")


class AnalyticsQueryInput(ToolInput):
    sql: str = Field(
        min_length=1,
        max_length=SQL_LIMIT,
        description="PostgreSQL SELECT 하나. analytics view만 읽는다. 기관 조건은 넣지 않는다",
    )
    purpose: str = Field(
        min_length=1,
        max_length=PURPOSE_LIMIT,
        description="무엇을 세는지 한 줄(표 제목이 된다). 예: 이번 달 책을 빌린 회원 수",
    )


async def _handler(ctx: ToolContext, data: AnalyticsQueryInput) -> dict[str, Any]:
    result = await query_analytics(ctx.session, ctx.library_id, data.sql)
    return result.model_dump(mode="json")


def _present(data: AnalyticsQueryInput, output: dict[str, Any]) -> TableResult | None:
    result = AnalyticsResult.model_validate(output)
    if result.status != "ok" or not result.columns:
        return None
    return TableResult(
        title=data.purpose,
        caption=None,
        columns=result.columns,
        rows=result.rows,
        bar_column=None,
        total=None,
        truncated=result.truncated,
    )


def _record_output(output: dict[str, Any]) -> dict[str, Any]:
    return {key: output[key] for key in RECORDED_OUTPUT}


RUN_ANALYTICS_QUERY_TOOL = Tool(
    RUN_ANALYTICS_QUERY,
    "분석 SQL: 정해진 분석 tool로 답할 수 없는 집계를 analytics view에 SELECT 하나로 센다. 결과는 "
    "status가 ok면 columns·rows(50행까지, truncated면 잘림), rejected·failed면 reason과 message다. "
    "회원 한 명씩의 줄은 낼 수 없다.",
    AnalyticsQueryInput,
    _handler,
    "기록을 세고 있어요",
    record_fields=("sql", "purpose"),
    present=_present,
    record_output=_record_output,
)
