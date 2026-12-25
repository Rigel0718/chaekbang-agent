"""[features/children] 어린이 책 범위, 토글을 켜고 끄는 규칙, 어린이 책 안내.
[agent/librarian] 책 범위의 요청과 알림, 책 범위 안내 칸. [platform/package-layers] 책 범위 접점.
"""

import json

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.llm import Instruction, ToolResult, UserMessage
from app.agent.models import AgentRun, AgentStep
from app.features.children.scope import CHILDREN_SCOPE, HINT_NOTE, ON_NOTE
from app.features.children.tools import children_extension
from app.library import hooks
from app.library.book_scope import SCOPE_TURN, ScopeTurn
from app.library.models.catalog import Holding
from app.library.models.chat import ChatMessage
from app.library.services.related import SESSION_BOOKS
from app.library.services.topic import scope_hint
from tests.agent.fakes import FakeLlm, answers
from tests.conftest import Tenant
from tests.helpers import add_audience, add_loan, add_member
from tests.library.chat_helpers import LlmSlot, event, parse_sse, talk
from tests.library.librarian_helpers import (
    add_held_book,
    librarian,
    run_librarian,
    search,
    submit,
)
from tests.library.test_related_tool import related


async def _books(
    session: AsyncSession, library_id: int, word: str, *, kids: int, general: int
) -> tuple[list[int], list[int]]:
    inside, outside = [], []
    for n in range(kids):
        book = await add_held_book(session, library_id, title=f"{word} 그림책 {n}")
        await add_audience(session, library_id, book["id"], "children")
        inside.append(book["id"])
    for n in range(general):
        book = await add_held_book(session, library_id, title=f"{word} 개론 {n}")
        outside.append(book["id"])
    return inside, outside


def _tool_result(llm: FakeLlm) -> dict:
    [result] = [m for m in llm.requests[1]["messages"] if isinstance(m, ToolResult)]
    return json.loads(result.content)


async def _search(
    session: AsyncSession,
    library_id: int,
    turn: ScopeTurn | None,
    *keywords: str,
    name: str = "search_collection",
) -> dict:
    llm = FakeLlm([search(*keywords, name=name), submit("있어요.")])
    values = {} if turn is None else {SCOPE_TURN: turn}
    await run_librarian(
        session,
        llm,
        library_id,
        "책 있어요?",
        prof=librarian(children_extension()),
        tool_values=values,
    )
    return _tool_result(llm)


def _ids(result: dict) -> set[int]:
    return {b["library_book_id"] for b in result["books"]}


def _turn(on: bool = False, auto: bool = False) -> ScopeTurn:
    return ScopeTurn(CHILDREN_SCOPE, on=on, auto=auto)


# --- 어린이 책 범위 ---


async def test_off_search_has_no_children(session: AsyncSession, library_a: Tenant) -> None:
    """[features/children] 어린이 책 범위 / 꺼진 범위의 주제 검색"""
    inside, outside = await _books(session, library_a.id, "공룡", kids=12, general=11)
    found = _ids(await _search(session, library_a.id, _turn(), "공룡"))
    assert len(found) == 10 and found <= set(outside)


async def test_on_search_has_only_children(session: AsyncSession, library_a: Tenant) -> None:
    """[features/children] 어린이 책 범위 / 켜진 범위의 주제 검색"""
    inside, _ = await _books(session, library_a.id, "공룡", kids=3, general=3)
    assert _ids(await _search(session, library_a.id, _turn(on=True), "공룡")) == set(inside)


