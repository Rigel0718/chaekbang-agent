"""[catalog/holdings-import] 적용: 행 분류, 도서·사본 등록, 입수 구분, 어린이 분류."""

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.external.yes24.client import Yes24Client
from tests.catalog.import_helpers import import_file, upload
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


# --- 미리 보기와 적용 ---


async def test_apply(admin_client_b: AsyncClient, session: AsyncSession, library_b: Tenant) -> None:
    """[catalog/holdings-import] 미리 보기와 적용 / 적용"""
    applied = await import_file(
        admin_client_b,
        [*HEADER, "ISBN", "청구기호", "자료실"],
        ["EM1", "모모", "미하엘 엔데", VALID_ISBN, "853-엔222ㅁ", "일반 자료실"],
    )
    assert applied["status"] == "applied"
    row = await _holding(session, "EM1")
    assert row["library_id"] == library_b.id
    assert (row["isbn"], row["title"]) == (VALID_ISBN, "모모")
    assert (row["call_number"], row["shelf_location"]) == ("853-엔222ㅁ", "일반 자료실")
    assert (row["status"], row["source"]) == ("available", "imported")
    assert row["last_synced_at"] is not None


async def test_apply_twice(admin_client_b: AsyncClient, session: AsyncSession) -> None:
    """[catalog/holdings-import] 미리 보기와 적용 / 두 번 적용"""
    applied = await import_file(admin_client_b, HEADER, ["EM1", "모모", "엔데"])
    res = await admin_client_b.post(f"/holding-imports/{applied['id']}/apply")
    assert res.status_code == 409
    assert await session.scalar(text("SELECT count(*) FROM holdings")) == 1


async def _rows_of(client: AsyncClient, import_id: int) -> dict[str, dict]:
    res = await client.get(f"/holding-imports/{import_id}/rows", params={"limit": 100})
    return {row["accession_number"]: row for row in res.json()["items"]}


async def test_registered_after_preview(
    admin_client_b: AsyncClient, session: AsyncSession, library_b: Tenant
) -> None:
    """[catalog/holdings-import] 미리 보기와 적용 / 미리 보기 뒤에 먼저 등록된 등록번호"""
    preview = (
        await upload(admin_client_b, [*HEADER, "청구기호"], ["EM5", "모모", "엔데", "FILE"])
    ).json()
    assert preview["summary"]["create"] == 1
    book = await add_library_book(session, library_b.id, title="모모")
    await add_holding(session, library_b.id, book["id"], "EM5", call_number="MANUAL")

    res = await admin_client_b.post(f"/holding-imports/{preview['id']}/apply")
    assert res.status_code == 200, res.text
    assert (res.json()["summary"]["create"], res.json()["summary"]["existing"]) == (0, 1)
    assert (await _rows_of(admin_client_b, preview["id"]))["EM5"]["outcome"] == "existing"
    count = await session.scalar(
        text("SELECT count(*) FROM holdings WHERE accession_number = 'EM5'")
    )
    assert count == 1
    assert (await _holding(session, "EM5"))["call_number"] == "MANUAL"


async def test_other_holdings_untouched(admin_client_b: AsyncClient, session: AsyncSession) -> None:
    """[catalog/holdings-import] 미리 보기와 적용 / 파일에 없는 사본은 그대로"""
    await import_file(admin_client_b, HEADER, *[[f"OLD{n}", f"책 {n}", "저자"] for n in range(10)])
    query = text(
        "SELECT accession_number, status, updated_at FROM holdings"
        " WHERE accession_number LIKE 'OLD%' ORDER BY 1"
    )
    before = (await session.execute(query)).all()
    applied = await import_file(
        admin_client_b, HEADER, ["NEW1", "새 책", "저자"], ["NEW2", "새 책 2", "저자"]
    )
    assert "missing_count" not in applied["summary"]
    assert (await session.execute(query)).all() == before
    assert await session.scalar(text("SELECT count(*) FROM holdings")) == 12


async def test_confirm_withdraw_ignored(admin_client_b: AsyncClient, session: AsyncSession) -> None:
    """[catalog/holdings-import] 미리 보기와 적용 / 대량 제적 확인 매개변수 없음"""
    await import_file(admin_client_b, HEADER, *[[f"OLD{n}", f"책 {n}", "저자"] for n in range(4)])
    preview = (await upload(admin_client_b, HEADER, ["NEW1", "새 책", "저자"])).json()
    res = await admin_client_b.post(
        f"/holding-imports/{preview['id']}/apply", params={"confirm_withdraw": "true"}
    )
    assert res.status_code == 200, res.text
    assert res.json()["summary"]["create"] == 1
    withdrawn = await session.scalar(
        text("SELECT count(*) FROM holdings WHERE status = 'withdrawn'")
    )
    assert withdrawn == 0


