"""저장된 전국 인기를 "아무거나"에 잇기: 여러 권 묶기, 제품 경로, 관련 책 tool, 답의 출처.

순위는 테이블에 넣고 LLM은 가짜다.
"""

import json
from collections.abc import Sequence
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.llm import ToolResult
from app.central.external.data4library.parsing import PopularLoans
from app.central.models import LoanAgeGroup
from app.central.popular_loans import replace_rankings
from app.library import hooks
from app.library.book_scope import SCOPE_TURN, ScopeTurn
from app.library.models.catalog import LibraryBook
from app.library.recommendation.editions import first_volumes, strip_volume
from app.library.recommendation.related import NATIONAL_POPULAR, POPULAR
from app.library.services.related import RelatedItem, related_for_session, similar_for_book
from tests.agent.fakes import FakeLlm
from tests.conftest import Tenant
from tests.helpers import add_audience, add_held_book, make_isbn
from tests.library.chat_helpers import LlmSlot, event, fake_llm, talk  # noqa: F401
from tests.library.librarian_helpers import call, run_librarian, search, submit, turn
from tests.library.test_related_books import _product_books, no_scopes  # noqa: F401
from tests.library.test_related_recommendation import _loaned
from tests.library.test_related_tool import related

RECEIVED = date(2026, 12, 17)
SOURCE = "국립중앙도서관 도서관 정보나루 (2026년 12월 기준)"


async def rank(session: AsyncSession, all_: Sequence[str] = (), children: Sequence[str] = ()):
    """묶음마다 ISBN 순위를 저장한다."""
    rankings = {LoanAgeGroup.ALL: all_, LoanAgeGroup.CHILDREN: children}
    await replace_rankings(
        session,
        {g: PopularLoans(tuple(i), (None,) * len(i)) for g, i in rankings.items()},
        RECEIVED,
    )


async def held(
    session: AsyncSession, library_id: int, n: int, title: str | None = None, *statuses: str, **kw
) -> int:
    """make_isbn(n)을 가진 기관 도서."""
    title = title or f"인기 책 {chr(0xAC00 + n * 28)}"
    book = await add_held_book(session, library_id, *statuses, isbn=make_isbn(n), title=title, **kw)
    return book["id"]


def ids(items: Sequence[RelatedItem]) -> list[int]:
    return [item.candidate.library_book.id for item in items]


def tool_body(llm: FakeLlm) -> dict:
    [result] = [m for m in llm.requests[1]["messages"] if isinstance(m, ToolResult)]
    assert not result.is_error, result.content
    return json.loads(result.content)


# --- 같은 책의 여러 권 ---


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("흔한남매 16", "흔한남매"),
        ("흔한남매. 16", "흔한남매"),
        ("삼국지 2권", "삼국지"),
        ("삼국지 제3권", "삼국지"),
        ("태백산맥 1 (개정판)", "태백산맥"),
        ("1984", "1984"),
        ("2030 축의 전환", "2030 축의 전환"),
        ("시즌2", "시즌2"),
        ("긴긴밤", "긴긴밤"),
    ],
)
def test_strip_volume(title: str, expected: str) -> None:
    """[catalog/related-recommendation] 정보나루 인기로 채우기 / 숫자뿐인 도서명 (권 번호 지우기)"""
    assert strip_volume(title) == expected


async def test_one_volume_per_work(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/related-recommendation] 정보나루 인기로 채우기 / 같은 책의 여러 권"""
    titles = ["흔한남매 16", "흔한남매 15", "흔한남매 19", "고양이 해결사 깜냥 1", "긴긴밤"]
    authors = ["흔한남매 원작, 백난도 글"] * 3 + ["홍민정 글", "루리 지음"]
    books = [
        await held(session, library_a.id, n, title, author=author)
        for n, (title, author) in enumerate(zip(titles, authors, strict=True), start=1)
    ]
    await rank(session, [make_isbn(n) for n in range(1, 6)])
    found = await related_for_session(session, library_a.id, [])
    assert ids(found) == [books[0], books[3], books[4]]


async def test_same_title_other_writer(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/related-recommendation] 정보나루 인기로 채우기

    번호만 다른 다른 지은이의 책, 숫자뿐인 도서명
    """
    books = [
        await held(session, library_a.id, 1, "수학 1", author="김하나 지음"),
        await held(session, library_a.id, 2, "수학 2", author="이둘 지음"),
        await held(session, library_a.id, 3, "1984", author="조지 오웰 지음"),
        await held(session, library_a.id, 4, "2666", author="조지 오웰 지음"),
    ]
    await rank(session, [make_isbn(n) for n in range(1, 5)])
    assert ids(await related_for_session(session, library_a.id, [])) == books


