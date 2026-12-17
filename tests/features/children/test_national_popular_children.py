"""[features/children] 어린이 전국 인기 순위: 묶음은 범위가, 어린이 책인지는 기관이 정한다."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.children.scope import CHILDREN_SCOPE
from app.features.children.tools import children_extension
from app.library.book_scope import SCOPE_TURN, ScopeTurn
from tests.agent.fakes import FakeLlm
from tests.conftest import Tenant
from tests.helpers import add_audience, make_isbn
from tests.library.librarian_helpers import librarian, run_librarian, submit
from tests.library.test_national_popular import held, rank, tool_body
from tests.library.test_related_tool import related


async def _books(session: AsyncSession, library_id: int) -> tuple[list[int], list[int]]:
    """어린이 책 셋(1~3)과 일반 책 셋(4~6). 두 묶음의 순위는 서로 다른 순서다."""
    kids = [await held(session, library_id, n) for n in (1, 2, 3)]
    for book_id in kids:
        await add_audience(session, library_id, book_id, "children")
    grown = [await held(session, library_id, n) for n in (4, 5, 6)]
    await rank(
        session,
        [make_isbn(n) for n in (1, 2, 3, 6, 4, 5)],
        [make_isbn(n) for n in (3, 4, 1, 2)],
    )
    return kids, grown


async def _anything(
    session: AsyncSession, library_id: int, *, on: bool, name: str = "find_related_books"
) -> list[int]:
    llm = FakeLlm([related(None, name), submit("있어요.")])
    await run_librarian(
        session,
        llm,
        library_id,
        "아무거나",
        prof=librarian(children_extension()),
        tool_values={SCOPE_TURN: ScopeTurn(CHILDREN_SCOPE, on=on, auto=False)},
    )
    return [b["library_book_id"] for b in tool_body(llm)["books"]]


async def test_scope_on(session: AsyncSession, library_a: Tenant) -> None:
    """[features/children] 어린이 전국 인기 순위 / 켜진 범위, 어린이 순위의 일반 도서"""
    kids, grown = await _books(session, library_a.id)
    assert await _anything(session, library_a.id, on=True) == [kids[2], kids[0], kids[1]]
    stored = await session.scalar(
        text("SELECT count(*) FROM library_book_audiences WHERE library_book_id = :id"),
        {"id": grown[0]},
    )
    assert stored == 0  # 어린이 순위에 있어도 구분은 바뀌지 않는다


async def test_scope_off(session: AsyncSession, library_a: Tenant) -> None:
    """[features/children] 어린이 전국 인기 순위 / 꺼진 범위"""
    _, grown = await _books(session, library_a.id)
    assert await _anything(session, library_a.id, on=False) == [grown[2], grown[0], grown[1]]


async def test_children_tool_with_scope_off(session: AsyncSession, library_a: Tenant) -> None:
    """[features/children] 어린이 전국 인기 순위 / 어린이 관련 책 tool"""
    kids, _ = await _books(session, library_a.id)
    found = await _anything(session, library_a.id, on=False, name="find_related_children_books")
    assert found == [kids[2], kids[0], kids[1]]


async def test_other_library_audience(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[features/children] 어린이 전국 인기 순위 / 다른 기관의 어린이 구분"""
    await held(session, library_a.id, 1)
    theirs = await held(session, library_b.id, 1)
    await add_audience(session, library_b.id, theirs, "children")
    await rank(session, children=[make_isbn(1)])
    assert await _anything(session, library_a.id, on=True) == []
    assert await _anything(session, library_b.id, on=True) == [theirs]
