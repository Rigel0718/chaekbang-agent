"""[catalog/holdings-import] 파일로 더한 책의 등록: 도서 찾기, 사본 값, 입수 구분, 기관 분리.

후보를 더하고 고치고 확인하는 일은 `test_registration_*.py`가 본다. 여기서는 `import_file`로 파일을
올려 입력한 정보로 등록한 결과만 본다.
"""

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.external.yes24.client import Yes24Client
from tests.catalog.import_helpers import URL, csv_bytes, import_file
from tests.conftest import Tenant
from tests.helpers import (
    VALID_ISBN,
    VALID_ISBN_2,
    add_book,
    add_holding,
    add_library_book,
    fetch,
)

HEADER = ["등록번호", "서명", "저자"]


async def _holding(session: AsyncSession, accession: str):
    result = await session.execute(
        text(
            "SELECT h.*, b.book_id, b.isbn, b.title, b.publisher"
            " FROM holdings h JOIN library_books b ON b.id = h.library_book_id"
            " WHERE h.accession_number = :a"
        ),
        {"a": accession},
    )
    return result.mappings().one()


async def _book_count(session: AsyncSession) -> int:
    return await session.scalar(text("SELECT count(*) FROM library_books"))


# --- 파일 형식 ---


async def test_unsupported_file_response(admin_client: AsyncClient) -> None:
    """[catalog/holdings-import] 파일 형식 / 지원하지 않는 형식 (응답)"""
    files = {"file": ("old.xls", b"\xd0\xcf\x11\xe0" + b"\x00" * 32, "application/vnd.ms-excel")}
    res = await admin_client.post(f"{URL}/file", files=files)
    assert res.status_code == 422
    assert "xlsx나 CSV" in res.json()["detail"]


async def test_cp949_upload(admin_client: AsyncClient) -> None:
    """[catalog/holdings-import] 파일 형식 / CP949 CSV (업로드)"""
    content = csv_bytes(HEADER, ["EM1", "마당을 나온 암탉", "황선미"], encoding="cp949")
    res = await admin_client.post(f"{URL}/file", files={"file": ("a.csv", content, "text/csv")})
    assert res.json()["added"] == 1
    listed = (await admin_client.get(URL)).json()
    assert listed["items"][0]["title"] == "마당을 나온 암탉"


# --- 인식하지 못한 열 ---


async def test_unknown_columns_not_stored(admin_client: AsyncClient, session: AsyncSession) -> None:
    """[catalog/holdings-import] 인식하지 못한 열은 저장하지 않음 / 대출자 열이 있는 파일"""
    header = [*HEADER, "대출자", "연락처"]
    await import_file(admin_client, header, ["EM1", "모모", "엔데", "홍길순", "010-1234-5678"])
    content = csv_bytes(header, ["EM2", "데미안", "헤세", "홍길순", "010-1234-5678"])
    await admin_client.post(f"{URL}/file", files={"file": ("a.csv", content, "text/csv")})
    for table in ("registration_candidates", "holdings", "library_books"):
        dump = await session.scalar(text(f"SELECT json_agg(t)::text FROM {table} t"))
        assert "EM" in dump or "모모" in dump
        assert "홍길순" not in dump and "010-1234-5678" not in dump
        assert "대출자" not in dump


# --- 도서 찾기와 만들기 ---


async def test_existing_book_by_isbn(
    library_b: Tenant, admin_client_b: AsyncClient, session: AsyncSession
) -> None:
    """[catalog/holdings-import] 도서 찾기와 만들기 / ISBN으로 기존 도서 사용"""
    book = await add_library_book(session, library_b.id, title="모모")
    await import_file(
        admin_client_b, [*HEADER, "ISBN"], ["EM1", "모모(개정판)", "엔데", VALID_ISBN]
    )
    row = await _holding(session, "EM1")
    assert row["library_book_id"] == book["id"]
    assert row["title"] == "모모"
    assert await _book_count(session) == 1


async def test_reuse_book_without_isbn(
    library_b: Tenant, admin_client_b: AsyncClient, session: AsyncSession
) -> None:
    """[catalog/holdings-import] 도서 찾기와 만들기 / ISBN 없는 책의 재사용"""
    book = await add_library_book(session, library_b.id, None, title="마을 이야기", author="김주민")
    await import_file(admin_client_b, HEADER, ["EM1", "마을  이야기", "김주민"])
    assert (await _holding(session, "EM1"))["library_book_id"] == book["id"]
    assert await _book_count(session) == 1


async def test_same_title_in_other_library(
    library_a: Tenant, admin_client_b: AsyncClient, session: AsyncSession
) -> None:
    """[catalog/holdings-import] 도서 찾기와 만들기 / 다른 기관의 같은 도서명·저자"""
    theirs = await add_library_book(
        session, library_a.id, None, title="마을 이야기", author="김주민", publisher=None
    )
    await import_file(
        admin_client_b, [*HEADER, "출판사"], ["EM1", "마을 이야기", "김주민", "마을출판"]
    )
    row = await _holding(session, "EM1")
    assert row["library_book_id"] != theirs["id"]
    assert (await fetch(session, "library_books", theirs["id"]))["publisher"] is None


