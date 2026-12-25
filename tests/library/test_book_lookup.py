"""[catalog/book-lookup] 도서명·저자 찾기와 자동완성."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.library.recommendation import lookup
from app.library.recommendation.lookup import (
    FIND_LIMIT,
    Stage,
    find_books,
    found_in_text,
    get_findable,
    suggest_books,
)
from tests.conftest import Tenant
from tests.helpers import add_audience, add_held_book


async def _found(session: AsyncSession, library_id: int, query: str) -> list[str]:
    return [f.candidate.library_book.title for f in await find_books(session, library_id, query)]


async def _suggested(session: AsyncSession, library_id: int, query: str) -> list[str]:
    return [s.title for s in await suggest_books(session, library_id, query)]


# --- 찾을 수 있는 책 ---


async def test_other_library_book(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[catalog/book-lookup] 찾을 수 있는 책 / 다른 기관의 책"""
    await add_held_book(session, library_b.id, title="데미안")
    assert await _found(session, library_a.id, "데미안") == []
    assert await _suggested(session, library_a.id, "데미") == []
    assert await found_in_text(session, library_a.id, "데미안 있어요?") == []


async def test_lost_only_book(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 찾을 수 있는 책 / 분실 사본만 있는 책"""
    lost = await add_held_book(session, library_a.id, "lost", title="데미안")
    assert await _found(session, library_a.id, "데미안") == []
    assert await _suggested(session, library_a.id, "데미") == []
    try:
        await get_findable(session, library_a.id, lost["id"])
    except NotFoundError:
        pass
    else:
        raise AssertionError("분실 사본만 있는 책은 고를 수 없다")


async def test_children_and_general_both_found(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 찾을 수 있는 책 / 어린이 구분과 무관"""
    kids = await add_held_book(session, library_a.id, title="공룡 그림책")
    await add_audience(session, library_a.id, kids["id"])
    await add_held_book(session, library_a.id, title="공룡 진화사")
    assert sorted(await _found(session, library_a.id, "공룡")) == ["공룡 그림책", "공룡 진화사"]


# --- 도서명·저자 찾기 ---


async def test_exact_title_first(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 도서명·저자 찾기 / 정확한 도서명"""
    await add_held_book(session, library_a.id, title="데미안 다시 읽기")
    await add_held_book(session, library_a.id, title="데미안")
    found = await find_books(session, library_a.id, "데미안")
    assert found[0].candidate.library_book.title == "데미안"
    assert found[0].stage == Stage.TITLE_EXACT


async def test_spacing_difference(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 도서명·저자 찾기 / 띄어쓰기 차이"""
    await add_held_book(session, library_a.id, title="최소한의 한국사")
    assert await _found(session, library_a.id, "최소한의한국사") == ["최소한의 한국사"]


async def test_part_of_title(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 도서명·저자 찾기 / 도서명 일부"""
    title = "은하수를 여행하는 히치하이커를 위한 안내서 1"
    await add_held_book(session, library_a.id, title=title)
    assert await _found(session, library_a.id, "히치하이커") == [title]


async def test_author(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 도서명·저자 찾기 / 저자"""
    await add_held_book(
        session, library_a.id, title="프로젝트 헤일메리", author="앤디 위어 저/박아람 역"
    )
    assert await _found(session, library_a.id, "앤디위어") == ["프로젝트 헤일메리"]


async def test_vowel_typo(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 도서명·저자 찾기 / 모음 오타"""
    await add_held_book(session, library_a.id, title="데미안")
    [found] = await find_books(session, library_a.id, "데미얀")
    assert found.candidate.library_book.title == "데미안"
    assert found.stage == Stage.FUZZY


async def test_final_consonant_typo(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 도서명·저자 찾기 / 받침 오타"""
    await add_held_book(session, library_a.id, title="싯다르타")
    assert await _found(session, library_a.id, "시다르타") == ["싯다르타"]


@pytest.mark.parametrize(
    ("title", "author", "query", "similar"),
    [
        # 도서명 오타의 비슷한 말: 판본 표기는 빼고 띄어쓰기는 도서명 그대로
        ("소년이 온다 (특별판)", "한강 저", "소녀이온다", "소년이 온다"),
        # 도서명 일부의 비슷한 말
        ("은하수를 여행하는 히치하이커를 위한 안내서 1", "애덤스 저", "히치하이거", "히치하이커"),
        # 저자 오타의 비슷한 말
        ("프로젝트 헤일메리", "앤디 위어 저/박아람 역", "앤디위오", "앤디 위어"),
    ],
)
async def test_similar_text(
    session: AsyncSession, library_a: Tenant, title: str, author: str, query: str, similar: str
) -> None:
    """[catalog/book-lookup] 비슷한 말 / 도서명 오타, 도서명 일부, 저자 오타의 비슷한 말"""
    await add_held_book(session, library_a.id, title=title, author=author)
    [found] = await find_books(session, library_a.id, query)
    assert found.stage == Stage.FUZZY
    assert found.similar_text == similar


async def test_no_similar_text_when_contained(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 비슷한 말 / 그대로 맞은 책"""
    await add_held_book(session, library_a.id, title="최소한의 한국사")
    [found] = await find_books(session, library_a.id, "최소한의한국사")
    assert found.similar_text is None


def test_similar_text_prefers_title() -> None:
    """[catalog/book-lookup] 비슷한 말: 차이가 같으면 도서명이 저자보다 먼저다."""
    assert lookup.similar_text("데미얀", "데미안", "데미언") == "데미안"


async def test_unrelated_query(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 도서명·저자 찾기 / 관계없는 질의"""
    for title in ("데미안", "싯다르타", "최소한의 한국사", "공룡 그림책", "요리 노트"):
        await add_held_book(session, library_a.id, title=title)
    assert await _found(session, library_a.id, "양자회로설계") == []


async def test_limit(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 도서명·저자 찾기 / 개수 제한"""
    for i in range(FIND_LIMIT + 1):
        await add_held_book(session, library_a.id, title=f"공룡 이야기 {i}")
    assert len(await _found(session, library_a.id, "공룡")) == FIND_LIMIT


async def test_special_characters_are_literal(session: AsyncSession, library_a: Tenant) -> None:
    """`%`, `_`는 글자 그대로 찾는다. 와일드카드로 맞는 책은 포함이 아니라 오타 유사로만 나온다."""
    await add_held_book(session, library_a.id, title="100% 여행")
    await add_held_book(session, library_a.id, title="1000 여행")
    found = await find_books(session, library_a.id, "100%")
    contained = [f.candidate.library_book.title for f in found if f.stage != Stage.FUZZY]
    assert contained == ["100% 여행"]


# --- 찾기 결과 순서 ---


async def test_exact_before_prefix(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 찾기 결과 순서 / 정확한 일치가 먼저"""
    await add_held_book(session, library_a.id, title="데미안 읽기")
    await add_held_book(session, library_a.id, title="데미안")
    assert await _found(session, library_a.id, "데미안") == ["데미안", "데미안 읽기"]


async def test_title_before_author(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 찾기 결과 순서 / 도서명이 저자보다 먼저"""
    await add_held_book(session, library_a.id, title="여름의 책", author="헤세 연구회")
    await add_held_book(session, library_a.id, title="헤세 평전", author="김작가")
    assert await _found(session, library_a.id, "헤세") == ["헤세 평전", "여름의 책"]


async def test_contains_before_fuzzy(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 찾기 결과 순서 / 포함이 유사보다 먼저"""
    await add_held_book(session, library_a.id, title="데미얀 연구")
    await add_held_book(session, library_a.id, title="데미안")
    found = await find_books(session, library_a.id, "데미얀")
    assert [f.candidate.library_book.title for f in found] == ["데미얀 연구", "데미안"]
    assert [f.stage for f in found] == [Stage.TITLE_PREFIX, Stage.FUZZY]


async def test_available_first_in_same_stage(session: AsyncSession, library_a: Tenant) -> None:
    """같은 방식 안에서는 대출 가능한 책이 먼저다."""
    await add_held_book(session, library_a.id, "on_loan", title="공룡 가")
    await add_held_book(session, library_a.id, "available", title="공룡 나")
    assert await _found(session, library_a.id, "공룡") == ["공룡 나", "공룡 가"]


async def test_same_stage_ganada(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 찾기 결과 순서 / 같은 방식 안에서는 가나다순"""
    for title in ["하늘", "가나다", "나비"]:
        await add_held_book(session, library_a.id, title=title, author="김하늘")
    found = await find_books(session, library_a.id, "김하늘")
    assert [f.candidate.library_book.title for f in found] == ["가나다", "나비", "하늘"]
    assert {f.stage for f in found} == {Stage.AUTHOR_CONTAINS}


async def test_same_stage_mixed_scripts(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 찾기 결과 순서 / 같은 방식 안에서 숫자·한글·영문"""
    for title in ["ABC 동화", "하늘", "10대"]:
        await add_held_book(session, library_a.id, title=title, author="김하늘")
    found = await find_books(session, library_a.id, "김하늘")
    assert [f.candidate.library_book.title for f in found] == ["10대", "하늘", "ABC 동화"]
    assert {f.stage for f in found} == {Stage.AUTHOR_CONTAINS}


async def test_korean_order_keeps_comparison(session: AsyncSession, library_a: Tenant) -> None:
    """[platform/text-normalization] 도서명 정렬 순서 / 비교는 그대로"""
    await add_held_book(session, library_a.id, title="Apple")
    found = await find_books(session, library_a.id, "apple")
    assert [(f.candidate.library_book.title, f.stage) for f in found] == [
        ("Apple", Stage.TITLE_EXACT)
    ]


# --- 짧은 질의(두 글자 이하) ---


async def _add_titles(session: AsyncSession, library_id: int, *titles: str) -> None:
    for title in titles:
        await add_held_book(session, library_id, title=title, author="테스터")


async def _stages(session: AsyncSession, library_id: int, query: str) -> list[tuple[str, int]]:
    found = await find_books(session, library_id, query)
    return [(f.candidate.library_book.title, f.stage) for f in found]


async def test_short_partial_syllable(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 짧은 질의의 포함 / 글자 일부만 맞은 책"""
    titles = ("만복이네 떡집", "도둑맞은 집중력", "마법 천자문")
    await _add_titles(session, library_a.id, *titles)
    assert await _found(session, library_a.id, "마") == ["마법 천자문"]


async def test_one_syllable_word_start_only(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 짧은 질의의 포함 / 한 글자는 낱말 첫머리만"""
    await _add_titles(session, library_a.id, "고양이 해결사", "우리 이야기", "이상한 나라")
    assert await _stages(session, library_a.id, "이") == [
        ("이상한 나라", Stage.TITLE_PREFIX),
        ("우리 이야기", Stage.TITLE_CONTAINS),
    ]


async def test_one_syllable_author(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 짧은 질의의 포함 / 한 글자 저자"""
    await add_held_book(session, library_a.id, title="가나다", author="이하늘")
    await add_held_book(session, library_a.id, title="나비", author="김이슬")
    assert await _stages(session, library_a.id, "이") == [("가나다", Stage.AUTHOR_CONTAINS)]


async def test_short_across_words(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 짧은 질의의 포함 / 낱말 사이를 걸친 글자"""
    await _add_titles(session, library_a.id, "한국사 과학", "사과가 쿵!")
    assert await _found(session, library_a.id, "사과") == ["사과가 쿵!"]


async def test_short_joined_words(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 짧은 질의의 포함 / 띄어 쓴 낱말을 붙여 친 질의"""
    await _add_titles(session, library_a.id, "이건 내 책이야")
    assert await _stages(session, library_a.id, "내책") == [
        ("이건 내 책이야", Stage.TITLE_CONTAINS)
    ]


async def test_short_inside_a_word(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 짧은 질의의 포함 / 낱말 안의 글자"""
    await _add_titles(session, library_a.id, "그림책 여행")
    assert await _stages(session, library_a.id, "림책") == [("그림책 여행", Stage.TITLE_CONTAINS)]


async def test_short_composing_jamo(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 짧은 질의의 포함 / 입력 중인 글자"""
    await _add_titles(session, library_a.id, "데미안")
    assert await _stages(session, library_a.id, "데ㅁ") == [("데미안", Stage.TITLE_PREFIX)]


async def test_short_suggest_unchanged(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 짧은 질의의 포함 / 자동완성은 그대로"""
    await _add_titles(session, library_a.id, "만복이네 떡집")
    assert await _suggested(session, library_a.id, "마") == ["만복이네 떡집"]


async def test_short_stages(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 찾기 결과 순서: 짧은 질의도 전체, 앞부분, 포함, 저자 순이다."""
    await _add_titles(session, library_a.id, "남한강 여행", "한강 산책", "한강")
    await add_held_book(session, library_a.id, title="가나다", author="한강 저")
    assert await _stages(session, library_a.id, "한강") == [
        ("한강", Stage.TITLE_EXACT),
        ("한강 산책", Stage.TITLE_PREFIX),
        ("남한강 여행", Stage.TITLE_CONTAINS),
        ("가나다", Stage.AUTHOR_CONTAINS),
    ]


async def test_short_edition_and_regex_characters(session: AsyncSession, library_a: Tenant) -> None:
    """판본 표기는 짧은 질의에서도 무시하고, 정규식 기호와 `%`는 글자 그대로 찾는다."""
    await _add_titles(session, library_a.id, "여행 (마법판)", "C+ 언어", "Cc 언어", "5% 저축")
    assert await _found(session, library_a.id, "마법") == []
    assert await _found(session, library_a.id, "c+") == ["C+ 언어"]
    assert await _found(session, library_a.id, "5%") == ["5% 저축"]
    assert await _found(session, library_a.id, "..") == []


async def test_short_correct_word(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 짧은 질의의 오타 유사 / 바르게 친 낱말"""
    await _add_titles(session, library_a.id, "사과가 쿵!", "파과", "사강의 편지")
    assert await _found(session, library_a.id, "사과") == ["사과가 쿵!"]


async def test_short_word_only_inside(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 짧은 질의의 오타 유사 / 낱말 안에만 있는 말"""
    await _add_titles(session, library_a.id, "의사 이야기", "전문의가 쓴 책")
    assert await _stages(session, library_a.id, "의가") == [
        ("전문의가 쓴 책", Stage.TITLE_CONTAINS),
        ("의사 이야기", Stage.FUZZY),
    ]


async def test_short_other_length(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 짧은 질의의 오타 유사 / 글자 수가 다른 낱말"""
    await _add_titles(session, library_a.id, "맛 이야기")
    assert await _found(session, library_a.id, "마사") == []


async def test_short_few_jamo(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 짧은 질의의 오타 유사 / 자모가 적은 두 글자"""
    await _add_titles(session, library_a.id, "7살 첫 수학")
    assert await _stages(session, library_a.id, "7사") == [("7살 첫 수학", Stage.FUZZY)]


async def test_one_syllable_no_typo(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 짧은 질의의 오타 유사 / 한 글자"""
    await _add_titles(session, library_a.id, "달 이야기")
    assert await _found(session, library_a.id, "닭") == []


async def test_short_correct_word_in_other_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[catalog/book-lookup] 짧은 질의의 오타 유사 / 다른 기관에만 있는 바른 낱말"""
    await _add_titles(session, library_a.id, "안녕 하루")
    await _add_titles(session, library_b.id, "안넝 마을")
    assert await _stages(session, library_a.id, "안넝") == [("안녕 하루", Stage.FUZZY)]


async def test_short_common_word_first(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 짧은 질의의 유사 순서 / 많이 나오는 낱말이 먼저"""
    await _add_titles(session, library_a.id, "모두 함께", "모자 도둑", "모자 가게")
    expected = ["모자 가게", "모자 도둑", "모두 함께"]
    assert await _found(session, library_a.id, "모다") == expected


async def test_short_title_before_author(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 짧은 질의의 유사 순서 / 도서명이 저자보다 먼저"""
    await add_held_book(session, library_a.id, title="가나다", author="안성기")
    await _add_titles(session, library_a.id, "안녕 하루")
    assert await _found(session, library_a.id, "안넝") == ["안녕 하루", "가나다"]


async def test_short_ignores_lost_books(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 짧은 질의의 유사 순서 / 찾을 수 없는 책은 세지 않음"""
    await _add_titles(session, library_a.id, "모두 함께")
    for title in ("모자 가게", "모자 도둑"):
        await add_held_book(session, library_a.id, "lost", title=title)
    assert await _found(session, library_a.id, "모다") == ["모두 함께"]


async def test_short_counts_only_this_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[catalog/book-lookup] 짧은 질의의 유사 순서 / 다른 기관의 책은 세지 않음"""
    await _add_titles(session, library_a.id, "모두 함께", "모두 안녕", "모자 가게")
    await _add_titles(session, library_b.id, *(f"모자 {i}" for i in range(5)))
    expected = ["모두 안녕", "모두 함께", "모자 가게"]
    assert await _found(session, library_a.id, "모다") == expected


async def test_short_similar_text(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 비슷한 말 / 짧은 질의의 비슷한 말"""
    await _add_titles(session, library_a.id, "나는 나의 주인", "나의 하루")
    found = await find_books(session, library_a.id, "나늬")
    assert [f.similar_text for f in found] == ["나의", "나의"]


async def test_short_continuing_similar_text(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 비슷한 말 / 이어지는 글자의 비슷한 말"""
    await _add_titles(session, library_a.id, "소년이 온다")
    [found] = await find_books(session, library_a.id, "소녀")
    assert (found.stage, found.similar_text) == (Stage.FUZZY, "소년")


async def test_short_limit(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 도서명·저자 찾기 / 개수 제한: 포함과 유사를 더해도 10권이다."""
    await _add_titles(session, library_a.id, *(f"전문의가 {i}" for i in range(4)))
    await _add_titles(session, library_a.id, *(f"의사 {i}" for i in range(FIND_LIMIT)))
    stages = [stage for _, stage in await _stages(session, library_a.id, "의가")]
    assert stages == [Stage.TITLE_CONTAINS] * 4 + [Stage.FUZZY] * (FIND_LIMIT - 4)


# --- 자동완성 ---


async def test_suggest_composing_jamo(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 자동완성 / 조합 중인 자모"""
    await add_held_book(session, library_a.id, title="데미안")
    assert await _suggested(session, library_a.id, "데미ㅇ") == ["데미안"]


async def test_suggest_word_prefix(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 자동완성 / 낱말 앞부분"""
    await add_held_book(session, library_a.id, title="진짜 진짜 재밌는 공룡 그림책")
    assert await _suggested(session, library_a.id, "그림ㅊ") == ["진짜 진짜 재밌는 공룡 그림책"]


async def test_suggest_author_prefix(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 자동완성 / 저자 앞부분"""
    await add_held_book(session, library_a.id, title="데미안", author="헤르만 헤세")
    assert await _suggested(session, library_a.id, "헤르ㅁ") == ["데미안"]


async def test_suggest_title_prefix_first(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 자동완성 / 도서명 앞부분이 먼저"""
    await add_held_book(session, library_a.id, title="우리 동네 공룡")
    await add_held_book(session, library_a.id, title="공룡 백과")
    assert await _suggested(session, library_a.id, "공룡") == ["공룡 백과", "우리 동네 공룡"]


async def test_suggest_same_stage_ganada(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 자동완성 / 같은 단계 안에서는 가나다순"""
    for title in ["공룡 하늘", "공룡 가나다", "공룡 나비"]:
        await add_held_book(session, library_a.id, title=title)
    assert await _suggested(session, library_a.id, "공룡") == [
        "공룡 가나다",
        "공룡 나비",
        "공룡 하늘",
    ]


async def test_suggest_no_typo(session: AsyncSession, library_a: Tenant) -> None:
    """자동완성은 오타 유사를 쓰지 않는다."""
    await add_held_book(session, library_a.id, title="데미안")
    assert await _suggested(session, library_a.id, "데먀") == []


@pytest.mark.parametrize("threshold", [0.8, 0.85, 0.9])
async def test_distance_over_limit_is_not_a_match(
    session: AsyncSession, library_a: Tenant, monkeypatch: pytest.MonkeyPatch, threshold: float
) -> None:
    """편집 거리가 상한을 넘은 값("상한+1")이 문턱과 같아도 맞지 않는다(평가에서 찾은 오류)."""
    monkeypatch.setattr(lookup, "FOUND_THRESHOLD", threshold)
    await add_held_book(session, library_a.id, title="붙여도 붙여도 공룡 스티커왕")
    assert await found_in_text(session, library_a.id, "아무 책이나 추천해 주세요") == []


# --- 판본·묶음 표기 무시 ---


async def test_edition_marker_title(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 판본·묶음 표기 무시 / 판본 표기가 붙은 도서명"""
    title = "진짜 진짜 재밌는 공룡 그림책 (완전판)"
    await add_held_book(session, library_a.id, title=title)
    [found] = await find_books(session, library_a.id, "진짜 진짜 재밌는 공룡 그림책")
    assert found.stage == Stage.TITLE_EXACT
    assert found.candidate.library_book.shown("title") == title  # 보이는 도서명은 그대로


async def test_leading_bracket_marker(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 판본·묶음 표기 무시 / 앞에 붙은 대괄호 표기"""
    await add_held_book(session, library_a.id, title="[예스리커버] 아는 만큼 보인다")
    assert await _suggested(session, library_a.id, "아는 만큼") == ["[예스리커버] 아는 만큼 보인다"]


async def test_bundle_marker(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 판본·묶음 표기 무시 / 묶음 상품 표기"""
    await add_held_book(
        session, library_a.id, title="작고 귀엽고 사라지는 것들 (친필 사인본) + 엽서 3종"
    )
    [found] = await find_books(session, library_a.id, "작고 귀엽고 사라지는 것들")
    assert found.stage == Stage.TITLE_EXACT


async def test_unclosed_parenthesis(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 판본·묶음 표기 무시 / 닫히지 않은 괄호"""
    await add_held_book(
        session, library_a.id, title="EBS 수능특강 사회·문화 (2026년) (2027 수능대비"
    )
    [found] = await find_books(session, library_a.id, "EBS 수능특강 사회·문화")
    assert found.stage == Stage.TITLE_EXACT


async def test_marker_only_title(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 판본·묶음 표기 무시 / 표기만 있는 도서명"""
    await add_held_book(session, library_a.id, title="(주)")
    assert await _found(session, library_a.id, "(주)") == ["(주)"]


async def test_plus_without_spaces(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 판본·묶음 표기 무시 / 공백 없는 더하기"""
    await add_held_book(session, library_a.id, title="C++ 첫걸음")
    assert await _found(session, library_a.id, "C++") == ["C++ 첫걸음"]


async def test_query_with_marker(session: AsyncSession, library_a: Tenant) -> None:
    """질의에 판본 표기를 쳐도 같은 규칙으로 맞는다."""
    await add_held_book(session, library_a.id, title="데미안")
    [found] = await find_books(session, library_a.id, "데미안 (리커버)")
    assert found.stage == Stage.TITLE_EXACT


async def test_title_as_typed_first_among_editions(
    session: AsyncSession, library_a: Tenant
) -> None:
    """판본 표기를 지우면 같아지는 책 중에서는 원래 도서명이 질의와 같은 책이 먼저다."""
    await add_held_book(session, library_a.id, title="공룡 그림책")
    await add_held_book(session, library_a.id, title="공룡 그림책 (완전판)")
    assert await _found(session, library_a.id, "공룡 그림책 (완전판)") == [
        "공룡 그림책 (완전판)",
        "공룡 그림책",
    ]
    assert await _found(session, library_a.id, "공룡 그림책") == [
        "공룡 그림책",
        "공룡 그림책 (완전판)",
    ]


# --- 전각·분해형 글자 (add-book-contributors) ---


async def test_fullwidth_query(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 전각·분해형 글자 / 전각 질의"""
    await add_held_book(session, library_a.id, title="ABC 살인사건", author="애거서 크리스티")
    assert await _found(session, library_a.id, "ＡＢＣ 살인사건") == ["ABC 살인사건"]


async def test_fullwidth_stored_title(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 전각·분해형 글자 / 전각으로 저장된 도서명"""
    await add_held_book(session, library_a.id, title="１９８４", author="조지 오웰")
    assert await _found(session, library_a.id, "1984") == ["１９８４"]


async def test_nfd_stored_title(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-lookup] 전각·분해형 글자 / 분해형으로 저장된 도서명"""
    import unicodedata

    decomposed = unicodedata.normalize("NFD", "데미안")
    await add_held_book(session, library_a.id, title=decomposed, author="헤르만 헤세")
    assert await _suggested(session, library_a.id, "데미ㅇ") == [decomposed]