# --- 행 분류 ---


async def test_existing_accession(admin_client_b: AsyncClient, session: AsyncSession) -> None:
    """[catalog/holdings-import] 행 분류 / 이미 등록된 등록번호"""
    header = [*HEADER, "ISBN", "청구기호"]
    await import_file(admin_client_b, header, ["EM1", "모모", "엔데", VALID_ISBN, "A"])
    before = await _holding(session, "EM1")
    applied = await import_file(
        admin_client_b,
        header,
        ["EM1", "모모(개정판)", "엔데", "123", "B"],  # 잘못된 ISBN이어도 표기 없음
        ["EM9", "새 책", "저자", "", "C"],
    )
    summary = applied["summary"]
    assert (summary["create"], summary["existing"], summary["skipped"]) == (1, 1, 0)
    assert summary["flags"] == {}
    rows = await _rows_of(admin_client_b, applied["id"])
    assert (rows["EM1"]["outcome"], rows["EM1"]["flags"]) == ("existing", [])
    assert rows["EM9"]["outcome"] == "create"
    after = await _holding(session, "EM1")
    assert (after["title"], after["call_number"]) == ("모모", "A")
    assert after["last_synced_at"] == before["last_synced_at"]
    assert (await _holding(session, "EM9"))["call_number"] == "C"


async def test_withdrawn_accession_is_existing(
    admin_client_b: AsyncClient, session: AsyncSession, library_b: Tenant
) -> None:
    """[catalog/holdings-import] 행 분류 / 제적 사본의 등록번호"""
    book = await add_library_book(session, library_b.id)
    await add_holding(session, library_b.id, book["id"], "EM1", status="withdrawn")
    applied = await import_file(admin_client_b, HEADER, ["EM1", "모모", "엔데"])
    assert (applied["summary"]["existing"], applied["summary"]["create"]) == (1, 0)
    assert (await _holding(session, "EM1"))["status"] == "withdrawn"