async def test_links_official_book(admin_client_b: AsyncClient, session: AsyncSession) -> None:
    """[catalog/holdings-import] 도서 찾기와 만들기 / 공식 서지가 있는 ISBN"""
    official = await add_book(session, title="공식 도서명", publisher=None)
    await import_file(
        admin_client_b,
        [*HEADER, "ISBN", "출판사"],
        ["EM1", "파일 도서명", "엔데", VALID_ISBN, "비룡소"],
    )
    row = await _holding(session, "EM1")
    assert row["book_id"] == official["id"]
    after = await fetch(session, "books", official["id"])
    assert (after["title"], after["publisher"]) == ("공식 도서명", None)


async def test_apply_without_official_book(
    admin_client_b: AsyncClient, session: AsyncSession
) -> None:
    """[catalog/holdings-import] 도서 찾기와 만들기 / 공식 서지가 없어도 적용"""
    await import_file(admin_client_b, [*HEADER, "ISBN"], ["EM1", "모모", "엔데", VALID_ISBN])
    assert (await _holding(session, "EM1"))["book_id"] is None
    assert await session.scalar(text("SELECT count(*) FROM books")) == 0


async def test_fill_empty_book_fields(
    library_b: Tenant, admin_client_b: AsyncClient, session: AsyncSession
) -> None:
    """[catalog/holdings-import] 도서 찾기와 만들기 / 빈 필드 채우기"""
    await add_library_book(session, library_b.id)
    await add_library_book(session, library_b.id, VALID_ISBN_2, publisher="원래 출판사")
    await import_file(
        admin_client_b,
        [*HEADER, "ISBN", "출판사"],
        ["EM1", "책", "저자", VALID_ISBN, "비룡소"],
        ["EM2", "책", "저자", VALID_ISBN_2, "다른 출판사"],
    )
    assert (await _holding(session, "EM1"))["publisher"] == "비룡소"
    assert (await _holding(session, "EM2"))["publisher"] == "원래 출판사"


async def test_same_new_book_in_one_file(
    admin_client_b: AsyncClient, session: AsyncSession
) -> None:
    """[catalog/holdings-import] 도서 찾기와 만들기 (같은 파일의 복본은 도서 하나)"""
    await import_file(
        admin_client_b,
        [*HEADER, "ISBN"],
        ["EM1", "모모", "엔데", VALID_ISBN],
        ["EM2", "모모", "엔데", VALID_ISBN],
        ["EM3", "마을 이야기", "김주민", ""],
        ["EM4", "마을 이야기", "김주민", ""],
    )
    assert await _book_count(session) == 2


# --- 사본 값 반영 ---


async def test_status_applied(admin_client_b: AsyncClient, session: AsyncSession) -> None:
    """[catalog/holdings-import] 사본 값 반영 / 대출 상태 반영, 알 수 없는 상태 표기
    (상태 열은 안 읽음)"""
    header = [*HEADER, "대출상태"]
    content = csv_bytes(header, ["EM1", "모모", "엔데", "대출중"])
    await admin_client_b.post(f"{URL}/file", files={"file": ("a.csv", content, "text/csv")})
    listed = await admin_client_b.get(URL)
    assert listed.json()["items"] and "대출중" not in listed.text
    assert "status" not in listed.json()["items"][0]
    await admin_client_b.delete(URL)
    await import_file(
        admin_client_b,
        header,
        ["EM1", "모모", "엔데", "대출중"],
        ["EM2", "데미안", "헤세", "제적"],
        ["EM3", "싯다르타", "헤세", "수리중"],
    )
    for number in ("EM1", "EM2", "EM3"):
        assert (await _holding(session, number))["status"] == "available"


async def test_absent_column_keeps_value(
    admin_client_b: AsyncClient, session: AsyncSession
) -> None:
    """[catalog/holdings-import] 사본 값 반영 / 없는 열의 기존 값 유지"""
    await import_file(admin_client_b, [*HEADER, "청구기호"], ["EM1", "모모", "엔데", "853-엔"])
    result = await import_file(admin_client_b, HEADER, ["EM1", "모모(개정판)", "엔데"])
    assert (result["added"], result["owned"]) == (0, 1)
    row = await _holding(session, "EM1")
    assert (row["title"], row["call_number"]) == ("모모", "853-엔")


async def test_withdrawn_accession_is_owned(
    admin_client_b: AsyncClient, session: AsyncSession, library_b: Tenant
) -> None:
    """[catalog/holdings-import] 사본 값 반영 (제적 사본의 등록번호도 이미 있는 사본이다)"""
    book = await add_library_book(session, library_b.id)
    await add_holding(session, library_b.id, book["id"], "EM1", status="withdrawn")
    assert (await import_file(admin_client_b, HEADER, ["EM1", "모모", "엔데"]))["owned"] == 1
    assert (await _holding(session, "EM1"))["status"] == "withdrawn"


