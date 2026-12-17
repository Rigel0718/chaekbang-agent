"""[catalog/registration-candidates] 이미 있는 책, 권수, 여러 권의 번호."""

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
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
    register,
)
from tests.conftest import Tenant
from tests.helpers import (
    VALID_ISBN,
    VALID_ISBN_2,
    VALID_ISBN_3,
    add_book,
    add_holding,
    add_library_book,
)


@pytest.fixture
def sources():  # noqa: ANN201
    fake = Sources()
    with finder_of(fake.finder()):
        yield fake


async def _count(session: AsyncSession, table: str) -> int:
    return await session.scalar(text(f"SELECT count(*) FROM {table}"))


async def _held(session: AsyncSession, library: Tenant, *numbers: str, **values) -> int:  # noqa: ANN003
    """이 기관이 가진 책. 사본은 등록번호마다 하나다."""
    book = await add_library_book(session, library.id, values.pop("isbn", VALID_ISBN), **values)
    for number in numbers:
        await add_holding(session, library.id, book["id"], number)
    return book["id"]


async def _linked(session: AsyncSession, library: Tenant, *numbers: str) -> int:
    """공식 서지에 연결된 채 가진 책."""
    official = await add_book(session, title="강아지똥", author="권정생")
    return await _held(session, library, *numbers, title="강아지 똥", book_id=official["id"])


async def test_held_isbn(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, sources: Sources
) -> None:
    """이미 있는 책 / 이미 있는 ISBN. 제적한 사본은 지금 권수에서 빠진다"""
    book_id = await _linked(session, library_a, "R1", "R2", "R3")
    await session.execute(
        text("UPDATE holdings SET status = 'withdrawn' WHERE accession_number = 'R3'")
    )
    item = await add(admin_client, isbn=VALID_ISBN)
    assert (item["group"], item["lookup_status"]) == ("ready", "found")
    assert item["held"] == {
        "library_book_id": book_id,
        "title": "강아지똥",
        "author": "권정생",
        "publisher": item["held"]["publisher"],
        "copies": 2,
    }
    assert (await look_up(admin_client))["processed"] == 0
    assert sources.calls == 0


async def test_held_without_official(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, sources: Sources
) -> None:
    """이미 있는 책 / 공식 서지가 없는 책"""
    book_id = await _held(session, library_a, "R1", title="마을 이야기", author="김주민")
    item = await add(admin_client, isbn=VALID_ISBN)
    assert (item["group"], item["title"], item["author"]) == ("ready", "마을 이야기", "김주민")
    assert await register(admin_client) == 1
    copies = await session.scalars(text("SELECT library_book_id FROM holdings"))
    assert set(copies) == {book_id}
    assert (await _count(session, "library_books"), await _count(session, "holdings")) == (1, 2)
    assert sources.calls == 0


async def test_held_file_without_isbn(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, sources: Sources
) -> None:
    """이미 있는 책 / ISBN 없이 도서명과 저자가 같음"""
    await _held(session, library_a, "R1", title="마을 이야기", author="김주민")
    await add_file(admin_client, ["도서명", "저자"], ["마을  이야기", "김주민"], ["새 책", "누구"])
    held, new = (await listed(admin_client))["items"]
    assert (held["group"], held["isbn"], held["held"]["copies"]) == ("ready", VALID_ISBN, 1)
    assert (new["group"], new["held"]) == ("waiting", None)
    assert await register(admin_client) == 1
    assert (await _count(session, "library_books"), await _count(session, "holdings")) == (1, 2)
    assert sources.calls == 0


