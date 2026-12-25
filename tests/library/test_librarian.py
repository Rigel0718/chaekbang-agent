"""[agent/librarian] AI 사서 프로필, 조회 tool, 최종 답, 소장 검사, 카드. 가짜 LLM만 쓴다."""

import re

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.llm import ToolResult
from app.agent.models import RunStatus
from app.core.kdc import kdc_class_name
from app.library.librarian import (
    FALLBACK_ANSWER,
    REPAIRED_MESSAGE,
    LibrarianAnswer,
    Recommendation,
    build_librarian_profile,
)
from app.library.recommendation.cards import build_cards
from app.library.schemas.guide import ClosureCreate, GuideUpdate
from app.library.services import guide as guide_service
from app.library.tools import GUIDE_NOTE_EMPTY, NO_DESCRIPTION
from tests.agent.fakes import FakeLlm, answers, done
from tests.conftest import Tenant
from tests.helpers import add_member
from tests.library.librarian_helpers import (
    add_held_book,
    call,
    detail,
    run_librarian,
    search,
    submit,
    turn,
)


def _tool_results(llm: FakeLlm, request: int) -> list[ToolResult]:
    return [m for m in llm.requests[request]["messages"] if isinstance(m, ToolResult)]


def _answer(*book_ids: int, reason: str = "좋아요") -> LibrarianAnswer:
    return LibrarianAnswer(
        message="추천해요",
        recommendations=[Recommendation(library_book_id=i, reason=reason) for i in book_ids],
        suggest_book_request=False,
    )


# --- 조회 tool ---


async def test_profile_tools(session: AsyncSession) -> None:
    """[agent/librarian] 조회 tool / 프로필의 tool, 프로필의 관련 책 tool"""
    prof = build_librarian_profile()
    assert [t.name for t in prof.tools] == [
        "search_collection",
        "find_book",
        "find_related_books",
        "get_book_detail",
        "get_library_guide",
        "get_curations",
    ]
    assert prof.answer_tool.name == "submit_answer"


async def test_search_tool_result(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/librarian] 조회 tool / 검색 결과의 소개는 200자로 자른다"""
    book = await add_held_book(session, library_a.id, title="공룡 백과", description="가" * 500)
    llm = FakeLlm([search("공룡"), submit("추천해요", book["id"])])
    await run_librarian(session, llm, library_a.id)
    [result] = _tool_results(llm, 1)
    assert not result.is_error
    assert f'"library_book_id": {book["id"]}' in result.content
    assert "가" * 200 + "…" in result.content
    assert "가" * 201 not in result.content


async def test_detail_without_description(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/librarian] 조회 tool / 소개 없는 책"""
    book = await add_held_book(session, library_a.id, title="공룡 백과")
    llm = FakeLlm([detail(book["id"]), submit("소개 정보가 없어요.")])
    await run_librarian(session, llm, library_a.id, "공룡 백과는 무슨 내용이에요?")
    [result] = _tool_results(llm, 1)
    assert not result.is_error
    assert NO_DESCRIPTION in result.content


async def test_detail_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[agent/librarian] 조회 tool / 다른 기관 도서 상세"""
    theirs = await add_held_book(session, library_b.id, title="공룡 백과", description="비밀 소개")
    llm = FakeLlm([detail(theirs["id"]), submit("찾지 못했어요.")])
    await run_librarian(session, llm, library_a.id)
    [result] = _tool_results(llm, 1)
    assert result.is_error
    assert "찾을 수 없어요." in result.content
    assert "비밀 소개" not in result.content


async def test_find_book_tool_typo(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[agent/librarian] 조회 tool / 도서명·저자 찾기 tool의 오타"""
    book = await add_held_book(session, library_a.id, title="데미안", author="헤르만 헤세")
    await add_held_book(session, library_b.id, title="데미안 B")
    llm = FakeLlm([turn(call("find_book", {"query": "데미얀"})), submit("있어요", book["id"])])
    await run_librarian(session, llm, library_a.id, "데미얀 있어요?")
    [result] = _tool_results(llm, 1)
    assert not result.is_error
    assert f'"library_book_id": {book["id"]}' in result.content
    assert "데미안 B" not in result.content