async def test_same_accession_other_library(
    admin_client_b: AsyncClient, session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[catalog/holdings-import] 사본 값 반영 (다른 기관의 같은 등록번호는 그대로다)"""
    book = await add_library_book(session, library_a.id, title="다른 기관 책")
    theirs = await add_holding(session, library_a.id, book["id"], "EM1", call_number="A-CALL")
    await import_file(admin_client_b, [*HEADER, "청구기호"], ["EM1", "모모", "엔데", "B-CALL"])
    after = await fetch(session, "holdings", theirs["id"])
    assert (after["call_number"], after["library_id"]) == ("A-CALL", library_a.id)
    query = text("SELECT call_number FROM holdings WHERE library_id = :id")
    assert await session.scalar(query, {"id": library_b.id}) == "B-CALL"


async def test_file_values_applied(admin_client_b: AsyncClient, session: AsyncSession) -> None:
    """[catalog/holdings-import] 사본 값 반영 / 파일 값 반영"""
    await import_file(
        admin_client_b,
        [*HEADER, "청구기호", "자료실"],
        ["EM1", "모모", "엔데", "813.6-ㄱ12", "어린이실"],
    )
    row = await _holding(session, "EM1")
    assert (row["call_number"], row["shelf_location"], row["source"]) == (
        "813.6-ㄱ12",
        "어린이실",
        "imported",
    )


async def test_other_holdings_untouched(admin_client_b: AsyncClient, session: AsyncSession) -> None:
    """[catalog/holdings-import] 사본 값 반영 / 파일에 없는 사본은 그대로"""
    await import_file(admin_client_b, HEADER, *[[f"OLD{n}", f"책 {n}", "저자"] for n in range(10)])
    query = text(
        "SELECT accession_number, status, updated_at FROM holdings"
        " WHERE accession_number LIKE 'OLD%' ORDER BY 1"
    )
    before = (await session.execute(query)).all()
    await import_file(
        admin_client_b, HEADER, ["NEW1", "새 책", "저자"], ["NEW2", "새 책 2", "저자"]
    )
    assert (await session.execute(query)).all() == before
    assert await session.scalar(text("SELECT count(*) FROM holdings")) == 12


# --- 입수 구분 인식 ---


async def test_no_acquisition_column_is_unknown(
    admin_client_b: AsyncClient, session: AsyncSession
) -> None:
    """[catalog/holdings-import] 입수 구분 인식 / 입수 구분 열이 없는 파일"""
    await import_file(admin_client_b, [*HEADER, "가격"], ["EM1", "모모", "엔데", "9000"])
    row = await _holding(session, "EM1")
    assert (row["acquisition_type"], row["purchase_price"]) == ("unknown", None)


async def test_donated_without_donor(admin_client_b: AsyncClient, session: AsyncSession) -> None:
    """[catalog/holdings-import] 입수 구분 인식 / 기증처 없는 기증 사본"""
    await import_file(admin_client_b, [*HEADER, "수입구분"], ["EM1", "모모", "엔데", "기증"])
    assert (await _holding(session, "EM1"))["acquisition_type"] == "donated"


async def test_purchased_without_isbn(admin_client_b: AsyncClient, session: AsyncSession) -> None:
    """[catalog/holdings-import] 입수 구분 인식 / ISBN 없는 매입 사본"""
    await import_file(
        admin_client_b, [*HEADER, "수입구분", "가격"], ["EM1", "모모", "엔데", "구입", "9,000"]
    )
    row = await _holding(session, "EM1")
    assert (row["acquisition_type"], row["purchase_price"]) == ("purchased", 9000)
    listed = (await admin_client_b.get("/holdings", params={"incomplete": "true"})).json()
    assert listed["items"][0]["missing_fields"] == ["isbn"]


async def test_purchased_without_price(admin_client_b: AsyncClient, session: AsyncSession) -> None:
    """[catalog/holdings-import] 입수 구분 인식 / 가격 없는 매입 사본"""
    await import_file(
        admin_client_b,
        [*HEADER, "ISBN", "수입구분"],
        ["EM1", "모모", "엔데", VALID_ISBN, "구입"],
    )
    row = await _holding(session, "EM1")
    assert (row["acquisition_type"], row["purchase_price"]) == ("purchased", None)


# --- 외부 API ---


async def test_register_never_calls_external_api(
    admin_client_b: AsyncClient, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """[catalog/registration-candidates] 소장 도서로 등록

    (입력한 정보로 등록하면 외부 API를 부르지 않고 공식 서지가 없는 ISBN은 처리 대기로 남는다)"""

    async def fail(*args, **kwargs):
        raise AssertionError("등록이 외부 API를 호출했다")

    monkeypatch.setattr(Yes24Client, "get", fail)
    await import_file(admin_client_b, [*HEADER, "ISBN"], ["EM1", "모모", "엔데", VALID_ISBN])
    status = await session.scalar(text("SELECT enrichment_status FROM library_books"))
    assert status == "pending"
