"""[catalog/holdings-import] 파일의 행 읽기, 입수 구분 인식."""

from app.library.importing.columns import find_header
from app.library.importing.rows import parse_rows

HEADER = ["등록번호", "서명", "저자", "ISBN", "수입구분", "가격", "기증처", "대출상태"]


def _parse(*rows: list):
    table = [HEADER, *rows]
    return parse_rows(table, find_header(table))


def test_title_or_isbn_needed() -> None:
    """[catalog/registration-candidates] 파일로 후보 더하기 (서명과 ISBN이 모두 빈 행만 뺀다)"""
    rows = _parse(["EM1", "", "엔데"], ["EM2", "모모", ""], ["EM3", "", "", "9780306406157"])
    assert "도서명, ISBN" in rows[0].skip_reason
    assert (rows[1].skip_reason, rows[2].skip_reason) == (None, None)


def test_duplicate_accession_skipped() -> None:
    """[catalog/registration-candidates] 파일로 후보 더하기 (파일 안에서 겹친 등록번호)"""
    rows = _parse(["EM1", "모모", "엔데"], ["EM1", "다른 책", "다른 저자"])
    assert rows[0].skip_reason is None
    assert "겹칩니다" in rows[1].skip_reason


def test_blank_lines_ignored() -> None:
    """[catalog/registration-candidates] 파일로 후보 더하기 (빈 행은 없는 것으로 친다)"""
    rows = _parse(["EM1", "모모", "엔데"], ["", None, " "], ["EM2", "모모", "엔데"])
    assert [r.row_no for r in rows] == [2, 4]


def test_too_long_value_skipped() -> None:
    """[catalog/registration-candidates] 파일로 후보 더하기 (저장할 수 없을 만큼 긴 값)"""
    assert "너무 깁니다" in _parse(["E" * 51, "모모", "엔데"])[0].skip_reason


def test_invalid_isbn_keeps_row() -> None:
    """[catalog/holdings-import] ISBN 정규화 / 잘못된 ISBN (행을 버리지 않음)"""
    row = _parse(["EM1", "모모", "엔데", "9780306406158", "", "", "", "수리중"])[0]
    assert row.skip_reason is None
    assert row.isbn is None


def test_status_column_not_read() -> None:
    """[catalog/holdings-import] 사본 값 반영 / 대출 상태 반영 (상태 열은 인식하지 않음)"""
    table = [HEADER, ["EM1", "모모", "엔데", "", "", "", "", "대출중"]]
    header = find_header(table)
    assert HEADER.index("대출상태") not in header.columns.values()
    row = parse_rows(table, header)[0]
    assert not hasattr(row, "status")


def test_no_acquisition_columns_is_unresolved() -> None:
    """[catalog/holdings-import] 입수 구분 인식 / 입수 구분 열이 없는 파일 (행 단계에서는 미정)"""
    table = [["등록번호", "서명", "저자", "가격"], ["EM1", "모모", "엔데", "9000"]]
    row = parse_rows(table, find_header(table))[0]
    assert row.acquisition is None
    assert row.price is None  # 매입이 아니면 가격 열을 쓰지 않는다


def test_donor_means_donated() -> None:
    """[catalog/holdings-import] 입수 구분 인식 (기증처가 있으면 기증)"""
    row = _parse(["EM1", "모모", "엔데", "", "", "", "주민 기증", ""])[0]
    assert (row.acquisition, row.donor) == ("donated", "주민 기증")


def test_purchased_price_used() -> None:
    """[catalog/holdings-import] 입수 구분 인식 (가격은 매입 사본의 구입가로만)"""
    assert _parse(["EM1", "모모", "엔데", "", "구입", "12,000", "", ""])[0].price == 12000
    assert _parse(["EM2", "모모", "엔데", "", "기증", "12,000", "", ""])[0].price is None