async def test_search_result_shelf(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/librarian] 조회 tool / 결과의 서가 위치"""
    book = await add_held_book(
        session,
        library_a.id,
        title="공룡 백과",
        holding={"shelf_location": "2층 문학", "call_number": "813.7-한232ㅊ"},
    )
    llm = FakeLlm(
        [
            search("공룡"),
            turn(call("find_book", {"query": "공룡 백과"})),
            detail(book["id"]),
            submit("2층 문학 서가에 있어요."),
        ]
    )
    await run_librarian(session, llm, library_a.id, "공룡 백과 어디 있어요?")
    for request in (1, 2, 3):  # 검색, 찾기, 상세. 요청마다 앞선 결과가 쌓이므로 마지막 것을 본다
        result = _tool_results(llm, request)[-1]
        assert '"shelf_location": "2층 문학"' in result.content
        assert '"call_number": "813.7-한232ㅊ"' in result.content
        assert '"call_number_class": "문학"' in result.content


async def test_search_result_non_kdc(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/librarian] 조회 tool / KDC가 아닌 청구기호"""
    await add_held_book(
        session, library_a.id, title="공룡 그림책", holding={"call_number": "아 813"}
    )
    await add_held_book(session, library_a.id, title="공룡 화석")
    llm = FakeLlm([search("공룡"), submit("있어요.")])
    await run_librarian(session, llm, library_a.id)
    [result] = _tool_results(llm, 1)
    assert result.content.count('"call_number_class": null') == 2
    assert kdc_class_name("911.05-ㄱ") == "역사"
    assert kdc_class_name("8137") is None


def _guide_turn() -> list:
    return [turn(call("get_library_guide", {})), submit("안내해요.")]


