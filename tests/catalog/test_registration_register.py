"""[catalog/registration-candidates] 소장 도서로 등록."""

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.library.recommendation.search import search_collection
from tests.catalog.registration_helpers import (
    URL,
    Sources,
    add,
    add_file,
    finder_of,
    listed,
    look_up,
    register,
)
from tests.conftest import Tenant
from tests.helpers import (
    VALID_ISBN,
    VALID_ISBN_2,
    VALID_ISBN_3,
    add_holding,
    add_library_book,
)
from tests.operator.dashboard_helpers import add_library_vector
from tests.source_helpers import enrich_sources


@pytest.fixture
def sources():  # noqa: ANN201
    fake = Sources()
    with finder_of(fake.finder()):
        yield fake


async def _count(session: AsyncSession, table: str) -> int:
    return await session.scalar(text(f"SELECT count(*) FROM {table}"))


async def _holding(session: AsyncSession, accession: str):  # noqa: ANN202
    result = await session.execute(
        text(
            "SELECT h.*, b.title, b.author, b.isbn, b.book_id, b.enrichment_status, b.kdc"
            " FROM holdings h JOIN library_books b ON b.id = h.library_book_id"
            " WHERE h.accession_number = :a"
        ),
        {"a": accession},
    )
    return result.mappings().one()


async def test_register_ready_only(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, sources: Sources
) -> None:
    """[catalog/registration-candidates] 소장 도서로 등록 / 등록, 공식 서지 연결"""
    sources.yes24_has(VALID_ISBN)
    sources.yes24_has(VALID_ISBN_2, title="모모", author="미하엘 엔데 저")
    header = ["등록번호", "도서명", "저자", "ISBN", "청구기호", "분류기호"]
    await add_file(
        admin_client,
        header,
        ["R1", "강아지 똥", "", VALID_ISBN, "유 813", "813.8"],
        ["R2", "", "", VALID_ISBN_2, "", ""],
        ["", "등록번호 없는 책", "누구", VALID_ISBN_3, "", ""],
    )
    await look_up(admin_client)
    await add(admin_client, title="확인 전")
    calls = sources.calls
    assert await register(admin_client) == 2
    assert sources.calls == calls
    assert (await listed(admin_client))["counts"] == {"waiting": 1, "ready": 0, "review": 1}

    first, second = await _holding(session, "R1"), await _holding(session, "R2")
    assert (first["library_id"], first["status"], first["source"]) == (
        library_a.id,
        "available",
        "imported",
    )
    # 입력한 값을 쓰고 비어 있으면 찾은 값을 쓴다
    assert (first["title"], first["author"]) == ("강아지 똥", "권정생 글/정승각 그림")
    assert (first["call_number"], first["kdc"]) == ("유 813", "813.8")
    assert (second["title"], second["author"]) == ("모모", "미하엘 엔데 저")
    assert first["enrichment_status"] == second["enrichment_status"] == "enriched"

    shown = (await admin_client.get(f"/library-books/{first['library_book_id']}")).json()
    assert shown["cover_url"] and shown["description"]
    assert (shown["external_source"], shown["cover_source"]) == ("yes24", "yes24")
    assert shown["series_name"] == "민들레그림책"
    keys = await session.scalar(
        text("SELECT series_keys FROM books WHERE isbn = :i"), {"i": VALID_ISBN}
    )
    assert keys == ["민들레그림책"]
    assert await _count(session, "book_contributors") > 0

    assert await register(admin_client) == 0  # 다시 눌러도 늘지 않는다


async def test_lookup_only_makes_no_official(
    admin_client: AsyncClient, session: AsyncSession, sources: Sources
) -> None:
    """[catalog/registration-candidates] 소장 도서로 등록 / 확인만 한 책"""
    sources.yes24_has(VALID_ISBN)
    candidate = await add(admin_client, isbn=VALID_ISBN, accession_number="R1")
    await look_up(admin_client)
    await admin_client.delete(f"{URL}/{candidate['id']}")
    assert await _count(session, "books") == 0


