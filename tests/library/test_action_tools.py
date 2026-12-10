"""[agent/admin] 사본 상태 제안 tool, 작업 결과 사건, 작업 tool의 회원 값."""

import json
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.llm import ToolResult
from app.agent.models import AgentStep
from app.agent.runner import ResultEvent, run
from app.features.children.analytics import admin_extension
from app.library.action_tools import PROPOSE_HOLDING_STATUS
from app.library.admin_agent import build_admin_profile
from tests.agent.fakes import FakeLlm, call, tool_turn
from tests.conftest import Tenant
from tests.helpers import add_holding, add_library_book, add_loan, add_member, fetch
from tests.library.chat_helpers import LlmSlot, parse_sse

CANARY = {"name": "카나리아회원", "member_number": "CANARY0001", "phone": "01099990000"}


async def _copy(session: AsyncSession, library_id: int, accession: str = "A0001"):
    book = await add_library_book(session, library_id, None, title="젖은 책")
    return await add_holding(session, library_id, book["id"], accession)


def propose(accession: str = "A0001", status: str = "damaged") -> Any:
    return tool_turn(
        call("propose_holding_status", {"accession_number": accession, "status": status})
    )


def answer(message: str = "답 아래 [확인]을 누르면 바뀌어요.") -> Any:
    return tool_turn(call("submit_answer", {"message": message, "unsupported": None}, "answer"))


def _results(llm: FakeLlm, request: int = 1) -> list[ToolResult]:
    return [m for m in llm.requests[request]["messages"] if isinstance(m, ToolResult)]


async def _run_admin(session: AsyncSession, llm: FakeLlm, library_id: int) -> list[Any]:
    profile = build_admin_profile([admin_extension()])
    return [
        e
        async for e in run(
            session=session,
            llm=llm,
            profile=profile,
            library_id=library_id,
            user_text="훼손 처리해 줘",
        )
    ]


async def _actions(session: AsyncSession) -> list[Any]:
    rows = await session.execute(text("SELECT * FROM admin_actions ORDER BY id"))
    return list(rows.mappings())


async def test_propose(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/admin] 사본 상태 제안 tool / 제안"""
    holding = await _copy(session, library_a.id)
    llm = FakeLlm([propose(), answer()])
    await _run_admin(session, llm, library_a.id)
    [result] = _results(llm)
    assert not result.is_error
    body = json.loads(result.content)
    assert body["target_status"] == "damaged"
    assert body["current_status"] == "available"
    assert body["title"] == "젖은 책"
    [action] = await _actions(session)
    assert body["action_id"] == action["id"]
    assert action["status"] == "proposed"
    assert (await fetch(session, "holdings", holding["id"]))["status"] == "available"


async def test_rule_error(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/admin] 사본 상태 제안 tool / 규칙 오류"""
    holding = await _copy(session, library_a.id)
    member = await add_member(session, library_a.id, "M0001")
    await add_loan(session, holding, member)
    llm = FakeLlm([propose(status="withdrawn"), answer("먼저 반납해 주세요.")])
    await _run_admin(session, llm, library_a.id)
    [result] = _results(llm)
    assert result.is_error
    assert "먼저 반납" in result.content
    assert await _actions(session) == []


async def test_other_library_accession(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[agent/admin] 사본 상태 제안 tool / 다른 기관 등록번호"""
    await _copy(session, library_b.id, "B0001")
    llm = FakeLlm([propose("B0001"), answer("찾을 수 없어요.")])
    await _run_admin(session, llm, library_a.id)
    [result] = _results(llm)
    assert result.is_error
    assert "찾을 수 없어요" in result.content
    assert await _actions(session) == []


async def test_records_only_accession_and_status(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/admin] 사본 상태 제안 tool / 실행 기록"""
    await _copy(session, library_a.id)
    llm = FakeLlm([propose(), answer()])
    await _run_admin(session, llm, library_a.id)
    [step] = await session.scalars(
        select(AgentStep).where(AgentStep.name == "propose_holding_status")
    )
    assert step.detail == {"accession_number": "A0001", "status": "damaged"}
    assert PROPOSE_HOLDING_STATUS.record_fields == ("accession_number", "status")


async def test_action_result_event(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/admin] 작업 결과 사건 / 작업 결과"""
    await _copy(session, library_a.id)
    llm = FakeLlm([propose(), answer()])
    events = await _run_admin(session, llm, library_a.id)
    [value] = [e.value for e in events if isinstance(e, ResultEvent)]
    [action] = await _actions(session)
    assert value.model_dump(mode="json") == {
        "kind": "action",
        "action": "holding_status",
        "id": action["id"],
    }


async def test_failed_proposal_has_no_result_event(
    session: AsyncSession, library_a: Tenant
) -> None:
    """[agent/admin] 작업 결과 사건 / 오류면 결과 없음"""
    llm = FakeLlm([propose("NOPE1"), answer("찾을 수 없어요.")])
    events = await _run_admin(session, llm, library_a.id)
    assert _results(llm)[0].is_error
    assert not any(isinstance(e, ResultEvent) for e in events)


async def test_canary_lost_on_loan(
    admin_client: AsyncClient, fake_llm: LlmSlot, session: AsyncSession, library_a: Tenant
) -> None:
    """[agent/admin] 작업 tool의 회원 값 / 카나리아 회원의 분실"""
    holding = await _copy(session, library_a.id, "L0001")
    who = await add_member(
        session,
        library_a.id,
        CANARY["member_number"],
        name=CANARY["name"],
        phone=CANARY["phone"],
    )
    await add_loan(session, holding, who)
    fake_llm.script(propose("L0001", "lost"), answer("확인하면 반납 처리도 함께 돼요."))
    res = await admin_client.post(
        "/admin-agent/messages", json={"message": "L0001 빌려 간 분이 잃어버렸대"}
    )
    assert res.status_code == 200
    events = parse_sse(res.text)
    assert [e.name for e in events][-1] == "done"
    [result] = [e for e in events if e.name == "result"]
    assert result.data["kind"] == "action"

    sent = repr(fake_llm.llm.requests)
    assert "closes_loan" in sent  # 제안 결과는 LLM에 갔다
    dumped = [res.text]
    for table in ("agent_runs", "agent_steps", "chat_messages", "chat_sessions", "admin_actions"):
        rows = await session.execute(text(f"SELECT row_to_json(t)::text FROM {table} t"))
        dumped.extend(r[0] for r in rows)
    stored = " ".join(dumped)
    for value in CANARY.values():
        assert value not in sent, value
        assert value not in stored, value