async def test_empty_keywords_follow_scope(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/librarian] 조회 tool / 낱말 없는 둘러보기도 범위를 따름"""
    inside, outside = await _books(session, library_a.id, "공룡", kids=2, general=2)
    assert _ids(await _search(session, library_a.id, _turn())) == set(outside)


async def test_find_book_not_narrowed(session: AsyncSession, library_a: Tenant) -> None:
    """[features/children] 어린이 책 범위 / 도서명으로 찾기"""
    inside, _ = await _books(session, library_a.id, "공룡", kids=1, general=0)
    llm = FakeLlm([_find("공룡 그림책 0"), submit("있어요.", inside[0])])
    events = await run_librarian(
        session,
        llm,
        library_a.id,
        "공룡 그림책 0 있어요?",
        prof=librarian(children_extension()),
        tool_values={SCOPE_TURN: _turn()},
    )
    assert _ids({"books": _tool_result(llm)}) == set(inside)
    assert len(llm.requests) == 2 and events[-1].status.value == "completed"


def _find(query: str):
    from tests.library.librarian_helpers import call, turn

    return turn(call("find_book", {"query": query}))


async def test_without_turn_not_narrowed(session: AsyncSession, library_a: Tenant) -> None:
    """[features/children] 어린이 책 범위 / 운영 에이전트의 검색(범위를 넘기지 않음)"""
    inside, outside = await _books(session, library_a.id, "공룡", kids=2, general=2)
    assert _ids(await _search(session, library_a.id, None, "공룡")) == set(inside + outside)


async def test_other_library_audience_ignored(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[features/children] 어린이 책 범위 / 다른 기관의 어린이 구분"""
    mine = await add_held_book(session, library_a.id, title="공룡 이야기")
    theirs = await add_held_book(session, library_b.id, title="공룡 이야기")
    await add_audience(session, library_b.id, theirs["id"], "children")
    assert _ids(await _search(session, library_a.id, _turn(), "공룡")) == {mine["id"]}


# --- 토글을 켜고 끄는 규칙 ---


@pytest.mark.parametrize(
    ("on", "auto", "text", "expected"),
    [
        (False, False, "7살 딸이 볼 공룡 책", (True, True)),
        (False, False, "공룡 책", (False, False)),
        (True, True, "이제 제가 읽을 소설요", (False, False)),
        (True, True, "다른 건요?", (True, True)),
        (True, False, "내가 읽을 공룡 책", (True, False)),
        (False, False, "조카 줄 책 추천해 주세요", (True, True)),
        (False, False, "중학생 조카가 읽을 책", (False, False)),
    ],
)
def test_toggle_rules(on: bool, auto: bool, text: str, expected: tuple[bool, bool]) -> None:
    """[features/children] 토글을 켜고 끄는 규칙 / 문장으로 켜짐,
    직접 켠 토글은 문장으로 꺼지지 않음, 어린이 요청 판단 / 조카,
    대화 안에서 유지 / 이어지는 질문"""
    turn = ScopeTurn.start(CHILDREN_SCOPE, on=on, auto=auto, text=text)
    assert (turn.on, turn.auto) == expected


# --- 어린이 책 안내 ---


@pytest.mark.parametrize(
    ("kids", "general", "hint"), [(8, 1, True), (15, 4, False), (2, 0, False), (3, 2, True)]
)
async def test_hint_counts(
    session: AsyncSession, library_a: Tenant, kids: int, general: int, hint: bool
) -> None:
    """[features/children] 어린이 책 안내 / 어린이 책만 많은 주제, 일반 책이 넉넉한 주제,
    어린이 책도 적음"""
    await _books(session, library_a.id, "공룡", kids=kids, general=general)
    turn = _turn()
    result = await _search(session, library_a.id, turn, "공룡", "책")
    assert turn.hint is hint
    assert (result["note"] == HINT_NOTE) is hint
    assert not any("그림책" in b["title"] for b in result["books"])


async def test_no_hint_when_on(session: AsyncSession, library_a: Tenant) -> None:
    """[features/children] 어린이 책 안내 / 켜진 범위"""
    await _books(session, library_a.id, "공룡", kids=5, general=0)
    turn = _turn(on=True)
    await _search(session, library_a.id, turn, "공룡")
    assert turn.hint is False


