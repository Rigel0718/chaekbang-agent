"""[catalog/collection-search] 소장 도서 후보 검색."""

import unicodedata

import pytest
from sqlalchemy import case, func, literal, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.models import Book
from app.core.errors import NotFoundError
from app.core.text import compact_sql, korean_order
from app.library.models.catalog import LibraryBook
from app.library.recommendation.search import (
    OFFICIAL_ONLY,
    WEIGHTS,
    _counts,
    _pattern,
    clean_keywords,
    get_candidate,
    recommendable_ids,
    search_collection,
)
from app.library.recommendation.topic import keyword_ranking
from tests.conftest import Tenant
from tests.helpers import add_held_book, add_holding, add_library_book


async def _ids(session: AsyncSession, library_id: int, keywords, **kw) -> list[int]:
    return [c.library_book.id for c in await search_collection(session, library_id, keywords, **kw)]


# --- 추천 가능한 책 ---


async def test_on_loan_only_is_found(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 추천 가능한 책 / 대출 중 사본만 있음"""
    book = await add_held_book(session, library_a.id, "on_loan", "on_loan", title="공룡 백과")
    [found] = await search_collection(session, library_a.id, ["공룡"])
    assert found.library_book.id == book["id"]
    assert (found.available_count, found.on_loan_count) == (0, 2)


async def test_lost_only_is_excluded(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 추천 가능한 책 / 분실 사본만 있음"""
    await add_held_book(session, library_a.id, "lost", title="공룡 백과")
    await add_held_book(session, library_a.id, "damaged", "lost", title="공룡 도감")
    assert await _ids(session, library_a.id, ["공룡"]) == []


async def test_withdrawn_only_is_excluded(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 추천 가능한 책 / 제적 사본만 있음"""
    await add_held_book(session, library_a.id, "withdrawn", title="공룡 백과")
    await add_library_book(session, library_a.id, None, title="사본 없는 공룡")
    assert await _ids(session, library_a.id, ["공룡"]) == []
    assert list(await session.scalars(recommendable_ids(library_a.id))) == []


# --- 키워드 검색 ---


async def test_official_description(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 키워드 검색 / 공식 서지의 소개로 찾기"""
    book = await add_held_book(
        session,
        library_a.id,
        title="밤의 박물관",
        official={"title": "밤의 박물관", "description": "공룡 뼈가 살아나는 밤"},
    )
    assert await _ids(session, library_a.id, ["공룡"]) == [book["id"]]


async def test_author_substring(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 키워드 검색 / 저자 원문 일부로 찾기"""
    book = await add_held_book(
        session,
        library_a.id,
        title="프로젝트 헤일메리",
        official={"title": "프로젝트 헤일메리", "author": "앤디 위어 저/박아람 역"},
    )
    assert await _ids(session, library_a.id, ["앤디 위어"]) == [book["id"]]


async def test_without_official(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 키워드 검색 / 공식 서지 없는 책"""
    book = await add_held_book(session, library_a.id, title="마을 공룡 이야기")
    assert await _ids(session, library_a.id, ["공룡"]) == [book["id"]]


async def test_spacing(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 키워드 검색 / 띄어쓰기 차이"""
    book = await add_held_book(session, library_a.id, title="공룡 백과")
    assert await _ids(session, library_a.id, ["공룡백과"]) == [book["id"]]
    assert await _ids(session, library_a.id, ["공룡 백 과"]) == [book["id"]]


async def test_case_insensitive(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 키워드 검색 / 대소문자 구분 없음"""
    book = await add_held_book(session, library_a.id, title="Dinosaur Atlas")
    assert await _ids(session, library_a.id, ["dinosaur"]) == [book["id"]]


async def test_special_characters(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 키워드 검색 / 특수 문자"""
    hit = await add_held_book(session, library_a.id, title="100% 즐기는 여행")
    await add_held_book(session, library_a.id, title="1000가지 요리")
    await add_held_book(session, library_a.id, title="100_퀴즈")
    assert await _ids(session, library_a.id, ["100%"]) == [hit["id"]]
    under = await _ids(session, library_a.id, ["0_"])
    assert len(under) == 1


async def test_subtitle_and_series(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 키워드 검색 / 부제와 시리즈명"""
    sub = await add_held_book(
        session, library_a.id, title="가", official={"title": "가", "subtitle": "공룡의 시대"}
    )
    series = await add_held_book(
        session, library_a.id, title="나", official={"title": "나", "series_name": "공룡 탐험대"}
    )
    assert set(await _ids(session, library_a.id, ["공룡"])) == {sub["id"], series["id"]}


# --- 결과 순서와 개수 ---


async def test_title_before_description(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 결과 순서와 개수 / 도서명이 소개보다 앞"""
    desc = await add_held_book(
        session, library_a.id, title="가나다", description="공룡이 나오는 이야기"
    )
    title = await add_held_book(session, library_a.id, title="하하 공룡")
    assert await _ids(session, library_a.id, ["공룡"]) == [title["id"], desc["id"]]


async def test_available_first(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 결과 순서와 개수 / 대출 가능한 책이 앞"""
    on_loan = await add_held_book(session, library_a.id, "on_loan", title="가 공룡")
    available = await add_held_book(session, library_a.id, "available", title="하 공룡")
    assert await _ids(session, library_a.id, ["공룡"]) == [available["id"], on_loan["id"]]


async def test_keyword_scores_add_up(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 결과 순서와 개수 / 키워드별 가중치 합"""
    one = await add_held_book(session, library_a.id, title="가 공룡")
    both = await add_held_book(session, library_a.id, title="하 공룡", description="화석 이야기")
    assert await _ids(session, library_a.id, ["공룡", "화석"]) == [both["id"], one["id"]]


async def _titles(session: AsyncSession, library_id: int, keywords) -> list[str]:
    return [c.library_book.title for c in await search_collection(session, library_id, keywords)]


async def test_same_score_ganada(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 결과 순서와 개수 / 같은 점수는 가나다순"""
    for title in ["하늘", "가나다", "나비"]:
        await add_held_book(session, library_a.id, title=title, description="공룡 이야기")
    assert await _titles(session, library_a.id, ["공룡"]) == ["가나다", "나비", "하늘"]


async def test_same_score_mixed_scripts(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 결과 순서와 개수 / 같은 점수에 숫자·한글·영문"""
    for title in ["ABC 동화", "하늘", "10대"]:
        await add_held_book(session, library_a.id, title=title, description="공룡 이야기")
    assert await _titles(session, library_a.id, ["공룡"]) == ["10대", "하늘", "ABC 동화"]


async def test_limit(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 결과 순서와 개수 / 개수 제한"""
    for i in range(11):
        await add_held_book(session, library_a.id, title=f"공룡 {i:02d}")
    assert len(await _ids(session, library_a.id, ["공룡"])) == 10
    assert len(await _ids(session, library_a.id, ["공룡"], limit=50)) == 10


# --- 둘러보기, 범위 ---


async def test_browse_without_keywords(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 키워드 없는 둘러보기 / 키워드 없음"""
    on_loan = await add_held_book(session, library_a.id, "on_loan", title="가")
    available = await add_held_book(session, library_a.id, title="하")
    await add_held_book(session, library_a.id, "lost", title="나")
    assert await _ids(session, library_a.id, []) == [available["id"], on_loan["id"]]
    assert await _ids(session, library_a.id, ["  "]) == [available["id"], on_loan["id"]]


async def test_browse_ganada(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 키워드 없는 둘러보기 / 둘러보기는 가나다순"""
    for title in ["하늘", "가나다", "나비"]:
        await add_held_book(session, library_a.id, title=title)
    assert await _titles(session, library_a.id, []) == ["가나다", "나비", "하늘"]


async def test_within(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 검색 범위 좁히기 / 조건 적용"""
    keep = await add_held_book(session, library_a.id, title="공룡 가")
    await add_held_book(session, library_a.id, title="공룡 나")
    within = select(LibraryBook.id).where(LibraryBook.id == keep["id"])
    assert await _ids(session, library_a.id, ["공룡"], within=within) == [keep["id"]]


async def test_other_library_excluded(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[catalog/collection-search] 검색의 기관 범위 / 다른 기관 도서 제외"""
    await add_held_book(session, library_b.id, title="공룡 백과")
    assert await _ids(session, library_a.id, ["공룡"]) == []
    assert await _ids(session, library_a.id, []) == []


async def test_get_candidate_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[catalog/collection-search] 검색의 기관 범위 / 상세 조회도 기관 범위"""
    book = await add_held_book(session, library_b.id, title="공룡")
    with pytest.raises(NotFoundError):
        await get_candidate(session, library_a.id, book["id"])


async def test_nbsp_in_title(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 키워드 검색 / 띄어쓰기 차이 (줄바꿈 없는 공백)

    PostgreSQL의 `\\s`는 U+00A0을 공백으로 보지 않아 예전 규칙으로는 찾지 못했다.
    """
    book = await add_held_book(session, library_a.id, title="공룡 백과")
    assert await _ids(session, library_a.id, ["공룡백과"]) == [book["id"]]
    assert await _ids(session, library_a.id, ["공룡 백과"]) == [book["id"]]


# --- 키워드 비교 값 (add-compact-search-columns) ---


def _in_place_ranking(library_id: int, words: list[str]):
    """검색할 때 칸마다 그 자리에서 맞춰 비교하던 예전 식. 저장된 맞춘 값과 결과가 같아야 한다."""
    terms = []
    for word in words:
        pattern = _pattern(word)
        for field, weight in WEIGHTS:
            if field in OFFICIAL_ONLY:
                shown = getattr(Book, field)
            elif field == "description":  # 소개만 기관 값이 먼저다
                shown = func.coalesce(LibraryBook.description, Book.description)
            else:
                shown = func.coalesce(getattr(Book, field), getattr(LibraryBook, field))
            terms.append(case((compact_sql(shown).like(pattern, escape="\\"), weight), else_=0))
    score = literal(0)
    for term in terms:
        score = score + term
    counts = _counts(library_id)
    return (
        select(LibraryBook.id)
        .join(counts, counts.c.library_book_id == LibraryBook.id)
        .outerjoin(Book, Book.id == LibraryBook.book_id)
        .where(LibraryBook.library_id == library_id, score > 0)
        .order_by(
            score.desc(),
            (counts.c.available > 0).desc(),
            korean_order(func.coalesce(Book.title, LibraryBook.title)),
            LibraryBook.id,
        )
    )


async def test_same_as_in_place_compact(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 키워드 비교 값 / 그 자리 맞추기와 같은 결과"""
    nfd = lambda value: unicodedata.normalize("NFD", value)  # noqa: E731
    official_values = [
        {"title": "공룡 백과", "description": "ＡＢＣ 공룡 이야기"},
        {"title": "ＡＢＣ 살인사건", "subtitle": "공룡 이야기", "author": "애거서 크리스티"},
        {"title": "밤의 박물관", "series_name": "공룡 시리즈", "description": ""},
        {"title": nfd("이야기 공룡"), "description": None},
        {"title": "바다", "description": "이야기​가 있는 abc"},
        {"title": "하늘", "author": "공룡 지음", "description": "공룡"},
    ]
    for i, values in enumerate(official_values):
        statuses = ("on_loan",) if i % 2 else ("available",)
        await add_held_book(
            session,
            library_a.id,
            *statuses,
            title=f"기관 도서명 {i} 공룡",
            description="기관 소개 이야기" if i % 2 else None,
            official=values,
        )
    own_values = [
        {"title": "마을 공룡 이야기"},
        {"title": "ＡＢＣ　동화", "description": "공룡"},
        {"title": nfd("공룡 백과"), "author": "ＡＢＣ 지음"},
        {"title": "가나다", "description": "abc 이야기 공룡"},
        {"title": "가나다", "description": None},
        {"title": "10대 공룡", "description": ""},
    ]
    for i, values in enumerate(own_values):
        statuses = ("available",) if i % 3 else ("on_loan", "lost")
        await add_held_book(session, library_a.id, *statuses, **values)
    sizes = []
    for keywords in (["공룡"], ["abc", "이야기"], ["공룡", "ＡＢＣ", "이야 기"], ["없는말"]):
        words = clean_keywords(keywords)
        expected = list(await session.scalars(_in_place_ranking(library_a.id, words).limit(30)))
        assert await keyword_ranking(session, library_a.id, keywords, depth=30) == expected
        sizes.append(len(expected))
    assert sizes[0] == 10 and sizes[1] > 0 and sizes[2] > sizes[0] and sizes[3] == 0


async def test_fullwidth_and_nfd_values(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 키워드 비교 값 / 전각·분해형 값"""
    wide = await add_held_book(session, library_a.id, title="ＡＢＣ 살인사건")
    decomposed = await add_held_book(
        session, library_a.id, title=unicodedata.normalize("NFD", "데미안")
    )
    assert await _ids(session, library_a.id, ["abc살인"]) == [wide["id"]]
    assert await _ids(session, library_a.id, ["데미안"]) == [decomposed["id"]]


async def test_edited_value_is_found(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 키워드 비교 값 / 고친 값으로 찾기"""
    book = await add_held_book(session, library_a.id, title="마을 이야기")
    assert await _ids(session, library_a.id, ["공룡"]) == []
    await session.execute(
        update(LibraryBook).where(LibraryBook.id == book["id"]).values(title="마을 공룡 이야기")
    )
    assert await _ids(session, library_a.id, ["공룡"]) == [book["id"]]


async def test_official_value_hides_library_value(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 키워드 비교 값 / 공식 값이 있으면 기관 값은 보지 않음"""
    await add_held_book(
        session,
        library_a.id,
        title="밤의 박물관 공룡",
        official={"title": "밤의 박물관", "description": "박물관의 밤"},
    )
    assert await _ids(session, library_a.id, ["공룡"]) == []


async def test_library_description_is_compared(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[catalog/collection-search] 키워드 비교 값 / 고친 소개로 찾기, 다른 기관의 고친 소개"""
    book = await add_held_book(
        session,
        library_a.id,
        title="밤의 박물관",
        description="공룡 뼈가 살아나는 밤",
        official={"title": "밤의 박물관", "description": "우주에서 온 밤"},
    )
    other = await add_library_book(session, library_b.id, book["isbn"], book_id=book["book_id"])
    await add_holding(session, library_b.id, other["id"], "B-1")
    assert await _ids(session, library_a.id, ["공룡"]) == [book["id"]]
    assert await _ids(session, library_a.id, ["우주"]) == []
    assert await _ids(session, library_b.id, ["공룡"]) == []
    assert await _ids(session, library_b.id, ["우주"]) == [other["id"]]


async def test_library_value_when_official_empty(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/collection-search] 키워드 비교 값 / 공식 값이 비면 기관 값"""
    book = await add_held_book(
        session,
        library_a.id,
        title="밤의 박물관",
        description="공룡 뼈가 살아나는 밤",
        official={"title": "밤의 박물관", "description": None},
    )
    assert await _ids(session, library_a.id, ["공룡"]) == [book["id"]]
