"""글자 정규화 규칙. Python과 PostgreSQL이 같은 결과를 내는지 실제 DB에서 본다."""

import re
import unicodedata

import pytest
from sqlalchemy import String, column, func, literal, select, values
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.text import (
    FIRST_TWO_PATTERN,
    SYLLABLE_END_PATTERN,
    clean_spaces,
    compact,
    compact_sql,
    has_loose_jamo,
    jamo,
    jamo_spaced,
    jamo_sql,
    jamo_starts,
    jamo_starts_sql,
    kdc_key,
    korean_order,
    match_key,
    strip_edition,
    with_particle,
)


def nfd(value: str) -> str:
    return unicodedata.normalize("NFD", value)


# 공백 종류(일반, 탭, 줄바꿈, 줄바꿈 없는 공백, 전각, em, 폭 없는 공백, BOM)와 대소문자가 섞인 값
SAMPLES = [
    "공룡 백과",
    "공룡\t백과\n2권",
    "공룡 백과",
    "공룡　백과",
    "공룡 백과",
    "공룡​백과",
    "﻿공룡 백과",
    "Dinosaur ATLAS",
    "  앞뒤  공백  ",
    "100% 즐기는_여행",
    "",
    # 전각, 분해형 한글(NFD)
    "ＡＢＣ１２３ 살인사건",
    "Ｃ＋＋ ｆｉｒｓｔ",
    nfd("공룡 백과"),
    nfd("괜찮아 닭볶음탕") + " ＶＯＬ．２",
    # SQL 문자열에서 이스케이프가 필요한 글자(전각 표가 밀리면 여기서 드러난다)
    "It's ＩＴ＇Ｓ",
    "C:\\책\\ ＼ｎ",
    "100％ 50%",
    "줄바꿈\u00a0없는\u200b공백\ufeff끝",
    "\u3000전각 공백\u3000",
]


@pytest.mark.parametrize("value", SAMPLES)
async def test_compact_same_in_python_and_sql(session: AsyncSession, value: str) -> None:
    """[platform/text-normalization] 코드와 SQL의 일치 / 비교용 키 일치"""
    in_sql = await session.scalar(select(compact_sql(literal(value))))
    assert in_sql == compact(value)


async def test_compact_sql_null(session: AsyncSession) -> None:
    assert await session.scalar(select(compact_sql(literal(None)))) == ""


def test_compact() -> None:
    assert compact("공룡 백과") == "공룡백과"
    assert compact("공룡​ 백 과") == "공룡백과"
    assert compact("Dinosaur ATLAS") == "dinosauratlas"


def test_clean_spaces() -> None:
    assert clean_spaces("  공룡  백과\t2권 ") == "공룡 백과 2권"
    assert clean_spaces("공룡​백과") == "공룡백과"  # 보이지 않는 글자는 공백이 아니라 지운다
    assert clean_spaces("﻿등록번호") == "등록번호"


# 겹받침, 이중 모음, 조합 중인 자모, 된소리, 영문, 숫자, 기호, 공백 종류가 섞인 값
JAMO_SAMPLES = [
    "데미안",
    "괜찮아 닭볶음탕",
    "읽기 싫은 값 없음",
    "데미ㅇ",
    "그림ㅊ",
    "ㅘ ㄳ ㅢ ㄲ",
    "꽃밭에서 뛰어놀자",
    "Dinosaur ATLAS 3권",
    "100% 즐기는_여행",
    "  앞뒤  공백\t2권 ",
    "공룡​백과",
    "",
    # 판본·묶음 표기
    "진짜 진짜 재밌는 공룡 그림책 (완전판)",
    "[예스리커버] 아는 만큼 보인다",
    "작고 귀엽고 사라지는 것들 (친필 사인본) + 엽서 3종",
    "EBS 수능특강 사회·문화 (2026년) (2027 수능대비",
    "어린이과학동아 (격주간) : 21호 (11/1) [2026]",
    "(주)",
    "[ ]",
    "C++ 첫걸음",
    "괄호)만 닫힘",
    # 전각, 분해형 한글(NFD)
    "ＡＢＣ 살인사건",
    "１９８４",
    nfd("데미안"),
    nfd("진짜 진짜 공룡 그림책 (완전판)"),
    "Ｃ＋＋ 첫걸음 （개정판）",
]


