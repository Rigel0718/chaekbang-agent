"""[agent/admin] 연체 목록 tool, 양식 tool 없음, 회원 값은 LLM에 가지 않음(카나리아)."""

import json
from datetime import date, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.llm import ToolResult
from app.agent.runner import run
from app.core import clock
from app.features.children.analytics import admin_extension
from app.library.admin_agent import build_admin_profiles
from app.library.models.library import LoanMode
from app.library.overdue_tools import LIST_OVERDUE_LOANS
from app.library.schemas.overdue_notice import OverdueLoanList, TemplateWrite
from app.library.services import overdue_notices as svc
from tests.agent.fakes import FakeLlm, call, tool_turn
from tests.conftest import Tenant
from tests.helpers import add_held_book, add_loan, insert
from tests.library.chat_helpers import LlmSlot, parse_sse
from tests.library.test_admin_agent import _paths

TODAY = date(2026, 11, 21)
BODY = "{이름}님, '{서명}'의 반납 예정일({반납예정일})이 {연체일수}일 지났어요. {도서관}"
CANARY = {"name": "카나리아회원", "member_number": "CANARY0001", "phone": "01099990000"}

# 연체 목록 tool 결과의 필드. 회원 값을 넣지 않는다. 필드를 더하면 개인정보가 아닌지 보고 고친다.
ALLOWED_LIST_FIELDS = {
    "total",
    "shown",
    "truncated",
    "items[].title",
    "items[].accession_number",
    "items[].due_on",
    "items[].overdue_days",
}


@pytest.fixture(autouse=True)
def _today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "today", lambda: TODAY)


async def _overdue(
    session: AsyncSession,
    library_id: int,
    member: Any,
    title: str,
    due_on: date = date(2026, 11, 10),
) -> Any:
    book = await add_held_book(session, library_id, title=title)
    holding = (
        (
            await session.execute(
                text("SELECT * FROM holdings WHERE library_book_id = :id"), {"id": book["id"]}
            )
        )
        .mappings()
        .one()
    )
    return await add_loan(
        session, holding, member, loaned_on=due_on - timedelta(days=14), due_on=due_on
    )


async def _member(session: AsyncSession, library_id: int, **values: Any) -> Any:
    defaults = {"member_number": "M0001", "name": "김이용", "phone": None}
    return await insert(session, "members", library_id=library_id, **{**defaults, **values})


def _results(llm: FakeLlm, request: int = 1) -> list[ToolResult]:
    return [m for m in llm.requests[request]["messages"] if isinstance(m, ToolResult)]


def answer(message: str = "승인 대기로 올렸어요.", unsupported: str | None = None) -> Any:
    return tool_turn(
        call("submit_answer", {"message": message, "unsupported": unsupported}, "answer")
    )


def listing() -> Any:
    return tool_turn(call("list_overdue_loans", {}))


async def _run_admin(session: AsyncSession, llm: FakeLlm, library_id: int) -> list[Any]:
    profile = build_admin_profiles([admin_extension()])[LoanMode.INTERNAL]
    return [
        e
        async for e in run(
            session=session,
            llm=llm,
            profile=profile,
            library_id=library_id,
            user_text="연체 안내문 만들어 줘",
        )
    ]


# --- 연체 목록 tool ---


def test_list_result_fields_allowlist() -> None:
    """[agent/admin] 연체 목록 tool / 결과 필드 (허용 목록)"""
    schema = OverdueLoanList.model_json_schema()
    assert _paths(schema, schema.get("$defs", {})) == ALLOWED_LIST_FIELDS
    assert LIST_OVERDUE_LOANS.record_fields == ()


async def test_list_returns_only_book_fields(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/admin] 연체 목록 tool / 결과 필드"""
    who = await _member(session, library_a.id, **CANARY)
    await _overdue(session, library_a.id, who, "공룡 대백과")
    llm = FakeLlm([listing(), answer("연체는 1건이에요.")])
    await _run_admin(session, llm, library_a.id)
    [result] = _results(llm)
    body = json.loads(result.content)
    assert not result.is_error
    assert (body["total"], body["shown"], body["truncated"]) == (1, 1, False)
    assert body["items"] == [
        {
            "title": "공룡 대백과",
            "accession_number": body["items"][0]["accession_number"],
            "due_on": "2026-11-10",
            "overdue_days": 11,
        }
    ]
    for value in CANARY.values():
        assert value not in result.content


async def test_list_is_truncated(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/admin] 연체 목록 tool / 잘린 목록"""
    for index in range(25):
        who = await _member(session, library_a.id, member_number=f"M{index:04d}")
        await _overdue(session, library_a.id, who, f"책 {index}")
    llm = FakeLlm([listing(), answer("25건이에요.")])
    await _run_admin(session, llm, library_a.id)
    body = json.loads(_results(llm)[0].content)
    assert (body["total"], body["shown"], body["truncated"], len(body["items"])) == (
        25,
        20,
        True,
        20,
    )


async def test_list_without_template(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/admin] 연체 목록 tool / 틀 없는 기관"""
    who = await _member(session, library_a.id)
    await _overdue(session, library_a.id, who, "공룡")
    contents = []
    for _ in range(2):
        llm = FakeLlm([listing(), answer("1건이에요.")])
        await _run_admin(session, llm, library_a.id)
        contents.append(_results(llm)[0].content)
        await svc.save_template(session, library_a.id, TemplateWrite(body=BODY))
    for content in contents:
        body = json.loads(content)
        assert body["total"] == 1
        assert set(body) == {"total", "shown", "truncated", "items"}
        assert "{서명}" not in content and "반납해 주세요" not in content


def test_no_template_tool() -> None:
    """[agent/admin] 운영 방식별 tool / 양식 tool 없음"""
    for profile in build_admin_profiles([admin_extension()]).values():
        names = {tool.name for tool in profile.tools}
        assert "draft_overdue_notice" not in names
        assert not any("template" in name or "notice" in name for name in names)


# --- 카나리아 ---


async def test_canary_member_values_never_reach_llm_or_records(
    admin_client: AsyncClient, fake_llm: LlmSlot, session: AsyncSession, library_a: Tenant
) -> None:
    """[agent/admin] 회원 값은 LLM에 가지 않음 / 카나리아 회원"""
    who = await _member(session, library_a.id, **CANARY)
    await _overdue(session, library_a.id, who, "공룡 대백과")
    fake_llm.script(listing(), answer("연체는 1건이에요. [도서관 안내]에서 양식을 고칠 수 있어요."))
    res = await admin_client.post(
        "/admin-agent/messages", json={"message": "연체된 책 보고 안내문 만들어 줘"}
    )
    assert res.status_code == 200
    assert [e.name for e in parse_sse(res.text)][-1] == "done"
    assert fake_llm.calls == 2

    sent = repr(fake_llm.llm.requests)
    tables = ("agent_runs", "agent_steps", "chat_messages", "chat_sessions")
    dumped = []
    for table in tables:
        rows = await session.execute(text(f"SELECT row_to_json(t)::text FROM {table} t"))
        dumped.extend(r[0] for r in rows)
    stored = " ".join(dumped)
    assert "공룡 대백과" in sent  # 연체 목록은 LLM에 갔다
    for value in CANARY.values():
        assert value not in sent, value
        assert value not in stored, value

    # 같은 값이 관리자 목록에는 나온다(검사가 헛돌지 않는지 확인).
    listed = await admin_client.get("/overdue-notices/today")
    for value in CANARY.values():
        assert value in listed.text
