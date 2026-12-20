"""[catalog/holdings-import] 머리글 인식."""

import pytest

from app.library.importing.columns import LABELS, find_header
from app.library.importing.errors import ImportFileError


def test_header_synonyms() -> None:
    """[catalog/holdings-import] 머리글 인식 / 다른 머리글 표기"""
    match = find_header([["자료번호", "도서명", "지은이"]])
    assert match.columns == {"accession_number": 0, "title": 1, "author": 2}


@pytest.mark.parametrize(
    "header", ["ISBN", "isbn", "ISBN(13)", " I S B N ", "\ufeffISBN", "I\u00a0SBN"]
)
def test_header_noise_ignored(header: str) -> None:
    """[catalog/holdings-import] 머리글 인식 (공백·괄호·대소문자)"""
    assert "isbn" in find_header([["등록번호", "서명", "저자", header]]).columns


@pytest.mark.parametrize(("header", "field"), [("서명", "title"), ("ISBN", "isbn")])
def test_title_or_isbn_is_enough(header: str, field: str) -> None:
    """[catalog/registration-candidates] 파일로 후보 더하기 / 서명 열만 있는 파일"""
    assert find_header([["비고", header]]).columns == {field: 1}


def test_first_of_same_columns() -> None:
    """[catalog/holdings-import] 머리글 인식 (같은 열이 둘이면 앞의 것)"""
    assert find_header([["서명", "저자", "지은이"]]).columns["author"] == 1


def test_title_rows_above_header() -> None:
    """[catalog/holdings-import] 머리글 인식 / 머리글 위의 제목 줄"""
    table = [["장서 목록 (2026-11-01)"], [], ["등록번호", "서명", "저자"], ["EM1", "모모", "엔데"]]
    assert find_header(table).row_index == 2


def test_missing_title_and_isbn() -> None:
    """[catalog/registration-candidates] 파일로 후보 더하기 / 서명도 ISBN도 없는 파일"""
    with pytest.raises(ImportFileError) as caught:
        find_header([["등록번호", "저자", "비고"]])
    assert caught.value.extra == {
        "missing": ["도서명", "ISBN"],
        "headers": ["등록번호", "저자", "비고"],
    }


@pytest.mark.parametrize("header", ["대출자", "대출자명", "이용자", "연락처", "회원번호", "비고"])
def test_personal_columns_not_recognized(header: str) -> None:
    """[catalog/holdings-import] 인식하지 못한 열은 저장하지 않음 (개인정보 열은 표준 열이 아님)"""
    match = find_header([["등록번호", "서명", "저자", header]])
    assert 3 not in match.columns.values()


def test_title_label_is_screen_word() -> None:
    """[platform/web-ui] 화면 용어 (파일 열 이름)

    서명 열의 이름은 "도서명"이고, 머리글 "서명"도 인식한다.
    """
    assert LABELS["title"] == "도서명"
    assert find_header([["등록번호", "서명", "저자"]]).columns["title"] == 1
    with pytest.raises(ImportFileError) as caught:
        find_header([["등록번호", "비고", "저자"]])
    assert caught.value.extra["missing"] == ["도서명", "ISBN"]
    assert str(caught.value) == "필수 열을 찾지 못했어요: 도서명, ISBN"