async def test_children_book(
    admin_client: AsyncClient, session: AsyncSession, sources: Sources
) -> None:
    """[catalog/registration-candidates] 소장 도서로 등록 / 어린이 책"""
    sources.yes24_has(VALID_ISBN, goodsSortNm="국내도서-어린이")
    sources.yes24_has(VALID_ISBN_2, goodsSortNm="국내도서-소설")
    sources.yes24_has(VALID_ISBN_3, goodsSortNm="국내도서-소설")
    await add(admin_client, isbn=VALID_ISBN, accession_number="R1")
    await add(admin_client, isbn=VALID_ISBN_2, accession_number="R2")
    await add(admin_client, isbn=VALID_ISBN_3, accession_number="R3", separate_mark="아동")
    await look_up(admin_client)
    assert await register(admin_client) == 3
    audiences = {}
    for number in ("R1", "R2", "R3"):
        book_id = (await _holding(session, number))["library_book_id"]
        res = (await admin_client.get(f"/children/books/{book_id}")).json()
        audiences[number] = (res["audience"], res["audience_source"])
    assert audiences == {
        "R1": ("children", "external_category"),
        "R2": ("general", "default"),
        "R3": ("children", "import_label"),
    }


async def test_second_copy(
    admin_client: AsyncClient, session: AsyncSession, sources: Sources
) -> None:
    """[catalog/registration-candidates] 소장 도서로 등록 / 같은 책의 둘째 권"""
    sources.yes24_has(VALID_ISBN)
    for number in ("R1", "R2"):
        await add(admin_client, isbn=VALID_ISBN, accession_number=number)
        await look_up(admin_client)
        assert await register(admin_client) == 1
    assert (await _count(session, "library_books"), await _count(session, "holdings")) == (1, 2)
    assert len(sources.yes24.requests) == 1


async def test_unlinked_book_gets_linked(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, sources: Sources
) -> None:
    """[catalog/registration-candidates] 소장 도서로 등록 / 연결되지 않은 채 소장한 책"""
    sources.yes24_has(VALID_ISBN)
    await add(admin_client, isbn=VALID_ISBN, accession_number="R1")
    book = await add_library_book(session, library_a.id, VALID_ISBN, title="내가 정한 도서명")
    await add_holding(session, library_a.id, book["id"], "R0")
    await look_up(admin_client)
    assert await register(admin_client) == 1
    row = await _holding(session, "R1")
    assert (row["library_book_id"], row["title"]) == (book["id"], "내가 정한 도서명")
    assert row["book_id"] is not None
    assert row["enrichment_status"] == "enriched"
    audience = await session.scalar(text("SELECT audience FROM library_book_audiences"))
    assert audience == "children"


async def test_input_only_book(
    admin_client: AsyncClient, session: AsyncSession, sources: Sources
) -> None:
    """[catalog/registration-candidates] 소장 도서로 등록 / 찾지 못한 책"""
    candidate = await add(admin_client, title="마을 문집", author="마을", accession_number="R1")
    await look_up(admin_client)
    await admin_client.post(f"{URL}/{candidate['id']}/choice", json={"isbn": None})
    assert await register(admin_client) == 1
    row = await _holding(session, "R1")
    assert (row["title"], row["author"], row["book_id"]) == ("마을 문집", "마을", None)
    assert (row["acquisition_type"], row["source"]) == ("unknown", "manual")
    assert await _count(session, "books") == 0


async def test_registered_date(
    admin_client: AsyncClient, session: AsyncSession, sources: Sources
) -> None:
    """[catalog/registration-candidates] 소장 도서로 등록 / 등록일"""
    sources.yes24_has(VALID_ISBN)
    await add(admin_client, isbn=VALID_ISBN, accession_number="R1")
    await session.execute(
        text("UPDATE registration_candidates SET created_at = now() - interval '5 days'")
    )
    await look_up(admin_client)
    assert await register(admin_client) == 1
    today = text(
        "SELECT created_at > now() - interval '1 hour' FROM holdings WHERE accession_number = 'R1'"
    )
    assert await session.scalar(today)


async def _expected(client: AsyncClient) -> list[str | None]:
    return [i["expected_accession_number"] for i in (await listed(client))["items"]]