@pytest.mark.parametrize("value", JAMO_SAMPLES)
async def test_jamo_same_in_python_and_sql(session: AsyncSession, value: str) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 자모 분해 규칙 일치
    [platform/text-normalization] 코드와 SQL의 일치 / 자모 키 일치"""
    assert await session.scalar(select(jamo_sql(literal(value)))) == jamo(value)
    assert await session.scalar(select(jamo_starts_sql(literal(value)))) == jamo_starts(value)


async def test_jamo_sql_null(session: AsyncSession) -> None:
    assert await session.scalar(select(jamo_sql(literal(None)))) == ""
    assert await session.scalar(select(jamo_starts_sql(literal(None)))) is None


SYLLABLE_SAMPLES = (
    *JAMO_SAMPLES,
    "마법",
    "맛 이야기",
    "7살 첫 수학",
    "의사",
    "닭볶음탕",
    "ㅋㅋ 일기",
)


@pytest.mark.parametrize("value", SYLLABLE_SAMPLES)
async def test_syllable_patterns_same_in_python_and_sql(session: AsyncSession, value: str) -> None:
    """글자 끝과 첫 두 글자의 정규식이 Python과 PostgreSQL에서 같은 결과를 낸다."""
    key = jamo(value)
    first_two = re.match(FIRST_TWO_PATTERN, key)
    in_sql = await session.scalar(select(func.substring(key, FIRST_TWO_PATTERN)))
    assert in_sql == (first_two[0] if first_two else None)
    for size in range(1, min(len(key), 8) + 1):
        pattern = "^" + re.escape(key[:size]) + SYLLABLE_END_PATTERN
        in_sql = await session.scalar(select(literal(key).op("~")(pattern)))
        assert in_sql == bool(re.match(pattern, key))


def test_syllable_end() -> None:
    """자모 키에서 온 글자로 맞았는지 본다."""

    def whole(query: str, value: str) -> bool:
        return bool(re.match(jamo(query) + SYLLABLE_END_PATTERN, jamo(value)))

    assert whole("마", "마법") and whole("마", "마") and whole("7", "7살")
    assert not whole("마", "만복이네") and not whole("막", "마가") and not whole("고", "과학")


def test_first_two_syllables() -> None:
    def first_two(value: str) -> str | None:
        match = re.match(FIRST_TWO_PATTERN, jamo(value))
        return match[0] if match else None

    assert first_two("안녕하세요") == jamo("안녕")
    assert first_two("맛 이야기") == jamo("맛이")
    assert first_two("7살 첫 수학") == jamo("7살")
    assert first_two("왜") is None


def test_has_loose_jamo() -> None:
    assert has_loose_jamo("데ㅁ") and has_loose_jamo("ㅏ")
    assert not has_loose_jamo("데미") and not has_loose_jamo("AI")


def test_jamo_syllables() -> None:
    assert jamo("데미안") == "ㄷㅔㅁㅣㅇㅏㄴ"
    assert jamo("데미 안") == "ㄷㅔㅁㅣㅇㅏㄴ"  # 공백은 지운다
    assert jamo("Dino") == "dino"


def test_jamo_compounds() -> None:
    """겹받침과 이중 모음은 나누고, 된소리는 둔다."""
    assert jamo("닭") == "ㄷㅏㄹㄱ"
    assert jamo("괜") == "ㄱㅗㅐㄴ"
    assert jamo("의") == "ㅇㅡㅣ"
    assert jamo("꽃") == "ㄲㅗㅊ"


def test_jamo_composing_input() -> None:
    """조합 중인 입력은 완성된 도서명의 앞부분이 된다."""
    assert jamo("데미안").startswith(jamo("데미ㅇ"))
    assert jamo("관찰").startswith(jamo("고"))
    assert jamo("관찰").startswith(jamo("ㄱㅘ"))
    assert jamo("ㄳ") == "ㄱㅅ"


def test_jamo_spaced() -> None:
    assert jamo_spaced("  진짜 진짜  그림책 ") == "ㅈㅣㄴㅉㅏ ㅈㅣㄴㅉㅏ ㄱㅡㄹㅣㅁㅊㅐㄱ"
    assert jamo_spaced("Dino ATLAS") == "dino atlas"


def test_jamo_starts() -> None:
    """낱말마다 그 낱말부터 끝까지 이은 키. 첫 값이 `jamo`다."""
    assert jamo_starts("최소한의 한국사") == [jamo("최소한의한국사"), jamo("한국사")]
    assert jamo_starts("  데미안 ") == [jamo("데미안")]
    assert jamo_starts("") == []
    assert jamo_starts("   ") == []


def test_strip_edition() -> None:
    """[catalog/book-lookup] 판본·묶음 표기 무시 (규칙)"""
    assert strip_edition("진짜 진짜 재밌는 공룡 그림책 (완전판)") == "진짜 진짜 재밌는 공룡 그림책"
    assert strip_edition("[예스리커버] 아는 만큼 보인다") == "아는 만큼 보인다"
    assert strip_edition("작고 귀엽고 사라지는 것들 (친필 사인본) + 엽서 3종") == (
        "작고 귀엽고 사라지는 것들"
    )
    assert (
        strip_edition("EBS 수능특강 사회·문화 (2026년) (2027 수능대비") == "EBS 수능특강 사회·문화"
    )
    assert strip_edition("(주)") == "(주)"  # 지워서 비면 원래 도서명
    assert strip_edition("C++ 첫걸음") == "C++ 첫걸음"
    assert strip_edition("  데미안 ") == "데미안"
    assert jamo_starts("최소한의 한국사 (개정판)") == [jamo("최소한의한국사"), jamo("한국사")]


# --- platform/text-normalization ---


def test_clean_spaces_rules() -> None:
    """[platform/text-normalization] 저장용 정규화 / 공백 정리"""
    assert clean_spaces("  공룡  백과\t2권 ") == "공룡 백과 2권"


def test_clean_spaces_nfc() -> None:
    """[platform/text-normalization] 저장용 정규화 / 분해형 한글"""
    decomposed = nfd("김영하")
    assert decomposed != "김영하"
    assert clean_spaces(decomposed) == "김영하"


def test_clean_spaces_keeps_marks() -> None:
    """[platform/text-normalization] 저장용 정규화 / 표기는 그대로"""
    assert clean_spaces("J.K. Rowling") == "J.K. Rowling"
    assert clean_spaces("ＡＢＣ") == "ＡＢＣ"  # 전각은 저장할 때 바꾸지 않는다


def test_compact_spacing_and_case() -> None:
    """[platform/text-normalization] 비교용 정규화 / 띄어쓰기와 대소문자"""
    assert compact("Dinosaur ATLAS") == compact("dinosauratlas")


def test_compact_fullwidth() -> None:
    """[platform/text-normalization] 비교용 정규화 / 전각 글자"""
    assert compact("ＡＢＣ１２３") == compact("abc123") == "abc123"


def test_compact_nfd() -> None:
    """[platform/text-normalization] 비교용 정규화 / 분해형 한글"""
    assert compact(nfd("공룡 백과")) == compact("공룡백과")


def test_compact_keeps_compatibility_jamo() -> None:
    """[platform/text-normalization] 비교용 정규화 / 조합 중인 자모는 그대로"""
    assert compact("데미ㅇ") == "데미ㅇ"
    assert jamo("데미안").startswith(jamo("데미ㅇ"))


def test_match_key_spaced_name() -> None:
    """[platform/text-normalization] 이름 맞춤 키 / 띄어 쓴 이름"""
    assert match_key("김 영 하") == match_key("김영하") == "김영하"


def test_match_key_marks_and_case() -> None:
    """[platform/text-normalization] 이름 맞춤 키 / 마침표와 대소문자"""
    assert match_key("J.K. Rowling") == match_key("j.k.rowling") == "jkrowling"


def test_match_key_series() -> None:
    """[platform/text-normalization] 이름 맞춤 키 / 시리즈명"""
    assert match_key("민음사 세계문학전집") == match_key("민음사  세계문학전집")


def test_match_key_transliteration() -> None:
    """[platform/text-normalization] 이름 맞춤 키 / 음역이 다른 이름"""
    assert match_key("조앤 K. 롤링") != match_key("J.K. 롤링")


def test_match_key_symbols_only() -> None:
    """[platform/text-normalization] 이름 맞춤 키 / 기호뿐인 값"""
    assert match_key("-") == ""
    assert match_key(" · ") == ""


def test_kdc_key_same_value() -> None:
    """[platform/text-normalization] KDC 키 / 표기가 달라도 같은 값"""
    for value in ("813.7", "KDC 813.7", "８１３．７", "813.7-한232ㅊ", " 813.7 "):
        assert kdc_key(value) == "813.7", value


def test_kdc_key_without_fraction() -> None:
    """[platform/text-normalization] KDC 키 / 소수점 없는 값"""
    assert kdc_key("813") == kdc_key("813.") == "813"


def test_kdc_key_unreadable() -> None:
    """[platform/text-normalization] KDC 키 / 읽을 수 없는 값"""
    for value in ("문학", "81", "아 813", "8131", "", None):
        assert kdc_key(value) is None, value


# --- 도서명 정렬 순서 ---


async def _korean_sorted(session: AsyncSession, titles: list[str]) -> list[str]:
    rows = values(column("title", String), name="t").data([(t,) for t in titles])
    query = select(rows.c.title).order_by(korean_order(rows.c.title))
    return list(await session.scalars(query))


async def test_korean_order_ganada(session: AsyncSession) -> None:
    """[platform/text-normalization] 도서명 정렬 순서 / 가나다순"""
    assert await _korean_sorted(session, ["하늘", "가나다", "나비"]) == ["가나다", "나비", "하늘"]


async def test_korean_order_mixed_scripts(session: AsyncSession) -> None:
    """[platform/text-normalization] 도서명 정렬 순서 / 숫자·한글·영문이 섞인 도서명"""
    titles = ["ABC 동화", "하늘", "10대", "가나다"]
    assert await _korean_sorted(session, titles) == ["10대", "가나다", "하늘", "ABC 동화"]


async def test_korean_order_latin_case(session: AsyncSession) -> None:
    """[platform/text-normalization] 도서명 정렬 순서 / 영문 대소문자"""
    assert await _korean_sorted(session, ["Banana", "Apple", "apple"]) == [
        "apple",
        "Apple",
        "Banana",
    ]


async def test_korean_order_digits_as_text(session: AsyncSession) -> None:
    """[platform/text-normalization] 도서명 정렬 순서 / 숫자는 글자 순서"""
    assert await _korean_sorted(session, ["가나다 2", "가나다 10"]) == ["가나다 10", "가나다 2"]


@pytest.mark.parametrize(
    ("word", "pair", "expected"),
    [
        ("큐레이션", "을/를", "큐레이션을"),
        ("구매 요청서", "을/를", "구매 요청서를"),
        ("휴관일", "이/가", "휴관일이"),
        ("구매 요청서", "이/가", "구매 요청서가"),
        ("구매 요청서", "은/는", "구매 요청서는"),
        ("큐레이션", "은/는", "큐레이션은"),
        ("휴관일", "으로/로", "휴관일로"),
        ("기록", "으로/로", "기록으로"),
        ("요청서", "으로/로", "요청서로"),
        ("책", "과/와", "책과"),
        ("회원", "과/와", "회원과"),
        ("도서", "과/와", "도서와"),
    ],
)
def test_with_particle(word: str, pair: str, expected: str) -> None:
    """web-ui "화면에 나오는 서버 문구" - 조사 고르기: 받침에 맞게, 받침 ㄹ에는 "로"."""
    assert with_particle(word, pair) == expected


def test_with_particle_non_hangul_end() -> None:
    """한글 음절이 아닌 끝 글자는 받침 없는 쪽을 쓴다."""
    assert with_particle("ISBN", "을/를") == "ISBN를"
    assert with_particle("", "이/가") == "가"


def test_with_particle_unknown_pair() -> None:
    with pytest.raises(ValueError):
        with_particle("책", "의/에")
