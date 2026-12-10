"""[agent/admin] 연체 목록 tool, 양식 tool 없음, 회원 값은 LLM에 가지 않음(카나리아)."""

import json
from datetime import date, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.llm import ToolResult
from app.agent.runner import ResultEvent, run
from app.core import clock
from app.features.children.analytics import admin_extension
from app.library.admin_agent import build_admin_profile
from app.library.messaging import FakeSender
from app.library.overdue_tools import LIST_OVERDUE_LOANS, PREPARE_OVERDUE_MESSAGES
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
    profile = build_admin_profile([admin_extension()])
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
    """[agent/admin] 운영 에이전트 tool / 양식 tool 없음"""
    profile = build_admin_profile([admin_extension()])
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


# --- 연체 문자 묶음 tool(add-overdue-message-send) ---


def preparing(**arguments: Any) -> Any:
    return tool_turn(call("prepare_overdue_messages", arguments))


async def _batches(session: AsyncSession) -> list[Any]:
    rows = await session.execute(text("SELECT * FROM overdue_message_batches ORDER BY id"))
    return list(rows.mappings())


@pytest.fixture
def no_send(monkeypatch: pytest.MonkeyPatch) -> None:
    async def send(*args: Any) -> None:
        raise AssertionError("tool이 문자를 보냈다")

    monkeypatch.setattr(FakeSender, "send", send)


async def test_prepare(session: AsyncSession, library_a: Tenant, no_send: None) -> None:
    """[agent/admin] 연체 문자 묶음 tool / 묶음 만들기"""
    for n, phone in enumerate(("01012340001", "01012340002", None)):
        who = await _member(session, library_a.id, member_number=f"M{n}", phone=phone)
        await _overdue(session, library_a.id, who, f"책 {n}")
    llm = FakeLlm([preparing(), answer("2건을 준비했어요.")])
    await _run_admin(session, llm, library_a.id)
    [result] = _results(llm)
    assert not result.is_error, result.content
    body = json.loads(result.content)
    [batch] = await _batches(session)
    assert set(body) == {"batch_id", "recipient_count", "excluded", "is_practice", "note"}
    assert (body["batch_id"], body["recipient_count"]) == (batch["id"], 2)
    assert body["excluded"] == {
        "opted_out": 0,
        "no_phone": 1,
        "not_mobile": 0,
        "recently_sent": 0,
    }
    assert body["is_practice"] is True
    assert "[승인]" in body["note"]
    assert batch["status"] == "pending_approval"


async def test_prepare_without_overdue(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/admin] 연체 문자 묶음 tool / 보낼 대출 없음,
    연체 문자 결과 사건 / 오류면 결과 없음"""
    llm = FakeLlm([preparing(), answer("연체가 없어요.")])
    events = await _run_admin(session, llm, library_a.id)
    [result] = _results(llm)
    assert result.is_error and "연체 중인 책이 없어요" in result.content
    assert await _batches(session) == []
    assert not any(isinstance(e, ResultEvent) for e in events)


async def test_prepare_takes_no_member(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/admin] 연체 문자 묶음 tool / 회원을 고를 수 없음"""
    assert PREPARE_OVERDUE_MESSAGES.spec.parameters.get("properties", {}) == {}
    assert PREPARE_OVERDUE_MESSAGES.record_fields == ()
    who = await _member(session, library_a.id, phone="01012340001")
    await _overdue(session, library_a.id, who, "공룡")
    llm = FakeLlm([preparing(member="김이용"), answer("못 해요.")])
    await _run_admin(session, llm, library_a.id)
    assert _results(llm)[0].is_error
    assert await _batches(session) == []


async def test_prepare_result_event(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/admin] 연체 문자 결과 사건 / 묶음 결과"""
    who = await _member(session, library_a.id, phone="01012340001")
    await _overdue(session, library_a.id, who, "공룡")
    llm = FakeLlm([preparing(), answer("1건을 준비했어요.")])
    events = await _run_admin(session, llm, library_a.id)
    [value] = [e.value for e in events if isinstance(e, ResultEvent)]
    [batch] = await _batches(session)
    assert value.model_dump(mode="json") == {
        "kind": "action",
        "action": "overdue_messages",
        "id": batch["id"],
    }


async def test_canary_overdue_messages(
    admin_client: AsyncClient, fake_llm: LlmSlot, session: AsyncSession, library_a: Tenant
) -> None:
    """[agent/admin] 연체 문자 tool의 회원 값 / 카나리아 회원의 연체 문자"""
    who = await _member(session, library_a.id, **CANARY)
    await _overdue(session, library_a.id, who, "공룡 대백과")
    fake_llm.script(preparing(), answer("1건을 준비했어요. 답 아래 [승인]을 눌러 주세요."))
    res = await admin_client.post("/admin-agent/messages", json={"message": "연체 문자 보내 줘"})
    assert res.status_code == 200
    events = parse_sse(res.text)
    assert [e.name for e in events][-1] == "done"
    assert [e.data["action"] for e in events if e.name == "result"] == ["overdue_messages"]

    sent = repr(fake_llm.llm.requests)
    assert "recipient_count" in sent  # 묶음 결과는 LLM에 갔다
    dumped = [res.text]
    for table in (
        "agent_runs",
        "agent_steps",
        "chat_messages",
        "chat_sessions",
        "overdue_message_batches",
        "overdue_messages",
    ):
        rows = await session.execute(text(f"SELECT row_to_json(t)::text FROM {table} t"))
        dumped.extend(r[0] for r in rows)
    stored = " ".join(dumped)
    for value in CANARY.values():
        assert value not in sent, value
        assert value not in stored, value