async def test_held_book_without_isbn(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """이미 있는 책 / ISBN이 없는 기관 도서도 도서명·저자가 같으면 그 책이다"""
    book_id = await _held(session, library_a, "R1", isbn=None, title="마을  문집", author="마을")
    item = await add(admin_client, title="마을 문집", author="마을", copies=2)
    assert (item["group"], item["held"]["library_book_id"]) == ("ready", book_id)
    page = await listed(admin_client)
    assert (page["ready_copies"], page["ready_held_copies"]) == (2, 2)
    assert await register(admin_client) == 2
    assert (await _count(session, "library_books"), await _count(session, "holdings")) == (1, 3)


async def test_two_books_of_same_title(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """이미 있는 책 / 도서명과 저자가 같은 책이 둘"""
    for isbn in (VALID_ISBN, VALID_ISBN_2):
        await _held(session, library_a, isbn=isbn, title="어린 왕자", author="생텍쥐페리")
    item = await add(admin_client, title="어린 왕자", author="생텍쥐페리")
    assert (item["group"], item["held"], item["isbn"]) == ("waiting", None, None)
    # 저자를 적지 않으면 어느 책인지 알 수 없다
    assert (await add(admin_client, title="어린 왕자"))["group"] == "waiting"


async def test_held_isbn_with_other_title(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, sources: Sources
) -> None:
    """이미 있는 책 / ISBN은 같고 도서명이 다름. 확인하면 전처럼 고르게 한다"""
    await _linked(session, library_a, "R1")
    item = await add(admin_client, isbn=VALID_ISBN, title="수학의 정석")
    assert (item["group"], item["held"]) == ("waiting", None)
    await look_up(admin_client)
    item = await get_one(admin_client, item["id"])
    assert "title_mismatch" in item["reasons"] and item["held"] is None


async def test_update_to_held(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, sources: Sources
) -> None:
    """이미 있는 책 / 고쳐서 이미 있는 책이 됨. 다른 책으로 고치면 다시 확인 전이다"""
    await _linked(session, library_a, "R1")
    item = await add(admin_client, isbn=VALID_ISBN_2)
    url = f"{URL}/{item['id']}"
    item = (await admin_client.patch(url, json={"isbn": VALID_ISBN})).json()
    assert (item["group"], item["held"]["copies"]) == ("ready", 1)
    item = (await admin_client.patch(url, json={"isbn": VALID_ISBN_3})).json()
    assert (item["group"], item["held"], item["found"]) == ("waiting", None, None)
    assert sources.calls == 0


async def test_held_by_other_library(
    admin_client: AsyncClient, session: AsyncSession, library_b: Tenant
) -> None:
    """이미 있는 책 / 다른 기관만 가진 책"""
    await _held(session, library_b, "R1", title="마을 이야기", author="김주민")
    by_isbn = await add(admin_client, isbn=VALID_ISBN)
    by_title = await add(admin_client, title="마을 이야기", author="김주민")
    for item in (by_isbn, by_title):
        assert (item["group"], item["held"]) == ("waiting", None)
    # 입력한 정보로 정해도 다른 기관의 책은 보이지 않는다
    res = await admin_client.post(f"{URL}/{by_title['id']}/choice", json={"isbn": None})
    assert res.json()["held"] is None
    assert (await listed(admin_client))["ready_held_copies"] == 0


async def test_register_copies(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, sources: Sources
) -> None:
    """권수 / 이미 있는 책에 여러 권, 권수의 합"""
    book_id = await _linked(session, library_a, "R1", "R2")
    sources.yes24_has(VALID_ISBN_2, title="모모", author="미하엘 엔데 저")
    await add(admin_client, isbn=VALID_ISBN, copies=3, call_number="813")
    await add(admin_client, isbn=VALID_ISBN_2)
    await look_up(admin_client)
    page = await listed(admin_client)
    assert (page["counts"]["ready"], page["ready_copies"], page["ready_held_copies"]) == (2, 4, 3)
    assert await register(admin_client) == 4
    rows = await session.execute(
        text(
            "SELECT accession_number, call_number FROM holdings WHERE library_book_id = :b"
            " ORDER BY accession_number"
        ),
        {"b": book_id},
    )
    assert [r.accession_number for r in rows] == ["R1", "R2", "R3", "R4", "R5"]
    assert await _count(session, "library_books") == 2


async def test_numbers_of_copies(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[catalog/registration-candidates] 등록번호 자동 매김 / 여러 권의 번호"""
    await _linked(session, library_a, "EM00009")
    await add(admin_client, isbn=VALID_ISBN, copies=3)
    await add(admin_client, isbn=VALID_ISBN)
    items = (await listed(admin_client))["items"]
    assert [i["expected_accession_number"] for i in items] == ["EM00010", "EM00013"]
    assert await register(admin_client) == 4
    numbers = await session.scalars(text("SELECT accession_number FROM holdings ORDER BY 1"))
    assert list(numbers) == ["EM00009", "EM00010", "EM00011", "EM00012", "EM00013"]


async def test_copies_with_number(admin_client: AsyncClient, session: AsyncSession) -> None:
    """권수 / 권수와 등록번호를 함께 적음, 권수의 범위"""
    both = {"title": "모모", "copies": 2, "accession_number": "R1"}
    assert (await admin_client.post(URL, json=both)).status_code == 422
    for copies in (0, 100):
        res = await admin_client.post(URL, json={"title": "모모", "copies": copies})
        assert res.status_code == 422
    assert await _count(session, "registration_candidates") == 0

    item = await add(admin_client, title="모모", author="엔데", accession_number="R1")
    url = f"{URL}/{item['id']}"
    assert (await admin_client.patch(url, json={"copies": 2})).status_code == 422
    body = {"isbn": None, "input": {"copies": 2}}
    assert (await admin_client.post(f"{url}/choice", json=body)).status_code == 422
    item = await get_one(admin_client, item["id"])
    assert (item["copies"], item["accession_number"], item["group"]) == (1, "R1", "waiting")
    res = await admin_client.patch(url, json={"copies": 2, "accession_number": None})
    assert (res.json()["copies"], res.json()["accession_number"]) == (2, None)


@pytest.mark.parametrize(("copies", "number"), [(0, None), (100, None), (2, "R1")])
async def test_copies_constraints(
    session: AsyncSession, library_a: Tenant, copies: int, number: str | None
) -> None:
    """[platform/database-schema] 마이그레이션으로 스키마 생성 / 등록 후보의 권수 칸"""
    insert = text(
        "INSERT INTO registration_candidates (library_id, origin, title, copies, accession_number)"
        " VALUES (:l, 'manual', '모모', :c, :n)"
    )
    with pytest.raises(IntegrityError, match="copies"):
        await session.execute(insert, {"l": library_a.id, "c": copies, "n": number})
