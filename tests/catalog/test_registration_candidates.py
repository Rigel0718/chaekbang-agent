"""[catalog/registration-candidates] 후보 모으기, 묶음과 이유, 고치기와 지우기, 고르기, 권한."""

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.catalog.registration_helpers import (
    URL,
    Sources,
    add,
    add_file,
    finder_of,
    get_one,
    listed,
    look_up,
)
from tests.conftest import Tenant
from tests.helpers import (
    VALID_ISBN,
    VALID_ISBN_2,
    VALID_ISBN_3,
    add_book,
    add_holding,
    add_library_book,
    assert_rejected,
    insert,
    make_isbn,
)
from tests.yes24_helpers import error


async def _count(session: AsyncSession, table: str) -> int:
    return await session.scalar(text(f"SELECT count(*) FROM {table}"))


@pytest.fixture
def sources():  # noqa: ANN201
    fake = Sources()
    with finder_of(fake.finder()):
        yield fake


# --- 저장 제약 ---


async def test_accession_unique_per_library(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 등록 후보의 등록번호"""
    row = {"origin": "manual", "title": "모모"}
    table = "registration_candidates"
    await insert(session, table, library_id=library_a.id, accession_number="R1", **row)
    await insert(session, table, library_id=library_b.id, accession_number="R1", **row)
    await insert(session, table, library_id=library_a.id, **row)
    await insert(session, table, library_id=library_a.id, **row)
    await assert_rejected(session, table, library_id=library_a.id, accession_number="R1", **row)


async def test_title_or_isbn_required(session: AsyncSession, library_a: Tenant) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 도서명도 ISBN도 없는 등록 후보"""
    await assert_rejected(
        session, "registration_candidates", library_id=library_a.id, origin="manual", author="엔데"
    )


async def test_description_length(session: AsyncSession, library_a: Tenant) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 등록 후보의 소개 칸"""
    row = {"library_id": library_a.id, "origin": "manual", "title": "모모"}
    table = "registration_candidates"
    for value in (None, "가", "가" * 800):
        await insert(session, table, description=value, **row)
    for value in ("", "가" * 801):
        await assert_rejected(session, table, description=value, **row)


# --- 등록 후보 ---


async def test_title_only(admin_client: AsyncClient, session: AsyncSession, sources) -> None:
    """[catalog/registration-candidates] 등록 후보 / 제목만 있는 한 권"""
    created = await add(admin_client, title=" 모모 ", publisher="")
    assert (created["group"], created["title"], created["publisher"]) == ("waiting", "모모", None)
    assert created["reasons"] == []
    assert await _count(session, "library_books") == await _count(session, "holdings") == 0
    assert sources.calls == 0


@pytest.mark.parametrize(
    "values",
    [{"author": "엔데"}, {"title": " ", "isbn": ""}, {"title": "모모", "isbn": "9780306406158"}],
)
async def test_invalid_single(admin_client: AsyncClient, values: dict) -> None:
    """[catalog/registration-candidates] 등록 후보 / 도서명도 ISBN도 없음, 잘못된 ISBN으로 한 권"""
    assert (await admin_client.post(URL, json=values)).status_code == 422
    assert (await listed(admin_client))["total"] == 0


async def test_not_searchable(admin_client: AsyncClient) -> None:
    """[catalog/registration-candidates] 등록 후보 / 검색에 나오지 않음"""
    await add(admin_client, title="후보에만 있는 책", author="엔데")
    res = await admin_client.get("/catalog/search", params={"q": "후보에만 있는 책"})
    assert res.status_code == 200
    assert res.json() == []


# --- 파일 ---


async def test_file_title_column_only(admin_client: AsyncClient) -> None:
    """[catalog/registration-candidates] 파일로 후보 더하기 / 등록번호와 저자 열이 없는 파일"""
    res = await add_file(admin_client, ["도서명"], ["모모"], ["아몬드"], ["데미안"])
    assert res.status_code == 201
    assert res.json() == {"added": 3, "owned": 0, "duplicated": 0, "unreadable": 0}
    page = await listed(admin_client)
    assert [i["title"] for i in page["items"]] == ["모모", "아몬드", "데미안"]
    assert {i["origin"] for i in page["items"]} == {"file"}
    assert page["counts"] == {"waiting": 3, "ready": 0, "review": 0}


async def test_file_isbn_column_only(admin_client: AsyncClient) -> None:
    """[catalog/registration-candidates] 파일로 후보 더하기 (ISBN 열만, ISBN-10은 13자리로)"""
    res = await add_file(admin_client, ["ISBN"], ["0306406152"], [""], ["잘못된 값"])
    assert res.json() == {"added": 1, "owned": 0, "duplicated": 0, "unreadable": 1}
    assert (await listed(admin_client))["items"][0]["isbn"] == VALID_ISBN


async def test_file_without_title_and_isbn(admin_client: AsyncClient) -> None:
    """[catalog/registration-candidates] 파일로 후보 더하기 / 도서명도 ISBN도 없는 파일"""
    res = await add_file(admin_client, ["등록번호", "저자"], ["R1", "엔데"])
    assert res.status_code == 422
    assert res.json()["missing"] == ["도서명", "ISBN"]
    assert res.json()["headers"] == ["등록번호", "저자"]


async def test_file_with_owned(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """[catalog/registration-candidates] 파일로 후보 더하기 / 이미 소장한 책이 섞인 파일"""
    book = await add_library_book(session, library_a.id)
    for n in range(4):
        await add_holding(session, library_a.id, book["id"], f"R{n}")
    other = await add_library_book(session, library_b.id)
    await add_holding(session, library_b.id, other["id"], "R9")  # 다른 기관의 등록번호는 상관없다
    rows = [[f"R{n}", f"책 {n}"] for n in range(10)]
    res = await add_file(admin_client, ["등록번호", "도서명"], *rows)
    assert res.json() == {"added": 6, "owned": 4, "duplicated": 0, "unreadable": 0}


async def test_same_file_twice(admin_client: AsyncClient) -> None:
    """[catalog/registration-candidates] 파일로 후보 더하기 / 같은 파일을 두 번 올림"""
    rows = (["등록번호", "도서명"], ["R1", "모모"], ["R2", "아몬드"], ["R2", "겹친 줄"])
    assert (await add_file(admin_client, *rows)).json()["duplicated"] == 1
    again = (await add_file(admin_client, *rows)).json()
    assert again == {"added": 0, "owned": 0, "duplicated": 3, "unreadable": 0}
    assert (await listed(admin_client))["total"] == 2


async def test_file_invalid_isbn(admin_client: AsyncClient) -> None:
    """[catalog/registration-candidates] 파일로 후보 더하기 / 잘못된 ISBN이 든 행"""
    await add_file(admin_client, ["도서명", "ISBN"], ["모모", "123"])
    item = (await listed(admin_client))["items"][0]
    assert (item["title"], item["isbn"]) == ("모모", None)


async def test_file_borrower_column(admin_client: AsyncClient, session: AsyncSession) -> None:
    """[catalog/registration-candidates] 파일로 후보 더하기 / 대출자 열이 있는 파일"""
    res = await add_file(admin_client, ["도서명", "대출자"], ["모모", "홍길동"])
    stored = await session.scalar(
        text("SELECT row_to_json(c)::text FROM registration_candidates c")
    )
    assert "홍길동" not in res.text + stored + str(await listed(admin_client))


# --- 묶음과 이유 ---


async def test_missing_accession_is_ready(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 후보 묶음과 이유 / 등록번호가 빈 책
    등록번호 자동 매김 / 적은 번호를 지움"""
    sources.yes24_has(VALID_ISBN)
    candidate = await add(admin_client, isbn=VALID_ISBN)
    await look_up(admin_client)
    item = await get_one(admin_client, candidate["id"])
    assert (item["group"], item["reasons"]) == ("ready", [])
    assert (item["accession_number"], item["expected_accession_number"]) == (None, "B00001")

    url, calls = f"{URL}/{item['id']}", sources.calls
    res = (await admin_client.patch(url, json={"accession_number": "R1"})).json()
    assert (res["accession_number"], res["expected_accession_number"]) == ("R1", None)
    res = (await admin_client.patch(url, json={"accession_number": None})).json()
    assert (res["accession_number"], res["expected_accession_number"]) == (None, "B00001")
    assert (res["group"], sources.calls) == ("ready", calls)


async def test_author_from_found(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 후보 묶음과 이유 / 저자를 찾은 값으로"""
    sources.yes24_has(VALID_ISBN, title="모모")
    candidate = await add(admin_client, title="모모", isbn=VALID_ISBN, accession_number="R1")
    await look_up(admin_client)
    assert (await get_one(admin_client, candidate["id"]))["group"] == "ready"


async def test_two_reasons(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 후보 묶음과 이유 / 이유가 둘"""
    await add(admin_client, title="모모", isbn=VALID_ISBN)
    await look_up(admin_client)
    page = await listed(admin_client, group="review")
    assert page["items"][0]["reasons"] == ["not_found", "no_author"]
    assert (page["total"], page["counts"]) == (1, {"waiting": 0, "ready": 0, "review": 1})
    assert (await listed(admin_client, group="ready"))["items"] == []


async def test_manual_purchase_needs_price(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 후보 묶음과 이유 (한 권으로 더한 매입 후보의 구입가)"""
    sources.yes24_has(VALID_ISBN)
    candidate = await add(
        admin_client,
        isbn=VALID_ISBN,
        accession_number="R1",
        acquisition_type="purchased",
        price=None,
    )
    header = ["등록번호", "ISBN", "수입구분"]
    await add_file(admin_client, header, ["R2", VALID_ISBN, "구입"])
    await look_up(admin_client)
    manual, filed = (await listed(admin_client))["items"]
    assert manual["reasons"] == ["no_price"]
    assert filed["group"] == "ready"
    res = await admin_client.patch(f"{URL}/{candidate['id']}", json={"price": 12000})
    assert res.json()["group"] == "ready"


async def test_accession_taken_by_holding(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, sources: Sources
) -> None:
    """[catalog/registration-candidates] 후보 묶음과 이유 (소장한 사본과 겹친 등록번호)"""
    sources.yes24_has(VALID_ISBN)
    await add(admin_client, isbn=VALID_ISBN, accession_number="R1")
    await look_up(admin_client)
    book = await add_library_book(session, library_a.id, isbn=VALID_ISBN_2)
    await add_holding(session, library_a.id, book["id"], "R1")
    assert (await listed(admin_client))["items"][0]["reasons"] == ["accession_number_taken"]


async def test_donor_hidden(admin_client: AsyncClient, session: AsyncSession) -> None:
    """[catalog/registration-candidates] 후보 묶음과 이유 / 기증처"""
    created = await add(admin_client, title="모모", donor="김기증")
    assert (created["has_donor"], created["acquisition_type"]) == (True, "donated")
    assert "김기증" not in str(created) + str(await listed(admin_client))
    # 보내지 않으면 그대로, null이면 비운다
    url = f"{URL}/{created['id']}"
    assert (await admin_client.patch(url, json={"call_number": "1"})).json()["has_donor"]
    assert not (await admin_client.patch(url, json={"donor": None})).json()["has_donor"]


async def test_paging(admin_client: AsyncClient) -> None:
    """[catalog/registration-candidates] 후보 묶음과 이유 (쪽 나누기)"""
    await add_file(admin_client, ["도서명"], *[[f"책 {n:02}"] for n in range(25)])
    first = (await admin_client.get(URL, params={"group": "waiting"})).json()
    rest = (await admin_client.get(URL, params={"group": "waiting", "offset": 20})).json()
    assert (len(first["items"]), len(rest["items"]), first["total"]) == (20, 5, 25)


# --- 고치기와 지우기 ---


async def test_update_resets_lookup(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 후보 고치기와 지우기 / ISBN을 고침, 청구기호를 고침"""
    sources.yes24_has(VALID_ISBN)
    url = f"{URL}/{(await add(admin_client, isbn=VALID_ISBN))['id']}"
    await look_up(admin_client)
    same = (await admin_client.patch(url, json={"call_number": "813", "isbn": VALID_ISBN})).json()
    assert same["found"]["isbn"] == VALID_ISBN
    changed = (await admin_client.patch(url, json={"isbn": VALID_ISBN_2})).json()
    assert (changed["found"], changed["group"], changed["checked_at"]) == (None, "waiting", None)
    assert changed["call_number"] == "813"


async def test_update_needs_title_or_isbn(admin_client: AsyncClient) -> None:
    """[catalog/registration-candidates] 등록 후보 / 도서명도 ISBN도 없음 (고칠 때)"""
    candidate = await add(admin_client, title="모모")
    res = await admin_client.patch(f"{URL}/{candidate['id']}", json={"title": ""})
    assert res.status_code == 422
    assert (await get_one(admin_client, candidate["id"]))["title"] == "모모"


async def test_duplicate_accession(admin_client: AsyncClient) -> None:
    """[catalog/registration-candidates] 후보 고치기와 지우기 / 겹친 등록번호"""
    await add(admin_client, title="모모", accession_number="R1")
    second = await add(admin_client, title="아몬드", accession_number="R2")
    url = f"{URL}/{second['id']}"
    assert (await admin_client.patch(url, json={"accession_number": "R1"})).status_code == 409
    assert (await get_one(admin_client, second["id"]))["accession_number"] == "R2"
    assert (await admin_client.patch(url, json={"accession_number": "R2"})).status_code == 200
    res = await admin_client.post(URL, json={"title": "데미안", "accession_number": "R1"})
    assert res.status_code == 409


async def test_delete_all(
    admin_client: AsyncClient,
    admin_client_b: AsyncClient,
    session: AsyncSession,
    library_a: Tenant,
) -> None:
    """[catalog/registration-candidates] 후보 고치기와 지우기 / 모두 지우기"""
    book = await add_library_book(session, library_a.id)
    await add_holding(session, library_a.id, book["id"], "H1")
    first = await add(admin_client, title="모모")
    await add(admin_client, title="아몬드")
    await add(admin_client_b, title="데미안")
    assert (await admin_client.delete(f"{URL}/{first['id']}")).status_code == 204
    assert (await listed(admin_client))["total"] == 1
    assert (await admin_client.delete(URL)).status_code == 204
    assert (await listed(admin_client))["total"] == 0
    assert (await listed(admin_client_b))["total"] == 1
    assert await _count(session, "holdings") == 1


# --- 책 고르기 ---


async def _with_editions(client: AsyncClient, sources: Sources, **values) -> dict:
    from tests.yes24_helpers import item, ok

    isbns = [make_isbn(n) for n in (1, 2, 3)]
    sources.yes24.responses["모모"] = ok(*[item(i, title="모모", author="엔데") for i in isbns])
    created = await add(client, title="모모", **values)
    await look_up(client)
    return await get_one(client, created["id"])


async def test_choose_edition(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 책 고르기 / 판본 고르기, 목록에 없는 ISBN"""
    item = await _with_editions(admin_client, sources)
    assert (len(item["choices"]), item["reasons"][0]) == (3, "several_books")
    url, calls = f"{URL}/{item['id']}/choice", sources.calls

    assert (await admin_client.post(url, json={"isbn": VALID_ISBN})).status_code == 422
    assert await get_one(admin_client, item["id"]) == item

    second = item["choices"][1]["isbn"]
    res = (await admin_client.post(url, json={"isbn": second})).json()
    assert (res["found"]["isbn"], res["choices"], res["lookup_status"]) == (second, [], "found")
    assert sources.calls == calls


async def test_input_only(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 책 고르기 / 입력한 정보만 쓰기"""
    candidate = await add(admin_client, title="문집", author="책방", accession_number="R1")
    url = f"{URL}/{candidate['id']}/choice"
    await look_up(admin_client)
    res = (await admin_client.post(url, json={"isbn": None})).json()
    assert (res["group"], res["lookup_status"], res["found"]) == ("ready", "input_only", None)


async def test_input_only_without_author(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 책 고르기 / 저자 없이 입력한 정보만 쓰기"""
    candidate = await add(admin_client, title="문집", accession_number="R1")
    await look_up(admin_client)
    res = await admin_client.post(f"{URL}/{candidate['id']}/choice", json={"isbn": None})
    assert res.status_code == 422
    assert (await get_one(admin_client, candidate["id"]))["reasons"] == ["not_found", "no_author"]


async def test_input_only_with_changes(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 책 고르기 / 빠진 값을 적으면서 고르기"""
    await add(admin_client, title="다른 책", accession_number="TAKEN")
    candidate = await add(admin_client, title="문집")
    await look_up(admin_client)
    url = f"{URL}/{candidate['id']}/choice"
    before = await get_one(admin_client, candidate["id"])
    # 겹친 등록번호면 아무것도 바뀌지 않는다
    taken = {"author": "책방", "accession_number": "TAKEN"}
    res = await admin_client.post(url, json={"isbn": None, "input": taken})
    assert res.status_code == 409
    assert await get_one(admin_client, candidate["id"]) == before

    typed = {"author": "책방", "accession_number": "R1"}
    res = (await admin_client.post(url, json={"isbn": None, "input": typed})).json()
    assert (res["group"], res["lookup_status"]) == ("ready", "input_only")
    assert (res["author"], res["accession_number"]) == ("책방", "R1")


async def test_choose_edition_with_changes(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 책 고르기 / 빠진 값을 적으면서 고르기(판본 고르기)"""
    item = await _with_editions(admin_client, sources)
    picked = item["choices"][0]["isbn"]
    res = await admin_client.post(
        f"{URL}/{item['id']}/choice",
        json={"isbn": picked, "input": {"accession_number": "R9", "isbn": VALID_ISBN}},
    )
    body = res.json()
    assert (body["group"], body["accession_number"]) == ("ready", "R9")
    assert (body["found"]["isbn"], body["isbn"]) == (picked, None)


async def test_input_only_drops_wrong_isbn(
    admin_client: AsyncClient, session: AsyncSession, sources: Sources
) -> None:
    """[catalog/registration-candidates] 책 고르기 / 제목이 다른 책에서 입력한 정보만 쓰기"""
    await add_book(session, VALID_ISBN, title="코스모스", author="칼 세이건")
    candidate = await add(
        admin_client, title="아몬드", author="손원평", isbn=VALID_ISBN, accession_number="R1"
    )
    await look_up(admin_client)
    res = await admin_client.post(f"{URL}/{candidate['id']}/choice", json={"isbn": None})
    assert (res.json()["isbn"], res.json()["group"]) == (None, "ready")
    assert (await admin_client.post(f"{URL}/register")).json() == {"registered": 1}
    row = (await session.execute(text("SELECT title, isbn, book_id FROM library_books"))).one()
    assert tuple(row) == ("아몬드", None, None)


async def test_input_only_before_lookup(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 책 고르기 / 확인 전에 입력한 정보만 쓰기"""
    candidate = await add(admin_client, title="문집", author="책방", isbn=VALID_ISBN)
    sources.yes24.responses[VALID_ISBN] = error(500)
    stopped = await look_up(admin_client)
    assert (stopped["remaining"], stopped["stopped_source"]) == (1, "yes24")
    calls = sources.calls
    res = await admin_client.post(f"{URL}/{candidate['id']}/choice", json={"isbn": None})
    assert (res.json()["group"], res.json()["isbn"]) == ("ready", VALID_ISBN)
    assert (await look_up(admin_client))["processed"] == 0
    assert sources.calls == calls


async def test_input_only_after_found(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 책 고르기 / 이미 찾은 책"""
    sources.yes24_has(VALID_ISBN)
    candidate = await add(admin_client, title="강아지똥", author="권정생", isbn=VALID_ISBN)
    await look_up(admin_client)
    res = await admin_client.post(f"{URL}/{candidate['id']}/choice", json={"isbn": None})
    assert res.status_code == 409
    assert (await get_one(admin_client, candidate["id"]))["found"]["isbn"] == VALID_ISBN


# --- 소개 고치기 ---


async def _found(client: AsyncClient, sources: Sources, **values) -> tuple[str, dict]:
    """정보를 찾은 후보의 주소와 값."""
    sources.yes24_has(VALID_ISBN, **values)
    created = await add(client, isbn=VALID_ISBN)
    await look_up(client)
    return f"{URL}/{created['id']}", await get_one(client, created["id"])


async def test_edit_description(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 소개 고치기 / 소개를 고침, 800자를 넘음"""
    url, before = await _found(admin_client, sources)
    calls = sources.calls
    res = (await admin_client.patch(url, json={"description": " 우리 마을\r\n그림책 "})).json()
    assert res["description"] == "우리 마을\n그림책"
    assert (res["found"], res["group"]) == (before["found"], "ready")

    too_long = await admin_client.patch(url, json={"description": "가" * 801})
    assert too_long.status_code == 422
    assert (await get_one(admin_client, res["id"]))["description"] == "우리 마을\n그림책"
    assert (await admin_client.patch(url, json={"description": "가" * 800})).status_code == 200
    assert sources.calls == calls


async def test_clear_description(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 소개 고치기 / 비우면 찾은 소개로"""
    url, before = await _found(admin_client, sources)
    for value in ("", None, before["found"]["description"]):
        await admin_client.patch(url, json={"description": "고친 소개"})
        res = (await admin_client.patch(url, json={"description": value})).json()
        assert res["description"] is None


async def test_description_of_replaced_book(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 소개 고치기 / 책이 바뀜, 찾기 전에 적은 소개"""
    url, _ = await _found(admin_client, sources)
    await admin_client.patch(url, json={"description": "앞 책을 보고 고친 소개"})
    res = (await admin_client.patch(url, json={"isbn": VALID_ISBN_2})).json()
    assert (res["found"], res["description"]) == (None, None)

    typed = await add(admin_client, title="문집", description="아이들이 쓴 글")
    res = (await admin_client.patch(f"{URL}/{typed['id']}", json={"title": "마을 문집"})).json()
    assert res["description"] == "아이들이 쓴 글"


async def test_description_with_choice(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 소개 고치기 (책 고르기의 input으로)"""
    item = await _with_editions(admin_client, sources)
    picked = item["choices"][1]
    url = f"{URL}/{item['id']}/choice"
    typed = {"isbn": picked["isbn"], "input": {"description": "고친 소개"}}
    res = (await admin_client.post(url, json=typed)).json()
    assert (res["description"], res["found"]) == ("고친 소개", picked)


# --- 기관 분리와 권한 ---


async def test_other_library(
    admin_client: AsyncClient, admin_client_b: AsyncClient, sources: Sources
) -> None:
    """[catalog/registration-candidates] 후보의 기관 분리와 권한 / 다른 기관의 후보"""
    theirs = await add(admin_client_b, title="모모", author="엔데")
    url = f"{URL}/{theirs['id']}"
    assert (await listed(admin_client))["items"] == []
    for call in (
        admin_client.patch(url, json={"title": "바꿈"}),
        admin_client.delete(url),
        admin_client.post(f"{url}/retry"),
        admin_client.post(f"{url}/choice", json={"isbn": None}),
    ):
        assert (await call).status_code == 404
    assert await get_one(admin_client_b, theirs["id"]) == theirs


async def test_found_not_shared_between_libraries(
    admin_client: AsyncClient, admin_client_b: AsyncClient, sources: Sources
) -> None:
    """[catalog/registration-candidates] 후보의 기관 분리와 권한 / 다른 기관이 찾아 둔 정보,
    정보 확인과 등록의 범위"""
    sources.yes24_has(VALID_ISBN)
    sources.yes24_has(VALID_ISBN_3)
    await add(admin_client_b, isbn=VALID_ISBN, accession_number="B1")
    await look_up(admin_client_b)
    waiting = await add(admin_client_b, isbn=VALID_ISBN_3, accession_number="B2")

    await add(admin_client, isbn=VALID_ISBN, accession_number="A1")
    assert await look_up(admin_client) == {
        "processed": 1,
        "remaining": 0,
        "stopped_source": None,
        "stopped_reason": None,
    }
    assert sources.yes24.isbns == [VALID_ISBN, VALID_ISBN]
    assert (await get_one(admin_client_b, waiting["id"]))["group"] == "waiting"

    assert (await admin_client.post(f"{URL}/register")).json() == {"registered": 1}
    assert (await listed(admin_client_b))["counts"] == {"waiting": 1, "ready": 1, "review": 0}


async def test_kiosk_forbidden(kiosk_client: AsyncClient, client: AsyncClient) -> None:
    """[catalog/registration-candidates] 후보의 기관 분리와 권한 / 키오스크 계정"""
    for method, path in (
        ("GET", ""),
        ("POST", ""),
        ("POST", "/file"),
        ("POST", "/lookup"),
        ("POST", "/register"),
        ("DELETE", ""),
        ("PATCH", "/1"),
        ("DELETE", "/1"),
        ("POST", "/1/retry"),
        ("POST", "/1/choice"),
    ):
        assert (await kiosk_client.request(method, URL + path)).status_code == 403
        assert (await client.request(method, URL + path)).status_code == 401
