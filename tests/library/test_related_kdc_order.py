"""[catalog/related-recommendation] 같은 KDC 세목 신호의 순서(`improve-similar-books`).

기본은 기준 책과 내용이 가까운 순이고, 벡터 없는 책은 그 뒤에 도서명 순이다.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.library.models.catalog import HoldingStatus, LibraryBook
from app.library.recommendation.related import (
    KDC,
    RELATED_DEPTH,
    VECTOR,
    SimilarSettings,
    find_similar,
    kdc_ranking,
    similar_rankings,
)
from tests.conftest import Tenant
from tests.library.test_related_recommendation import MODEL, load, unlinked

SECTION = "813.7"


async def _books(session: AsyncSession, library_id: int, *titles: str) -> list[int]:
    return [await unlinked(session, library_id, title, kdc=SECTION) for title in titles]


async def _by_vector(session: AsyncSession, library_id: int, base: int, **options) -> list[int]:
    return await kdc_ranking(session, library_id, base, order="vector", model_name=MODEL, **options)


async def test_default_order_is_by_vector(session: AsyncSession, library_a: Tenant) -> None:
    """같은 KDC 세목 신호 / 순서를 정하지 않음"""
    base, c, d = await _books(session, library_a.id, "기준", "가씨", "하디")
    await load(session, library_a.id, {"가씨": 0.2, "하디": 0.9})
    rankings = await similar_rankings(session, MODEL, library_id=library_a.id, library_book_id=base)
    assert rankings[KDC] == [d, c]


async def test_first_title_of_large_section(session: AsyncSession, library_a: Tenant) -> None:
    """같은 KDC 세목 신호 / 큰 세목의 앞 도서명"""
    names = [f"나{n:02d}" for n in range(39)]
    base, first, *_ = await _books(session, library_a.id, "기준", "가장먼저", *names)
    cosines = {name: 0.9 - n / 100 for n, name in enumerate(names)}
    await load(session, library_a.id, {"가장먼저": 0.1, **cosines})

    async def evidence(settings: SimilarSettings) -> dict[int, set[str]]:
        found = await find_similar(
            session, MODEL, library_id=library_a.id, library_book_id=base, settings=settings
        )
        return {item.library_book_id: set(item.ranks) for item in found}

    everything = len(names) + 1
    assert everything > RELATED_DEPTH
    assert KDC not in (await evidence(SimilarSettings(limit=everything))).get(first, set())
    # 도서명 순이면 같은 책이 세목 근거로 나온다
    by_title = await evidence(SimilarSettings(limit=everything, kdc_order="title"))
    assert KDC in by_title[first]


async def test_books_without_vector_come_after(session: AsyncSession, library_a: Tenant) -> None:
    """같은 KDC 세목 신호 / 벡터 없는 책: 적재 뒤에 등록한 책은 벡터가 없다."""
    base, e = await _books(session, library_a.id, "기준", "다")
    await load(session, library_a.id, {"다": 0.3})
    d, c = await _books(session, library_a.id, "나", "가")
    assert await _by_vector(session, library_a.id, base) == [e, c, d]
    assert await _by_vector(session, library_a.id, base, depth=2) == [e, c]
    assert await _by_vector(session, library_a.id, base, depth=1) == [e]


async def test_base_without_vector_uses_titles(session: AsyncSession, library_a: Tenant) -> None:
    """같은 KDC 세목 신호 / 기준 책에 벡터가 없음"""
    d, c = await _books(session, library_a.id, "나", "가")
    await load(session, library_a.id, {"나": 0.9, "가": 0.1})
    [base] = await _books(session, library_a.id, "새기준")
    assert await _by_vector(session, library_a.id, base) == [c, d]


async def test_same_section_of_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """같은 KDC 세목 신호 / 다른 기관의 같은 분류: 벡터가 있는 책도 없는 책도 나오지 않는다."""
    base, own = await _books(session, library_a.id, "기준", "우리책")
    [near] = await _books(session, library_b.id, "가까운책")
    await load(session, library_a.id, {"우리책": 0.2})
    await load(session, library_b.id, {"가까운책": 0.99})
    [plain] = await _books(session, library_a.id, "우리새책")
    [theirs] = await _books(session, library_b.id, "가새책")
    ranking = await _by_vector(session, library_a.id, base)
    assert ranking == [own, plain]
    assert not {near, theirs} & set(ranking)


async def test_only_recommendable_books_fill(session: AsyncSession, library_a: Tenant) -> None:
    """같은 KDC 세목 신호: 채우는 책도 추천 가능한 책만이다."""
    base, near = await _books(session, library_a.id, "기준", "다")
    await load(session, library_a.id, {"다": 0.3})
    await unlinked(session, library_a.id, "가제적", HoldingStatus.WITHDRAWN, kdc=SECTION)
    [plain] = await _books(session, library_a.id, "나")
    assert await _by_vector(session, library_a.id, base) == [near, plain]


async def test_condition_applies_to_fill(session: AsyncSession, library_a: Tenant) -> None:
    """같은 KDC 세목 신호: 부르는 쪽 조건은 채우는 책에도 걸린다."""
    base, e = await _books(session, library_a.id, "기준", "다")
    await load(session, library_a.id, {"다": 0.5})
    _, d = await _books(session, library_a.id, "가", "나")
    within = select(LibraryBook.id).where(LibraryBook.id.in_([d, e]))
    assert await _by_vector(session, library_a.id, base, within=within) == [e, d]


async def test_kdc_scope_is_not_filled(session: AsyncSession, library_a: Tenant) -> None:
    """진단 `kdc_scope`의 벡터 이웃에는 벡터 없는 책을 채우지 않는다."""
    base, near = await _books(session, library_a.id, "기준", "다")
    await load(session, library_a.id, {"다": 0.5})
    await _books(session, library_a.id, "가")
    rankings = await similar_rankings(
        session,
        MODEL,
        library_id=library_a.id,
        library_book_id=base,
        settings=SimilarSettings(signals={VECTOR: 1.0}, kdc_scope=True),
    )
    assert rankings[VECTOR] == [near]
