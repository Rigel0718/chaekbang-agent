"""같은 책의 판본 판정(`app/library/recommendation/editions.py`): 묶기와 다른 판본.

[catalog/related-recommendation] 제품 경로 결과의 판본 합치기, [catalog/book-lookup] 책 값의 다른
판본이 이 판정을 쓴다.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.library.recommendation.editions import editions_of, merge_editions
from tests.conftest import Tenant
from tests.helpers import add_held_book


async def book(session: AsyncSession, library_id: int, title: str, author: str, *statuses: str):
    return (await add_held_book(session, library_id, *statuses, title=title, author=author))["id"]


async def test_merge_keeps_first_edition(session: AsyncSession, library_a: Tenant) -> None:
    """판본이 둘 오르면 앞의 한 권만 남고 다른 순서는 그대로다."""
    old = await book(session, library_a.id, "채식주의자", "한강 지음")
    other = await book(session, library_a.id, "소년이 온다", "한강 지음")
    new = await book(session, library_a.id, "채식주의자 (리커버)", "한강 지음")
    assert await merge_editions(session, library_a.id, [other, new, old]) == [other, new]


async def test_merge_leaves_namesake(session: AsyncSession, library_a: Tenant) -> None:
    """도서명만 같고 지은이가 겹치지 않으면 다른 책이다."""
    first = await book(session, library_a.id, "여행", "김하나 지음")
    second = await book(session, library_a.id, "여행", "이둘 지음")
    assert await merge_editions(session, library_a.id, [first, second]) == [first, second]


async def test_merge_chains_through_shared_writers(
    session: AsyncSession, library_a: Tenant
) -> None:
    """A와 B, B와 C가 지은이를 나누면 셋이 한 묶음이다."""
    a = await book(session, library_a.id, "함께 쓴 책", "김하나 지음")
    b = await book(session, library_a.id, "함께 쓴 책 (개정판)", "김하나, 이둘 지음")
    c = await book(session, library_a.id, "함께 쓴 책 [큰글자]", "이둘 지음")
    assert await merge_editions(session, library_a.id, [c, a, b]) == [c]


async def test_merge_ignores_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """다른 기관의 id는 판정 값이 없어 합치지 않는다."""
    mine = await book(session, library_a.id, "채식주의자", "한강 지음")
    theirs = await book(session, library_b.id, "채식주의자 (리커버)", "한강 지음")
    assert await merge_editions(session, library_a.id, [mine, theirs]) == [mine, theirs]


async def test_editions_of_unchanged(session: AsyncSession, library_a: Tenant) -> None:
    """기준 책의 다른 판본은 제적 판본까지 본다(옮기기 전과 같은 동작)."""
    base = await book(session, library_a.id, "총 균 쇠", "재레드 다이아몬드 지음")
    spaced = await book(session, library_a.id, "총, 균, 쇠", "재레드 다이아몬드 지음", "withdrawn")
    assert await editions_of(session, library_a.id, [base]) == {spaced}