async def test_hint_ignores_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[features/children] 어린이 책 안내 / 다른 기관의 어린이 책"""
    await _books(session, library_b.id, "공룡", kids=8, general=0)
    assert not await scope_hint(
        session,
        library_a.id,
        ["공룡"],
        inside=CHILDREN_SCOPE.inside(library_a.id),
        outside=CHILDREN_SCOPE.outside(library_a.id),
    )


# --- 대화 API ---


async def _post(client: AsyncClient, message: str | None, **body):
    if message is not None:
        body["message"] = message
    res = await client.post("/librarian/messages", json=body)
    assert res.status_code == 200, res.text
    return parse_sse(res.text)


def _names(events) -> list[str]:
    return [e.name for e in events]


async def test_sentence_turns_on(kiosk_client: AsyncClient, fake_llm: LlmSlot) -> None:
    """[agent/librarian] 책 범위의 요청과 알림 / 문장으로 바뀐 사건의 순서, LLM이 받는 범위"""
    llm = fake_llm.script(submit("있어요."))
    events = await _post(kiosk_client, "7살 아이 책")
    assert _names(events) == ["session", "scope", "answer", "done"]
    assert event(events, "scope") == {"scope": "children"}
    messages = llm.requests[0]["messages"]
    assert Instruction(ON_NOTE) in messages
    assert messages[-1] == UserMessage("7살 아이 책")


async def test_manual_on_is_kept(kiosk_client: AsyncClient, fake_llm: LlmSlot) -> None:
    """[agent/librarian] 책 범위의 요청과 알림 / 바뀌지 않음, [features/children] 직접 켠 토글"""
    fake_llm.script(submit("있어요."))
    events = await _post(kiosk_client, "내가 읽을 공룡 책", scope="children")
    assert "scope" not in _names(events)


async def test_auto_on_turns_off(kiosk_client: AsyncClient, fake_llm: LlmSlot) -> None:
    """[features/children] 토글을 켜고 끄는 규칙 / 자동으로 켜진 토글은 어른 문장으로 꺼짐"""
    fake_llm.script(submit("있어요."))
    events = await _post(kiosk_client, "이제 제가 읽을 소설요", scope="children", scope_auto=True)
    assert event(events, "scope") == {"scope": None}


async def test_user_turned_off_stays_off(kiosk_client: AsyncClient, fake_llm: LlmSlot) -> None:
    """[features/children] 토글을 켜고 끄는 규칙 / 이용자가 끈 뒤(앞 문장은 다시 보지 않음)"""
    fake_llm.script(submit("있어요."), submit("있어요."))
    first = await _post(kiosk_client, "7살 책")
    llm = fake_llm.llm
    session_id = event(first, "session")["session_id"]
    events = await _post(kiosk_client, "다른 건요?", session_id=session_id)
    assert "scope" not in _names(events)
    assert Instruction(ON_NOTE) not in llm.requests[-1]["messages"]


async def test_llm_judgement_turns_on(
    kiosk_client: AsyncClient, fake_llm: LlmSlot, session: AsyncSession, library_a: Tenant
) -> None:
    """[features/children] 토글을 켜고 끄는 규칙 / LLM이 어린이 요청으로 판단"""
    inside, _ = await _books(session, library_a.id, "공룡", kids=1, general=0)
    fake_llm.script(search("공룡", name="search_children_books"), submit("있어요.", inside[0]))
    events = await _post(kiosk_client, "공룡 책")
    names = _names(events)
    assert names.index("scope") == names.index("answer") - 1
    assert event(events, "scope") == {"scope": "children"}


async def test_unknown_scope(
    kiosk_client: AsyncClient, fake_llm: LlmSlot, session: AsyncSession
) -> None:
    """[agent/librarian] 책 범위의 요청과 알림 / 모르는 이름"""
    before = len((await session.scalars(select(ChatMessage.id))).all())
    res = await kiosk_client.post("/librarian/messages", json={"message": "책", "scope": "x"})
    assert res.status_code == 422
    assert fake_llm.calls == 0
    assert len((await session.scalars(select(ChatMessage.id))).all()) == before


async def test_scope_not_stored(
    kiosk_client: AsyncClient, fake_llm: LlmSlot, session: AsyncSession, library_a: Tenant
) -> None:
    """[agent/librarian] 책 범위의 요청과 알림 / 저장하지 않음"""
    fake_llm.script(search("공룡"), submit("있어요."))
    await _post(kiosk_client, "공룡 책", scope="children")
    rows = await session.execute(
        select(ChatMessage.content, ChatMessage.note).where(ChatMessage.library_id == library_a.id)
    )
    steps = await session.execute(
        select(AgentStep.detail).where(AgentStep.library_id == library_a.id)
    )
    runs = await session.execute(
        select(AgentRun.profile).where(AgentRun.library_id == library_a.id)
    )
    stored = str([rows.all(), steps.all(), runs.all()])
    assert "children" not in stored and "어린이 책 보기" not in stored


async def test_selected_only_has_no_scope_event(
    kiosk_client: AsyncClient, fake_llm: LlmSlot, session: AsyncSession, library_a: Tenant
) -> None:
    """[agent/librarian] 책 범위의 요청과 알림 / 고른 책만 보낸 턴"""
    book = await add_held_book(session, library_a.id, title="데미안")
    events = await _post(kiosk_client, None, selected_library_book_id=book["id"], scope="children")
    assert _names(events) == ["session", "found", "done"]


async def test_hint_answer(
    kiosk_client: AsyncClient, fake_llm: LlmSlot, session: AsyncSession, library_a: Tenant
) -> None:
    """[agent/librarian] 책 범위 안내 칸 / 안내가 켜진 답, 소장 도서 검색 결과 / 범위 안내 표시"""
    await _books(session, library_a.id, "공룡", kids=3, general=0)
    llm = fake_llm.script(search("공룡"), submit("맞는 책이 없어요.", suggest=True))
    events = await _post(kiosk_client, "공룡 책")
    answer = event(events, "answer")
    assert (answer["suggest_scope"], answer["suggest_book_request"]) == ("children", False)
    [result] = [m for m in llm.requests[1]["messages"] if isinstance(m, ToolResult)]
    assert json.loads(result.content) == {"books": [], "note": HINT_NOTE}


async def test_normal_answer(kiosk_client: AsyncClient, fake_llm: LlmSlot) -> None:
    """[agent/librarian] 책 범위 안내 칸 / 보통 답"""
    fake_llm.script(search("우주"), submit("맞는 책이 없어요.", suggest=True))
    answer = event(await _post(kiosk_client, "우주 책"), "answer")
    assert (answer["suggest_scope"], answer["suggest_book_request"]) == (None, True)


# --- 책 범위 접점 ---


async def test_no_registered_scope(
    kiosk_client: AsyncClient,
    fake_llm: LlmSlot,
    session: AsyncSession,
    library_a: Tenant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """[platform/package-layers] 책 범위 접점 / 기능 없이 대화"""
    monkeypatch.setattr(hooks, "_book_scope", None)
    inside, outside = await _books(session, library_a.id, "공룡", kids=1, general=1)
    llm = fake_llm.script(search("공룡"), submit("있어요."))
    events = await talk(kiosk_client, "7살 공룡 책")
    assert "scope" not in _names(events)
    [result] = [m for m in llm.requests[1]["messages"] if isinstance(m, ToolResult)]
    assert _ids(json.loads(result.content)) == set(inside + outside)


def test_only_one_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    """[platform/package-layers] 책 범위 접점 / 두 번째 범위"""
    monkeypatch.setattr(hooks, "_book_scope", CHILDREN_SCOPE)
    hooks.register_book_scope(CHILDREN_SCOPE)
    other = hooks.BookScope("other", CHILDREN_SCOPE.inside, CHILDREN_SCOPE.judge, "a", "b", "c")
    with pytest.raises(ValueError):
        hooks.register_book_scope(other)


# --- 아무거나와 직접 켠 토글 ---


async def _popular(session: AsyncSession, library_id: int, book_id: int, member) -> None:
    holding = (
        (
            await session.execute(
                select(Holding.__table__).where(
                    Holding.library_id == library_id, Holding.library_book_id == book_id
                )
            )
        )
        .mappings()
        .one()
    )
    await add_loan(session, holding, member)


@pytest.mark.parametrize("history", [False, True])
async def test_off_anything_has_no_children(
    session: AsyncSession, library_a: Tenant, history: bool
) -> None:
    """[features/children] 어린이 책 범위 / 꺼진 범위의 아무거나, 어린이 책 기록과 꺼진 범위"""
    inside, outside = await _books(session, library_a.id, "공룡", kids=2, general=2)
    member = await add_member(session, library_a.id, "M0001")
    for book_id in inside + outside:
        await _popular(session, library_a.id, book_id, member)
    llm = FakeLlm([related(None), submit("있어요.")])
    await run_librarian(
        session,
        llm,
        library_a.id,
        "아무거나",
        prof=librarian(children_extension()),
        tool_values={SCOPE_TURN: _turn(), SESSION_BOOKS: tuple(inside) if history else ()},
    )
    found = _ids(_tool_result(llm))
    assert found and not found & set(inside)


async def test_manual_toggle_is_children_request(session: AsyncSession, library_a: Tenant) -> None:
    """[features/children] 어린이 요청 판단 / 토글만 켬: 일반 도서를 내면 최종 검사가 막는다"""
    inside, outside = await _books(session, library_a.id, "공룡", kids=1, general=1)
    llm = FakeLlm([submit("이 책요", outside[0]), submit("이 책요", inside[0])])
    events = await run_librarian(
        session,
        llm,
        library_a.id,
        "공룡 책 추천해 줘",
        prof=librarian(children_extension()),
        tool_values={SCOPE_TURN: _turn(on=True)},
    )
    assert answers(events)[0].recommendations[0].library_book_id == inside[0]