async def test_same_accession_other_library(
    admin_client_b: AsyncClient, session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[catalog/holdings-import] 행 분류 / 다른 기관의 같은 등록번호"""
    book = await add_library_book(session, library_a.id, title="다른 기관 책")
    theirs = await add_holding(session, library_a.id, book["id"], "EM1", call_number="A-CALL")
    res = await upload(admin_client_b, [*HEADER, "청구기호"], ["EM1", "모모", "엔데", "B-CALL"])
    assert (res.json()["summary"]["create"], res.json()["summary"]["existing"]) == (1, 0)
    await admin_client_b.post(f"/holding-imports/{res.json()['id']}/apply")
    after = await fetch(session, "holdings", theirs["id"])
    assert (after["call_number"], after["library_id"]) == ("A-CALL", library_a.id)
    mine = await session.scalar(
        text(
            "SELECT call_number FROM holdings WHERE accession_number = 'EM1' AND library_id = :id"
        ),
        {"id": library_b.id},
    )
    assert mine == "B-CALL"


# --- 인식하지 못한 열 ---


async def test_unknown_columns_not_stored(
    admin_client_b: AsyncClient, session: AsyncSession
) -> None:
    """[catalog/holdings-import] 인식하지 못한 열은 저장하지 않음 / 대출자 열이 있는 파일"""
    await import_file(
        admin_client_b,
        [*HEADER, "대출자", "연락처"],
        ["EM1", "모모", "엔데", "홍길순", "010-1234-5678"],
    )
    for table in ("holding_imports", "holdings", "library_books"):
        dump = await session.scalar(text(f"SELECT json_agg(t)::text FROM {table} t"))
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
    """[catalog/holdings-import] 도서 찾기와 만들기 / 다른 기관의 같은 서명·저자"""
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
    official = await add_book(session, title="공식 서명", publisher=None)
    await import_file(
        admin_client_b,
        [*HEADER, "ISBN", "출판사"],
        ["EM1", "파일 서명", "엔데", VALID_ISBN, "비룡소"],
    )
    row = await _holding(session, "EM1")
    assert row["book_id"] == official["id"]
    after = await fetch(session, "books", official["id"])
    assert (after["title"], after["publisher"]) == ("공식 서명", None)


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
    """[catalog/holdings-import] 사본 값 반영 / 대출 상태 반영 (상태 열은 안 읽음)"""
    applied = await import_file(
        admin_client_b,
        [*HEADER, "대출상태"],
        ["EM1", "모모", "엔데", "대출중"],
        ["EM2", "데미안", "헤세", "제적"],
    )
    assert (await _holding(session, "EM1"))["status"] == "available"
    assert (await _holding(session, "EM2"))["status"] == "available"
    assert "status" not in applied["column_mapping"]
    rows = await _rows_of(admin_client_b, applied["id"])
    assert rows["EM1"]["status"] is None and rows["EM2"]["status"] is None
    stored = await session.scalar(
        text("SELECT rows::text FROM holding_imports WHERE id = :id"), {"id": applied["id"]}
    )
    assert "대출중" not in stored


async def test_absent_column_keeps_value(
    admin_client_b: AsyncClient, session: AsyncSession
) -> None:
    """[catalog/holdings-import] 사본 값 반영 / 없는 열의 기존 값 유지 (이미 등록된 등록번호)"""
    await import_file(admin_client_b, [*HEADER, "청구기호"], ["EM1", "모모", "엔데", "853-엔"])
    first = await _holding(session, "EM1")
    applied = await import_file(admin_client_b, HEADER, ["EM1", "모모", "엔데"])
    assert applied["summary"]["existing"] == 1
    second = await _holding(session, "EM1")
    assert second["call_number"] == "853-엔"
    assert second["last_synced_at"] == first["last_synced_at"]


async def test_unknown_status_keeps_state(admin_client_b: AsyncClient) -> None:
    """[catalog/holdings-import] 사본 값 반영 / 알 수 없는 상태 표기"""
    res = await upload(admin_client_b, [*HEADER, "대출상태"], ["EM1", "모모", "엔데", "수리중"])
    summary = res.json()["summary"]
    assert summary["create"] == 1
    assert summary["flags"] == {}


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
    applied = await import_file(
        admin_client_b, [*HEADER, "수입구분"], ["EM1", "모모", "엔데", "기증"]
    )
    assert (await _holding(session, "EM1"))["acquisition_type"] == "donated"
    assert applied["summary"]["flags"] == {}


async def test_purchased_without_isbn(admin_client_b: AsyncClient, session: AsyncSession) -> None:
    """[catalog/holdings-import] 입수 구분 인식 / ISBN 없는 매입 사본"""
    applied = await import_file(
        admin_client_b, [*HEADER, "수입구분", "가격"], ["EM1", "모모", "엔데", "구입", "9,000"]
    )
    row = await _holding(session, "EM1")
    assert (row["acquisition_type"], row["purchase_price"]) == ("purchased", 9000)
    assert applied["summary"]["flags"] == {"purchased_without_isbn": 1}
    listed = (await admin_client_b.get("/holdings", params={"incomplete": "true"})).json()
    assert listed["items"][0]["missing_fields"] == ["isbn"]


async def test_purchased_without_price(admin_client_b: AsyncClient, session: AsyncSession) -> None:
    """[catalog/holdings-import] 입수 구분 인식 / 가격 없는 매입 사본"""
    applied = await import_file(
        admin_client_b,
        [*HEADER, "ISBN", "수입구분"],
        ["EM1", "모모", "엔데", VALID_ISBN, "구입"],
    )
    row = await _holding(session, "EM1")
    assert (row["acquisition_type"], row["purchase_price"]) == ("purchased", None)
    assert applied["summary"]["flags"] == {"purchased_without_price": 1}


# --- 어린이 도서 분류 ---


async def test_import_never_calls_external_api(
    admin_client_b: AsyncClient, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """[catalog/book-enrichment] 가져오기와 분리 / 가져오기로 만든 도서"""

    async def fail(*args, **kwargs):
        raise AssertionError("가져오기가 외부 API를 호출했다")

    monkeypatch.setattr(Yes24Client, "get", fail)
    await import_file(admin_client_b, [*HEADER, "ISBN"], ["EM1", "모모", "엔데", VALID_ISBN])
    status = await session.scalar(text("SELECT enrichment_status FROM library_books"))
    assert status == "pending"