async def test_guide_tool_scope(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[agent/librarian] 도서관 안내 tool / 안내 tool의 기관 범위"""
    await guide_service.replace_guide(
        session, library_a.id, GuideUpdate(contact_phone="031-000-0000")
    )
    await guide_service.replace_guide(
        session, library_b.id, GuideUpdate(contact_phone="02-111-2222")
    )
    llm = FakeLlm(_guide_turn())
    await run_librarian(session, llm, library_a.id, "연락처 알려 주세요")
    [result] = _tool_results(llm, 1)
    assert not result.is_error
    assert "031-000-0000" in result.content
    assert "02-111-2222" not in result.content


async def test_guide_tool_due_date(session: AsyncSession, library_a: Tenant, monkeypatch) -> None:
    """[agent/librarian] 도서관 안내 tool / 안내 tool의 반납 예정일"""
    from datetime import date

    from app.core import clock

    monkeypatch.setattr(clock, "today", lambda: date(2026, 11, 11))
    await guide_service.replace_guide(
        session, library_a.id, GuideUpdate(contact_phone="031-000-0000")
    )
    await guide_service.add_closure(
        session, library_a.id, ClosureCreate(closed_on=date(2026, 11, 25))
    )
    llm = FakeLlm(_guide_turn())
    await run_librarian(session, llm, library_a.id, "오늘 빌리면 언제까지예요?")
    [result] = _tool_results(llm, 1)
    assert '"due_if_borrowed": "11월 26일 목요일"' in result.content
    assert '"due_moved_from": "11월 25일 수요일"' in result.content


async def test_guide_tool_empty(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/librarian] 도서관 안내 tool / 빈 안내의 표시"""
    llm = FakeLlm(_guide_turn())
    await run_librarian(session, llm, library_a.id, "몇 시까지 해요?")
    [result] = _tool_results(llm, 1)
    assert '"registered": false' in result.content
    assert GUIDE_NOTE_EMPTY in result.content


async def test_find_book_tool_without_children(session: AsyncSession) -> None:
    """어린이 기능 없이 만든 프로필에도 도서명·저자 찾기 tool이 있다."""
    prof = build_librarian_profile(())
    assert "find_book" in [t.name for t in prof.tools]


# --- 최종 답 ---


async def test_message_too_long(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/librarian] 최종 답 / 길이 초과"""
    book = await add_held_book(session, library_a.id, title="공룡 백과")
    llm = FakeLlm([submit("가" * 301, book["id"]), submit("짧게", book["id"])])
    events = await run_librarian(session, llm, library_a.id)
    [result] = _tool_results(llm, 1)
    assert result.is_error
    assert "message" in result.content
    [answer] = answers(events)
    assert answer.message == "짧게"


async def test_reason_and_count_limits(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/librarian] 최종 답 / 이유 120자, 추천 5권 상한"""
    book = await add_held_book(session, library_a.id, title="공룡 백과")
    llm = FakeLlm(
        [
            submit("추천", book["id"], reason="가" * 121),
            submit("추천", *([book["id"]] * 6)),
            submit("추천", book["id"]),
        ]
    )
    events = await run_librarian(session, llm, library_a.id)
    assert _tool_results(llm, 1)[-1].is_error
    assert _tool_results(llm, 2)[-1].is_error
    assert done(events).status == RunStatus.COMPLETED


async def test_duplicate_book_one_card(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/librarian] 최종 답 / 같은 책 중복"""
    book = await add_held_book(session, library_a.id, title="공룡 백과")
    other = await add_held_book(session, library_a.id, title="공룡 도감")
    cards = await build_cards(session, library_a.id, _answer(book["id"], other["id"], book["id"]))
    assert [c.library_book_id for c in cards] == [book["id"], other["id"]]


# --- 소장 검사 ---


async def test_other_library_book_rejected(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[agent/librarian] 소장 검사 / 다른 기관의 책"""
    ours = await add_held_book(session, library_a.id, title="공룡 백과")
    theirs = await add_held_book(session, library_b.id, title="공룡 도감")
    llm = FakeLlm([submit("둘 다요", ours["id"], theirs["id"]), submit("이 책요", ours["id"])])
    events = await run_librarian(session, llm, library_a.id)
    [result] = _tool_results(llm, 1)
    assert result.is_error
    assert str(theirs["id"]) in result.content
    [answer] = answers(events)
    assert [r.library_book_id for r in answer.recommendations] == [ours["id"]]


async def test_lost_only_rejected(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/librarian] 소장 검사 / 분실 사본만 있는 책"""
    lost = await add_held_book(session, library_a.id, "lost", "damaged", title="공룡 백과")
    llm = FakeLlm([submit("이 책요", lost["id"]), submit("없어요", suggest=True)])
    events = await run_librarian(session, llm, library_a.id)
    assert _tool_results(llm, 1)[-1].is_error
    [answer] = answers(events)
    assert answer.recommendations == []


async def test_repaired_answer_message(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/librarian] 소장 검사 / 정리한 답의 문장"""
    ours = await add_held_book(session, library_a.id, title="공룡 백과")
    lost = await add_held_book(session, library_a.id, "lost", title="공룡 도감")
    bad = submit("공룡 도감도 꼭 보세요", ours["id"], lost["id"])
    llm = FakeLlm([bad, bad, bad])
    events = await run_librarian(session, llm, library_a.id)
    [answer] = answers(events)
    assert done(events).status == RunStatus.REPAIRED
    assert answer.message == REPAIRED_MESSAGE
    assert [r.library_book_id for r in answer.recommendations] == [ours["id"]]
    cards = await build_cards(session, library_a.id, answer)
    assert [c.library_book_id for c in cards] == [ours["id"]]


async def test_nothing_left_fallback(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/librarian] 소장 검사 / 남는 책 없음"""
    lost = await add_held_book(session, library_a.id, "lost", title="공룡 도감")
    bad = submit("공룡 도감요", lost["id"])
    events = await run_librarian(session, FakeLlm([bad, bad, bad]), library_a.id)
    assert answers(events) == [FALLBACK_ANSWER]
    assert done(events).status == RunStatus.FALLBACK


# --- 추천 카드 ---


async def test_card_uses_db_values(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/librarian] 추천 카드 / 서지는 DB 값"""
    book = await add_held_book(
        session,
        library_a.id,
        title="기관 도서명",
        official={"title": "공식 도서명", "author": "공식 저자", "publisher": "공식 출판사"},
        holding={"shelf_location": "어린이 서가", "call_number": "457-ㄱ123"},
    )
    [card] = await build_cards(session, library_a.id, _answer(book["id"], reason="『지어낸 책』"))
    assert (card.title, card.author, card.publisher) == ("공식 도서명", "공식 저자", "공식 출판사")
    assert card.reason == "『지어낸 책』"
    assert (card.shelf_location, card.call_number) == ("어린이 서가", "457-ㄱ123")
    assert (card.available_count, card.on_loan_count) == (1, 0)


async def test_card_on_loan(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/librarian] 추천 카드 / 대출 중 표시"""
    book = await add_held_book(session, library_a.id, "on_loan", "on_loan", "lost", title="공룡")
    [card] = await build_cards(session, library_a.id, _answer(book["id"]))
    assert (card.available_count, card.on_loan_count) == (0, 2)


async def test_card_cover_source(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/librarian] 추천 카드 / 표지 출처"""
    book = await add_held_book(
        session,
        library_a.id,
        title="공룡",
        official={
            "cover_url": "https://image.yes24.com/goods/1/L",
            "external_source": "yes24",
            "external_url": "https://www.yes24.com/product/goods/1",
        },
    )
    [card] = await build_cards(session, library_a.id, _answer(book["id"]))
    assert card.cover_url == "https://image.yes24.com/goods/1/L"
    assert card.cover_source == "YES24"
    assert card.product_url == "https://www.yes24.com/product/goods/1"


async def test_card_cover_source_follows_field_sources(
    session: AsyncSession, library_a: Tenant
) -> None:
    """[agent/librarian] 추천 카드 / 표지 출처 (도서명은 정보나루, 표지는 카카오)"""
    book = await add_held_book(
        session,
        library_a.id,
        title="공룡",
        official={
            "cover_url": "https://search1.kakaocdn.net/thumb/cover",
            "external_source": "data4library",
            "external_url": "https://search.daum.net/search?w=bookpage&bookId=1",
        },
    )
    await session.execute(
        text("UPDATE books SET field_sources = CAST(:v AS jsonb)"),
        {"v": '{"cover_url": "kakao", "external_url": "kakao"}'},
    )
    [card] = await build_cards(session, library_a.id, _answer(book["id"]))
    assert card.cover_source == "카카오"

    await session.execute(
        text("UPDATE books SET cover_url = NULL, field_sources = CAST(:v AS jsonb)"),
        {"v": '{"kdc": "data4library"}'},
    )
    session.expire_all()
    [card] = await build_cards(session, library_a.id, _answer(book["id"]))
    assert card.cover_source is None  # 표지가 없으면 표지 출처도 없다


async def test_card_other_library_dropped(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[agent/librarian] 추천 카드 / 다른 기관의 책은 카드가 되지 않음"""
    theirs = await add_held_book(session, library_b.id, title="공룡")
    assert await build_cards(session, library_a.id, _answer(theirs["id"])) == []


# --- AI 사서 프로필 하나 ---


def test_one_profile() -> None:
    """[agent/librarian] AI 사서 프로필 하나 / 프로필 하나"""
    from app.features.children.tools import children_extension

    profile = build_librarian_profile((children_extension(),))
    assert profile.version == "v13"
    for gone in ("대출과 반납은 도서관의 대출 데스크", "due_is_estimate", "갱신 시각"):
        assert gone not in profile.system_prompt


async def test_card_has_no_synced_at(session: AsyncSession, library_b: Tenant) -> None:
    """[agent/librarian] AI 사서 프로필 하나 / 카드와 답 사건 (카드)"""
    book = await add_held_book(session, library_b.id, title="공룡")
    [card] = await build_cards(session, library_b.id, _answer(book["id"]))
    assert "status_synced_at" not in card.model_dump()


# --- 대화로는 쓰지 않음 ---


async def _snapshot(session: AsyncSession) -> list:
    rows = []
    for table in ("holdings", "loans", "members", "book_requests"):
        result = await session.execute(text(f"SELECT * FROM {table} ORDER BY id"))
        rows.append([tuple(r) for r in result])
    return rows


async def test_no_writes(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/librarian] 대화로는 쓰지 않음 / 대화 후 데이터 변화 없음"""
    book = await add_held_book(session, library_a.id, title="공룡 백과")
    await add_member(session, library_a.id, "M0001")
    before = await _snapshot(session)
    llm = FakeLlm([search("공룡"), detail(book["id"]), submit("이 책 빌려 갈게요", book["id"])])
    await run_librarian(session, llm, library_a.id, "공룡 백과 대출해 줘. 회원번호 M0001")
    assert await _snapshot(session) == before
    names = {t.name for p in [build_librarian_profile()] for t in p.tools}
    assert names == {
        "search_collection",
        "find_book",
        "find_related_books",
        "get_book_detail",
        "get_library_guide",
        "get_curations",
    }  # 모두 조회
    count = await session.scalar(select(func.count()).select_from(text("loans")))
    assert count == 0
    requests = await session.scalar(select(func.count()).select_from(text("book_requests")))
    assert requests == 0


def test_no_write_tools() -> None:
    """[agent/librarian] 대화로는 쓰지 않음 / 프로필의 tool 목록"""
    for name in [t.name for t in build_librarian_profile().tools]:
        assert not re.search(r"loan|return|request|borrow|대출|반납|신청", name), name


# --- 화면 기능 안내 ---


def test_prompt_points_to_screen() -> None:
    """[agent/librarian] 화면 기능 안내 / 안내 문구"""
    profile = build_librarian_profile()
    assert "[대출·반납]" in profile.system_prompt
    assert "[희망도서 신청]" in profile.system_prompt
    assert "대출과 반납은 도서관의 대출 데스크" not in profile.system_prompt


def test_profile_version() -> None:
    """[agent/librarian] AI 사서 프로필 하나 / 프로필 하나 (버전)"""
    assert build_librarian_profile().version == "v13"


# --- 답 말투와 권수, 희망도서 안내 (polish-agent-prompts) ---


def test_prompt_tone_rule() -> None:
    """[agent/librarian] AI 사서 답 말투와 화면 말 / 프롬프트의 말투 규칙"""
    profile = build_librarian_profile()
    prompt = profile.system_prompt
    assert "답(message)은 해요체로 쓴다" in prompt
    assert '"~입니다", "~습니다"로 끝나는 문장을 쓰지' in prompt
    assert '답에는 "소장 도서", "장서", "사본"을 쓰지 않는다' in prompt


def test_prompt_several_books_rule() -> None:
    """[agent/librarian] 맞는 책이 여럿이면 여러 권 / 프롬프트의 권수 규칙"""
    profile = build_librarian_profile()
    prompt = profile.system_prompt
    assert "요청의 주제와 대상에 모두 맞는지 먼저 본다. 모두 맞는 책만 추천하고" in prompt
    assert "그런 책이 4권 이상이면 4~5권을 낸다. 3권 이하면 그 수만큼만 낸다" in prompt
    assert "일부만 맞는 책은 넣지 않는다" in prompt
    assert "기준 책과 주제나 분위기가 정말 가까운 책만 낸다" in prompt
    assert "도서명이나 저자로 책 한 권을 찾은 답은 예외다" in prompt
    assert "2권 이상 추천한다" not in prompt  # 2권만 내도 되던 옛 규칙


def test_answer_field_several_books() -> None:
    """[agent/librarian] 맞는 책이 여럿이면 여러 권 / 추천 목록 칸의 설명"""
    schema = build_librarian_profile().answer_tool.spec.parameters
    description = schema["properties"]["recommendations"]["description"]
    assert "요청의 주제와 대상에 모두 맞는 책만 5권까지, 없으면 빈 목록" in description


def test_prompt_open_request_does_not_ask_back() -> None:
    """[agent/librarian] 관련 책 요청에 답함 / 아무거나 (프롬프트의 문구)"""
    prompt = build_librarian_profile().system_prompt
    assert '"요즘 읽을 만한 책"처럼 조건이 없으면 되묻지 말고 find_related_books를' in prompt


def test_prompt_no_match_message_stops_at_none() -> None:
    """[agent/librarian] 희망도서 안내의 프롬프트 규칙 / 안내 표시를 켠 답의 문장"""
    profile = build_librarian_profile()
    prompt = profile.system_prompt
    assert "suggest_book_request를 true로 한다. 이때" in prompt
    assert "희망도서 신청 방법이나 [희망도서 신청]은 말하지 않는다" in prompt


def test_prompt_request_how_turns_off_flag() -> None:
    """[agent/librarian] 희망도서 안내의 프롬프트 규칙 / 방법 답의 안내 표시"""
    profile = build_librarian_profile()
    assert "방법을 안내하는 답은 suggest_book_request를 false로 한다" in profile.system_prompt


async def test_search_tool_official_without_subtitle(
    session: AsyncSession, library_a: Tenant
) -> None:
    """[agent/librarian] 조회 tool / 부제·시리즈 없는 공식 서지 (표본 테스트에서 찾은 오류)"""
    book = await add_held_book(session, library_a.id, title="공룡 백과", official={})
    llm = FakeLlm([search("공룡"), detail(book["id"]), submit("추천해요", book["id"])])
    await run_librarian(session, llm, library_a.id)
    results = _tool_results(llm, 2)
    assert [r.is_error for r in results] == [False, False]
    assert '"subtitle": null' in results[0].content