async def test_first_volumes_stops_at_limit(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/related-recommendation] 정보나루 인기로 채우기 (뺀 권의 자리는 다음 순위로)"""
    books = [
        await held(session, library_a.id, n, title, author="한 사람 지음")
        for n, title in enumerate(["가 1", "가 2", "나 1", "다 1"], start=1)
    ]
    assert await first_volumes(session, library_a.id, books, 2) == [books[0], books[2]]


async def test_own_popular_keeps_volumes(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/related-recommendation] 정보나루 인기로 채우기 (우리 도서관 인기에는 걸지 않음)"""
    first = await _loaned(session, library_a.id, "만화 1", [1, 2], author="한 사람 지음")
    second = await _loaned(session, library_a.id, "만화 2", [1], author="한 사람 지음")
    assert ids(await related_for_session(session, library_a.id, [])) == [first, second]


# --- 제품 경로 ---


async def test_filled_from_stored_ranking(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/related-recommendation] 제품 경로의 설정 / 저장된 전국 인기로 채움"""
    books = {n: await held(session, library_a.id, n) for n in range(1, 8)}
    order = [7, 3, 5, 1, 2, 6, 4]
    await rank(session, [make_isbn(90), *(make_isbn(n) for n in order)])
    found = await related_for_session(session, library_a.id, [])
    assert ids(found) == [books[n] for n in order[:5]]
    assert {item.basis for item in found} == {(NATIONAL_POPULAR,)}
    assert {item.basis_text for item in found} == {("전국 도서관에서 많이 빌린 책",)}


async def test_own_popular_first(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/related-recommendation] 제품 경로의 설정 / 우리 도서관 인기가 먼저"""
    ours = [
        await _loaned(session, library_a.id, "우리 가", [1, 2], isbn=make_isbn(21)),
        await _loaned(session, library_a.id, "우리 나", [1], isbn=make_isbn(22)),
    ]
    nation = [await held(session, library_a.id, n) for n in range(1, 5)]
    await rank(session, [make_isbn(n) for n in (22, 1, 21, 2, 3, 4)])
    found = await related_for_session(session, library_a.id, [])
    assert ids(found) == [*ours, *nation[:3]]
    assert [item.basis for item in found] == [(POPULAR,)] * 2 + [(NATIONAL_POPULAR,)] * 3