async def test_numbers_assigned(
    admin_client: AsyncClient,
    session: AsyncSession,
    library_a: Tenant,
    library_b: Tenant,
    sources: Sources,
) -> None:
    """[catalog/registration-candidates] 등록번호 자동 매김 / 빈 등록번호로 등록,
    다른 기관의 번호"""
    for library, numbers in ((library_a, ("EM00009", "EM2")), (library_b, ("ZZ00900",))):
        book = await add_library_book(session, library.id, VALID_ISBN_3)
        for number in numbers:
            await add_holding(session, library.id, book["id"], number)
    for isbn in (VALID_ISBN, VALID_ISBN_2):
        sources.yes24_has(isbn)
        await add(admin_client, isbn=isbn)
    await look_up(admin_client)
    assert await _expected(admin_client) == ["EM00010", "EM00011"]
    assert await register(admin_client) == 2
    assert (await _holding(session, "EM00010"))["isbn"] == VALID_ISBN
    assert (await _holding(session, "EM00011"))["isbn"] == VALID_ISBN_2


async def test_numbers_mixed_with_typed(
    admin_client: AsyncClient, session: AsyncSession, sources: Sources
) -> None:
    """[catalog/registration-candidates] 등록번호 자동 매김 / 적은 번호와 섞임"""
    sources.yes24_has(VALID_ISBN)
    sources.yes24_has(VALID_ISBN_2)
    await add(admin_client, isbn=VALID_ISBN)
    await add(admin_client, isbn=VALID_ISBN_2, accession_number="EM00020")
    await look_up(admin_client)
    assert await _expected(admin_client) == ["EM00021", None]
    assert await register(admin_client) == 2
    assert (await _holding(session, "EM00020"))["isbn"] == VALID_ISBN_2
    assert (await _holding(session, "EM00021"))["isbn"] == VALID_ISBN


async def test_numbers_ready_first(
    admin_client: AsyncClient, session: AsyncSession, sources: Sources
) -> None:
    """[catalog/registration-candidates] 등록번호 자동 매김 / 확인이 필요한 책이 먼저 있음,
    처음 등록하는 기관"""
    sources.yes24_has(VALID_ISBN_2)
    await add(admin_client, title="없는 책", isbn=VALID_ISBN)
    await add(admin_client, isbn=VALID_ISBN_2)
    await look_up(admin_client)
    assert await _expected(admin_client) == ["B00002", "B00001"]
    # 묶음으로 걸러 읽어도 같은 번호다
    review = (await listed(admin_client, group="review"))["items"]
    assert [i["expected_accession_number"] for i in review] == ["B00002"]
    assert await register(admin_client) == 1
    assert (await _holding(session, "B00001"))["isbn"] == VALID_ISBN_2
    assert await _expected(admin_client) == ["B00002"]


async def test_accession_taken_meanwhile(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, sources: Sources
) -> None:
    """[catalog/registration-candidates] 소장 도서로 등록 / 그사이 쓰인 등록번호"""
    sources.yes24_has(VALID_ISBN)
    sources.yes24_has(VALID_ISBN_2)
    await add(admin_client, isbn=VALID_ISBN, accession_number="R1")
    await add(admin_client, isbn=VALID_ISBN_2, accession_number="R2")
    await look_up(admin_client)
    other = await add_library_book(session, library_a.id, VALID_ISBN_3)
    await add_holding(session, library_a.id, other["id"], "R1")
    assert await register(admin_client) == 1
    left = (await listed(admin_client))["items"]
    assert [(i["accession_number"], i["reasons"]) for i in left] == [
        ("R1", ["accession_number_taken"])
    ]


async def test_donated_single(
    admin_client: AsyncClient, session: AsyncSession, sources: Sources
) -> None:
    """[catalog/registration-candidates] 소장 도서로 등록 / 한 권으로 더한 기증 책"""
    sources.yes24_has(VALID_ISBN)
    sources.yes24_has(VALID_ISBN_2)
    await add(admin_client, isbn=VALID_ISBN, accession_number="R1", donor="김기증")
    await add(
        admin_client,
        isbn=VALID_ISBN_2,
        accession_number="R2",
        acquisition_type="purchased",
        price=12000,
    )
    await look_up(admin_client)
    assert await register(admin_client) == 2
    donated, purchased = await _holding(session, "R1"), await _holding(session, "R2")
    assert (donated["acquisition_type"], donated["source"], donated["donor"]) == (
        "donated",
        "manual",
        "김기증",
    )
    assert (purchased["acquisition_type"], purchased["purchase_price"]) == ("purchased", 12000)


