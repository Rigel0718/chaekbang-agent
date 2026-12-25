"""[agent/admin] 분석 SQL tool: 결과 표, 기록, 기관 분리, 프롬프트의 view 목록."""

import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.models import AgentStep
from app.agent.runner import ResultEvent, run
from app.agent.tools import ToolContext
from app.features.children.analytics import admin_extension
from app.library.admin_agent import build_admin_profile
from app.library.schemas.admin_results import TableResult
from app.library.sql_analytics.run import load_catalog
from app.library.sql_tools import RUN_ANALYTICS_QUERY, RUN_ANALYTICS_QUERY_TOOL
from tests.agent.fakes import FakeLlm, call, tool_turn
from tests.conftest import Tenant
from tests.library.analytics_helpers import book, loan, member

WEEKDAYS = (
    "SELECT extract(dow FROM loaned_on) AS dow, count(*) AS loans FROM analytics.loans "
    "GROUP BY 1 ORDER BY 1"
)
CANARY_TITLE = "카나리아도서명"


def _query(sql: str, purpose: str = "요일별 대출") -> Any:
    return tool_turn(call(RUN_ANALYTICS_QUERY, {"sql": sql, "purpose": purpose}))


def _answer(message: str = "요일별로 세었어요.") -> Any:
    return tool_turn(call("submit_answer", {"message": message, "unsupported": None}, "answer"))


async def _run(session: AsyncSession, llm: FakeLlm, library_id: int) -> list[Any]:
    profile = build_admin_profile([admin_extension()])
    return [
        e
        async for e in run(
            session=session, llm=llm, profile=profile, library_id=library_id, user_text="요일별?"
        )
    ]


async def _loans_on_seven_days(session: AsyncSession, library_id: int) -> None:
    _, holdings = await book(session, library_id, *(["available"] * 7), title=CANARY_TITLE)
    who = await member(session, library_id)
    for i, h in enumerate(holdings):
        day = h["created_at"].date().replace(day=1 + i)
        await loan(session, h, who, day, day)


async def _steps(session: AsyncSession, library_id: int) -> list[AgentStep]:
    rows = await session.scalars(
        select(AgentStep)
        .where(AgentStep.library_id == library_id, AgentStep.name == RUN_ANALYTICS_QUERY)
        .order_by(AgentStep.run_id, AgentStep.seq)
    )
    return list(rows)


async def test_result_table_event(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/admin] 분석 SQL 결과와 기록 / 결과 표"""
    await _loans_on_seven_days(session, library_a.id)
    llm = FakeLlm([_query(WEEKDAYS), _answer()])
    events = await _run(session, llm, library_a.id)
    tables = [e.value for e in events if isinstance(e, ResultEvent)]
    assert len(tables) == 1
    table = tables[0]
    assert isinstance(table, TableResult)
    assert table.title == "요일별 대출" and table.columns == ["dow", "loans"]
    assert len(table.rows) == 7 and sorted(r[0] for r in table.rows) == list(range(7))


async def test_record_has_sql_and_reason_without_rows(
    session: AsyncSession, library_a: Tenant
) -> None:
    """[agent/admin] 분석 SQL 결과와 기록 / 기록"""
    await _loans_on_seven_days(session, library_a.id)
    rejected = "SELECT title FROM public.library_books"
    passed = "SELECT title, count(*) AS n FROM library_books GROUP BY title"
    llm = FakeLlm([_query(rejected, "도서명"), _query(passed, "도서명별"), _answer()])
    await _run(session, llm, library_a.id)
    first, second = await _steps(session, library_a.id)
    assert first.detail == {
        "sql": rejected,
        "purpose": "도서명",
        "status": "rejected",
        "reason": "table",
        "row_count": 0,
        "truncated": False,
    }
    assert second.detail["status"] == "ok" and second.detail["row_count"] == 1
    assert CANARY_TITLE not in json.dumps(second.detail, ensure_ascii=False).replace(passed, "")
    # 거절 이유는 LLM이 받는다(고쳐 다시 부르도록)
    sent = json.dumps(llm.requests[1]["messages"][-1].content, ensure_ascii=False)
    assert "rejected" in sent and "table" in sent


async def test_rejected_query_has_no_table(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/admin] 분석 SQL 결과와 기록: 거절된 호출은 표를 내지 않는다"""
    llm = FakeLlm([_query("SELECT member_id FROM analytics.loans"), _answer("못 해요.")])
    events = await _run(session, llm, library_a.id)
    assert not [e for e in events if isinstance(e, ResultEvent)]


async def test_tool_sees_only_its_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[library/sql-analytics] 분석 view의 기관 범위: A 기관 실행기에서 B 기관 행이 안 보인다"""
    await _loans_on_seven_days(session, library_b.id)
    data = RUN_ANALYTICS_QUERY_TOOL.input_model.model_validate(
        {"sql": "SELECT count(*) AS n FROM analytics.loans", "purpose": "대출 수"}
    )
    a = await RUN_ANALYTICS_QUERY_TOOL.handler(ToolContext(library_a.id, session), data)
    b = await RUN_ANALYTICS_QUERY_TOOL.handler(ToolContext(library_b.id, session), data)
    assert a["rows"] == [[0]] and b["rows"] == [[7]]


def test_input_has_no_library_value() -> None:
    """[agent/admin] 분석 SQL tool: 입력에 기관 값이 없고 SQL·목적은 기록한다"""
    fields = set(RUN_ANALYTICS_QUERY_TOOL.input_model.model_fields)
    assert fields == {"sql", "purpose"}
    assert RUN_ANALYTICS_QUERY_TOOL.record_fields == ("sql", "purpose")


_VIEW_LINE = re.compile(r"^- analytics\.(\w+)\(([^)]*)\)", re.MULTILINE)


async def test_prompt_view_list_matches_db(session: AsyncSession) -> None:
    """[agent/admin] 분석 SQL: 프롬프트의 view·칸 목록이 DB와 같다(어린이 view는 기능 문구)"""
    prompt = build_admin_profile([admin_extension()]).system_prompt
    listed = {
        name: tuple(c.strip() for c in cols.split(",")) for name, cols in _VIEW_LINE.findall(prompt)
    }
    children = {
        m.group(1): tuple(c.strip() for c in m.group(2).split(","))
        for m in re.finditer(r"view analytics\.(\w+)\(([^)]*)\)", prompt)
    }
    assert {**listed, **children} == dict(await load_catalog(session))
    base = build_admin_profile().system_prompt
    assert "library_book_audiences" not in base
