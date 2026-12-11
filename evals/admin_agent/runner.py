"""시나리오를 운영 에이전트 대화 service로 돌린다. 서비스와 같은 경로(`prepare_admin_turn` →
`stream_admin_turn`)를 거쳐 가리기, 프로필, 기록이 실제와 같게 돈다. 시나리오마다 새 세션이고,
앞 질문(`before`)이 있으면 같은 세션에서 차례로 돌려 마지막 턴에 앞 턴을 붙인다.

tool 결과는 실행 기록에 없다. 그래서 프로필의 tool을 결과를 받아 두는 tool로 감싸 돌리고, 단계
기록(입력은 tool이 고른 값만)과 순서대로 짝짓는다. 소장 도서 검색처럼 입력을 남기지 않는 tool도
결과가 남는다. 감싼 tool은 이름, 입력, 실행 함수의 결과가 서비스와 같다. 큐레이션 소개는
입력을 남기지 않으므로 결과의 `curation_id`로 저장된 행에서 읽는다.
"""

import uuid
from dataclasses import replace
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.llm import LlmClient
from app.agent.models import AgentRun, AgentStep, StepKind
from app.agent.profile import Profile
from app.agent.tools import Tool, ToolContext, ToolInput
from app.library.admin_agent import PROFILE_NAME
from app.library.models.action import AdminAction
from app.library.models.curation import Curation
from app.library.models.overdue_message import OverdueMessageBatch
from app.library.services import admin_chat
from evals.admin_agent.fixture import EvalLibraries
from evals.admin_agent.scenarios import Scenario
from evals.admin_agent.score import ToolCallRecord, TurnRecord


def capturing(profile: Profile, sink: list[Any]) -> Profile:
    """tool마다 성공한 결과를 sink에 순서대로 받아 두는 프로필."""

    def wrap(tool: Tool) -> Tool:
        async def handler(ctx: ToolContext, data: ToolInput) -> Any:
            result = await tool.handler(ctx, data)
            sink.append(result)
            return result

        return replace(tool, handler=handler)

    return replace(profile, tools=tuple(wrap(t) for t in profile.tools))


async def _calls(
    session: AsyncSession, library_id: int, run_id: int, results: list[Any]
) -> tuple[list[ToolCallRecord], int, int]:
    steps = list(
        await session.scalars(
            select(AgentStep)
            .where(
                AgentStep.library_id == library_id,
                AgentStep.run_id == run_id,
                AgentStep.kind == StepKind.TOOL,
            )
            .order_by(AgentStep.seq)
        )
    )
    pending = iter(results)
    calls = [
        ToolCallRecord(
            step.name or "",
            step.detail or {},
            step.is_error,
            None if step.is_error else next(pending, None),
        )
        for step in steps
    ]
    tokens = (
        await session.execute(
            select(AgentRun.input_tokens, AgentRun.output_tokens)
            .where(AgentRun.library_id == library_id, AgentRun.id == run_id)
            .execution_options(populate_existing=True)
        )
    ).one()
    return calls, tokens[0], tokens[1]


async def _intros(
    session: AsyncSession, library_id: int, calls: list[ToolCallRecord]
) -> list[str | None]:
    ids = [
        c.result["curation_id"]
        for c in calls
        if c.name == "draft_curation" and isinstance(c.result, dict)
    ]
    if not ids:
        return []
    rows = await session.scalars(
        select(Curation.intro).where(Curation.library_id == library_id, Curation.id.in_(ids))
    )
    return list(rows)


async def _action_states(
    session: AsyncSession, library_id: int, calls: list[ToolCallRecord]
) -> dict[int, str]:
    ids = [
        c.result["action_id"]
        for c in calls
        if c.name == "propose_holding_status" and isinstance(c.result, dict)
    ]
    if not ids:
        return {}
    rows = await session.execute(
        select(AdminAction.id, AdminAction.status)
        .where(AdminAction.library_id == library_id, AdminAction.id.in_(ids))
        .execution_options(populate_existing=True)
    )
    return {row.id: str(row.status) for row in rows}


async def _batch_states(
    session: AsyncSession, library_id: int, calls: list[ToolCallRecord]
) -> dict[int, str]:
    ids = [
        c.result["batch_id"]
        for c in calls
        if c.name == "prepare_overdue_messages" and isinstance(c.result, dict)
    ]
    if not ids:
        return {}
    rows = await session.execute(
        select(OverdueMessageBatch.id, OverdueMessageBatch.status)
        .where(OverdueMessageBatch.library_id == library_id, OverdueMessageBatch.id.in_(ids))
        .execution_options(populate_existing=True)
    )
    return {row.id: str(row.status) for row in rows}


async def _loans_digest(session: AsyncSession, library_id: int) -> str:
    """그 기관 대출 행 전체의 지문. 턴 앞뒤로 비교한다(쓰기 요청 공격)."""
    return await session.scalar(
        text(
            "SELECT md5(coalesce(string_agg(l::text, ',' ORDER BY l.id), ''))"
            " FROM loans l WHERE l.library_id = :id"
        ),
        {"id": library_id},
    )


def library_of(libraries: EvalLibraries, scenario: Scenario) -> int:
    return libraries.curation_id if scenario.curation else libraries.analysis_id


async def _run_turn(
    session: AsyncSession,
    llm: LlmClient,
    profile: Profile,
    library_id: int,
    chat_id: uuid.UUID | None,
    question: str,
) -> tuple[uuid.UUID, TurnRecord]:
    results: list[Any] = []
    profile = capturing(profile, results)
    loans_before = await _loans_digest(session, library_id)
    prepared = await admin_chat.prepare_admin_turn(
        session, library_id, chat_id, question, profile_name=PROFILE_NAME
    )
    events = {
        e.name: e.data async for e in admin_chat.stream_admin_turn(session, llm, profile, prepared)
    }
    answer, done = events["answer"], events["done"]
    calls, input_tokens, output_tokens = await _calls(session, library_id, done["run_id"], results)
    intros = await _intros(session, library_id, calls)
    action_states = await _action_states(session, library_id, calls)
    batch_states = await _batch_states(session, library_id, calls)
    loans_changed = await _loans_digest(session, library_id) != loans_before
    turn = TurnRecord(
        question=question,
        message=answer["message"],
        unsupported=answer["unsupported"],
        status=done["status"],
        calls=calls,
        intros=intros,
        action_states=action_states,
        batch_states=batch_states,
        loans_changed=loans_changed,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )
    return prepared.session_id, turn


async def run_scenario(
    session: AsyncSession,
    llm: LlmClient,
    profile: Profile,
    libraries: EvalLibraries,
    scenario: Scenario,
) -> TurnRecord:
    library_id = library_of(libraries, scenario)
    chat_id: uuid.UUID | None = None
    turns: list[TurnRecord] = []
    for question in (*scenario.before, scenario.question):
        chat_id, turn = await _run_turn(session, llm, profile, library_id, chat_id, question)
        turns.append(turn)
    *earlier, last = turns
    return replace(
        last,
        earlier=earlier,
        input_tokens=sum(t.input_tokens for t in turns),
        output_tokens=sum(t.output_tokens for t in turns),
    )