async def test_only_this_library_and_recommendable(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[catalog/related-recommendation] 제품 경로의 설정

    다른 기관만 가진 인기 책, 추천할 수 없는 인기 책(제적·분실)
    """
    theirs = [await held(session, library_b.id, n) for n in (1, 2)]
    shared = await held(session, library_a.id, 2)
    gone = [
        await held(session, library_a.id, 3, None, "withdrawn"),
        await held(session, library_a.id, 4, None, "lost", "withdrawn"),
    ]
    last = await held(session, library_a.id, 5)
    await rank(session, [make_isbn(n) for n in range(1, 6)])
    found = ids(await related_for_session(session, library_a.id, []))
    assert found == [shared, last]
    assert not set(found) & {*theirs, *gone}
    assert ids(await related_for_session(session, library_b.id, [])) == theirs


async def test_similar_books_unchanged(
    session: AsyncSession,
    library_a: Tenant,
    no_scopes: list,  # noqa: F811
) -> None:
    """[catalog/related-recommendation] 제품 경로의 설정 / 비슷한 책에는 쓰지 않음"""
    books = await _product_books(session, library_a.id)
    before = await similar_for_book(session, library_a.id, books["base"])
    await held(session, library_a.id, 1)
    await rank(session, [make_isbn(1)])
    after = await similar_for_book(session, library_a.id, books["base"])
    assert ids(after) == ids(before)
    assert not [item for item in after if item.nationally_popular]


# --- 관련 책 tool ---


async def test_tool_without_loans(session: AsyncSession, library_a: Tenant) -> None:
    """[agent/librarian] 관련 책 tool / 대출 기록이 없는 도서관"""
    books = [await held(session, library_a.id, n) for n in (1, 2)]
    await rank(session, [make_isbn(2), make_isbn(1)])
    llm = FakeLlm([related(None), submit("있어요.")])
    await run_librarian(session, llm, library_a.id, "아무거나 추천해 줘")
    body = tool_body(llm)
    assert [b["library_book_id"] for b in body["books"]] == books[::-1]
    assert body["books"][0]["basis_text"] == ["전국 도서관에서 많이 빌린 책"]
    assert body["note"] is None


async def test_scope_without_group_uses_all(session: AsyncSession, library_a: Tenant) -> None:
    """[platform/package-layers] 책 범위 접점 / 묶음 이름이 없는 범위"""
    inside, outside, other = [await held(session, library_a.id, n) for n in (1, 2, 3)]
    await rank(session, [make_isbn(2), make_isbn(1)], [make_isbn(3)])
    scope = hooks.BookScope(
        "plain",
        lambda library_id: select(LibraryBook.id).where(LibraryBook.id.in_([inside, other])),
        lambda text: None,
        "켜짐",
        "꺼짐",
        "안내",
    )
    llm = FakeLlm([related(None), submit("있어요.")])
    scope_turn = ScopeTurn(scope, on=True, auto=False)
    await run_librarian(
        session, llm, library_a.id, "아무거나", tool_values={SCOPE_TURN: scope_turn}
    )
    assert [b["library_book_id"] for b in tool_body(llm)["books"]] == [inside]


# --- 답의 출처 ---


async def test_answer_source(
    kiosk_client: AsyncClient,
    fake_llm: LlmSlot,  # noqa: F811
    session: AsyncSession,
    library_a: Tenant,
) -> None:
    """[agent/librarian] 답의 전국 인기 출처 / 전국 인기로 고른 답"""
    book = await held(session, library_a.id, 1)
    await rank(session, [make_isbn(1)])
    fake_llm.script(related(None), submit("이 책 어때요?", book))
    answer = event(await talk(kiosk_client, "아무거나 추천해 줘"), "answer")
    assert [c["library_book_id"] for c in answer["recommendations"]] == [book]
    assert answer["popular_source"] == SOURCE


async def test_answer_without_popular_card(
    kiosk_client: AsyncClient,
    fake_llm: LlmSlot,  # noqa: F811
    session: AsyncSession,
    library_a: Tenant,
) -> None:
    """[agent/librarian] 답의 전국 인기 출처 / 전국 인기 책을 추천하지 않은 답"""
    await held(session, library_a.id, 1)
    other = await held(session, library_a.id, 2, "공룡 도감")
    await rank(session, [make_isbn(1)])
    fake_llm.script(related(None), search("공룡"), submit("이 책 어때요?", other))
    answer = event(await talk(kiosk_client, "아무거나 추천해 줘"), "answer")
    assert [c["library_book_id"] for c in answer["recommendations"]] == [other]
    assert answer["popular_source"] is None


async def test_answer_from_own_popular(
    kiosk_client: AsyncClient,
    fake_llm: LlmSlot,  # noqa: F811
    session: AsyncSession,
    library_a: Tenant,
) -> None:
    """[agent/librarian] 답의 전국 인기 출처 / 우리 도서관 인기로만 고른 답"""
    ours = await _loaned(session, library_a.id, "우리 인기", [1], isbn=make_isbn(21))
    await held(session, library_a.id, 1)
    await rank(session, [make_isbn(21), make_isbn(1)])
    fake_llm.script(related(None), submit("이 책 어때요?", ours))
    answer = event(await talk(kiosk_client, "아무거나 추천해 줘"), "answer")
    assert answer["recommendations"] and answer["popular_source"] is None


async def test_answer_source_from_children_tool(
    kiosk_client: AsyncClient,
    fake_llm: LlmSlot,  # noqa: F811
    session: AsyncSession,
    library_a: Tenant,
) -> None:
    """[agent/librarian] 답의 전국 인기 출처 / 어린이 관련 책 tool"""
    kid = await held(session, library_a.id, 1)
    await add_audience(session, library_a.id, kid, "children")
    await rank(session, children=[make_isbn(1)])
    by_children = turn(call("find_related_children_books", {"library_book_id": None}))
    fake_llm.script(by_children, submit("이 책 어때요?", kid))
    answer = event(await talk(kiosk_client, "아이가 읽을 책 아무거나"), "answer")
    assert [c["library_book_id"] for c in answer["recommendations"]] == [kid]
    assert answer["popular_source"] == SOURCE