# --- 소개 ---


async def _register_one(client: AsyncClient, number: str, **changes) -> None:  # noqa: ANN003
    """ISBN으로 찾은 책 한 권을 값을 고쳐 등록한다."""
    created = await add(client, isbn=VALID_ISBN, accession_number=number)
    await look_up(client)
    if changes:
        res = await client.patch(f"{URL}/{created['id']}", json=changes)
        assert res.status_code == 200, res.text
    assert await register(client) == 1


async def _shown_description(client: AsyncClient) -> str | None:
    return (await client.get("/library-books")).json()["items"][0]["description"]


async def test_edited_description(
    admin_client: AsyncClient,
    admin_client_b: AsyncClient,
    session: AsyncSession,
    library_a: Tenant,
    library_b: Tenant,
    sources: Sources,
) -> None:
    """[catalog/registration-candidates] 소장 도서로 등록 / 고친 소개로 등록,
    고친 소개는 그 기관만"""
    sources.yes24_has(VALID_ISBN)
    await _register_one(admin_client, "R1", description="우주비행사가 나오는 이야기")
    await _register_one(admin_client_b, "R1")
    official = await session.scalar(text("SELECT description FROM books"))
    assert official and "우주비행사" not in official
    assert await _shown_description(admin_client) == "우주비행사가 나오는 이야기"
    assert await _shown_description(admin_client_b) == official
    found = [
        len(await search_collection(session, t.id, ["우주비행사"])) for t in (library_a, library_b)
    ]
    assert found == [1, 0]


async def test_description_of_held_book(
    admin_client: AsyncClient, session: AsyncSession, sources: Sources
) -> None:
    """[catalog/registration-candidates] 소장 도서로 등록 / 이미 소장한 책의 소개,
    소개를 고치지 않은 둘째 권"""
    sources.yes24_has(VALID_ISBN)
    await _register_one(admin_client, "R1", description="첫 소개")
    book = await _holding(session, "R1")
    await add_library_vector(session, book["library_id"], book["library_book_id"])

    await _register_one(admin_client, "R2")
    assert await _shown_description(admin_client) == "첫 소개"
    assert await _count(session, "book_embeddings") == 1

    await _register_one(admin_client, "R3", description="새로 고친 소개")
    assert await _shown_description(admin_client) == "새로 고친 소개"
    assert (await _count(session, "library_books"), await _count(session, "holdings")) == (1, 3)
    assert await _count(session, "book_embeddings") == 0


async def test_long_found_description(
    admin_client: AsyncClient, session: AsyncSession, sources: Sources
) -> None:
    """[catalog/registration-candidates] 소개 고치기 / 찾은 소개가 긺"""
    sources.yes24_has(VALID_ISBN, contentDetail={"bookIntroduction": "가" * 1200})
    await _register_one(admin_client, "R1", call_number="813")
    assert await _shown_description(admin_client) == "가" * 1200
    assert await session.scalar(text("SELECT description FROM library_books")) is None


async def test_description_of_unfound_book(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 소개 고치기 / 찾지 못한 책의 소개"""
    created = await add(admin_client, title="마을 문집", author="마을")
    await look_up(admin_client)
    await admin_client.patch(f"{URL}/{created['id']}", json={"description": "아이들이 쓴 글"})
    await admin_client.post(f"{URL}/{created['id']}/choice", json={"isbn": None})
    assert await register(admin_client) == 1
    assert await _shown_description(admin_client) == "아이들이 쓴 글"


async def test_linked_later(
    admin_client: AsyncClient, session: AsyncSession, sources: Sources
) -> None:
    """[catalog/registration-candidates] 소장 도서로 등록 / 확인하지 못한 책의 나중 연결"""
    created = await add(admin_client, title="강아지똥", author="권정생", isbn=VALID_ISBN)
    await admin_client.post(f"{URL}/{created['id']}/choice", json={"isbn": None})
    assert await register(admin_client) == 1
    row = await _holding(session, "B00001")
    assert (row["isbn"], row["book_id"], row["enrichment_status"]) == (VALID_ISBN, None, "pending")

    await enrich_sources(session)
    assert (await _holding(session, "B00001"))["book_id"] is not None
