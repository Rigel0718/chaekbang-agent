"""[catalog/registration-candidates] 도서 정보 확인: 출처 순서, 제목으로 찾기, 멈춤, 키."""

import asyncio
import logging

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.book_finder import open_book_finder
from app.core.config import Settings
from app.library.services import registration as svc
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
    add_library,
    insert,
    make_isbn,
)
from tests.source_helpers import TEST_D4L_KEY, d4l_book, d4l_error, d4l_ok, kakao_document, kakao_ok
from tests.yes24_helpers import error, item, ok


@pytest.fixture
def sources():  # noqa: ANN201
    fake = Sources()
    with finder_of(fake.finder()):
        yield fake


async def _look_up_one(client: AsyncClient, **values) -> dict:
    created = await add(client, **values)
    await look_up(client)
    return await get_one(client, created["id"])


# --- 도서 정보 확인 ---


async def test_batches(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 도서 정보 확인 / 나눠서 확인, 확인한 후보"""
    isbns = [make_isbn(n) for n in range(12)]
    for isbn in isbns:
        sources.yes24_has(isbn)
    await add_file(admin_client, ["ISBN"], *[[isbn] for isbn in isbns])
    first, second = await look_up(admin_client), await look_up(admin_client)
    assert (first["processed"], first["remaining"]) == (10, 2)
    assert (second["processed"], second["remaining"]) == (2, 0)
    assert sources.yes24.isbns == isbns  # 먼저 더한 것부터

    again = await look_up(admin_client)
    assert (again["processed"], sources.calls) == (0, 12)


async def test_edited_while_looking_up(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, sources: Sources
) -> None:
    """[catalog/registration-candidates] 도서 정보 확인 / 조회 중에 고친 후보"""
    edited = await add(admin_client, isbn=VALID_ISBN)
    touched = await add(admin_client, isbn=VALID_ISBN_2)
    removed = await add(admin_client, isbn=VALID_ISBN_3)
    changes = {
        VALID_ISBN: f"UPDATE registration_candidates SET isbn = '{make_isbn(1)}' WHERE id = :id",
        VALID_ISBN_2: "UPDATE registration_candidates SET call_number = '813' WHERE id = :id",
        VALID_ISBN_3: "DELETE FROM registration_candidates WHERE id = :id",
    }
    ids = {VALID_ISBN: edited["id"], VALID_ISBN_2: touched["id"], VALID_ISBN_3: removed["id"]}

    async def handler(request: httpx.Request) -> httpx.Response:
        isbn = request.url.params["query"]
        await session.execute(text(changes[isbn]), {"id": ids[isbn]})
        await session.commit()
        return ok(item(isbn))

    finder = sources.finder()
    finder.yes24._http = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://yes24.test/v1"
    )
    result = await svc.look_up(session, library_a.id, finder)
    assert (result.processed, result.remaining) == (1, 1)
    first, second = (await listed(admin_client))["items"]
    assert (first["group"], first["found"], first["isbn"]) == ("waiting", None, make_isbn(1))
    # 조회와 상관없는 값만 고쳤으면 결과를 쓴다
    assert (second["found"]["isbn"], second["call_number"]) == (VALID_ISBN_2, "813")


async def test_decided_while_looking_up(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, sources: Sources
) -> None:
    """[catalog/registration-candidates] 도서 정보 확인 / 조회 중에 입력한 정보로 정한 후보"""
    created = await add(admin_client, title="강아지똥", author="권정생", isbn=VALID_ISBN)
    finder = sources.finder()

    async def handler(request: httpx.Request) -> httpx.Response:
        res = await admin_client.post(f"{URL}/{created['id']}/choice", json={"isbn": None})
        assert res.status_code == 200, res.text
        return ok(item(VALID_ISBN))

    finder.yes24._http = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://yes24.test/v1"
    )
    result = await svc.look_up(session, library_a.id, finder)
    assert (result.processed, result.remaining) == (0, 0)
    after = await get_one(admin_client, created["id"])
    assert (after["lookup_status"], after["found"], after["group"]) == ("input_only", None, "ready")


async def test_no_transaction_during_calls(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, sources: Sources
) -> None:
    """[catalog/registration-candidates] 도서 정보 확인 (외부 호출 동안 트랜잭션을 잡지 않는다)"""
    await add(admin_client, isbn=VALID_ISBN)
    await add(admin_client, title="모모")
    open_transactions = []
    finder = sources.finder()
    for client, fake in (
        (finder.yes24, sources.yes24),
        (finder.kakao, sources.kakao),
        (finder.data4library, sources.data4library),
    ):

        def handler(request: httpx.Request, fake=fake) -> httpx.Response:  # noqa: ANN001
            open_transactions.append(session.in_transaction())
            return fake(request)

        client._http = httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url="https://source.test"
        )
    await svc.look_up(session, library_a.id, finder)
    assert open_transactions == [False] * 5


async def test_concurrent(engine) -> None:  # noqa: ANN001
    """[catalog/registration-candidates] 도서 정보 확인 / 동시에 두 번 (연결을 나눠 커밋한다)"""
    sources = Sources()
    isbns = [make_isbn(n) for n in (1, 2, 3)]
    async with AsyncSession(engine) as setup:
        library = await add_library(setup, name="겹침 도서관")
        for isbn in isbns:
            sources.yes24_has(isbn)
            await insert(
                setup, "registration_candidates", library_id=library["id"], origin="file", isbn=isbn
            )
        await setup.commit()
    finder = sources.finder()

    async def run() -> int:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            return (await svc.look_up(session, library["id"], finder)).processed

    try:
        assert sorted(await asyncio.gather(run(), run())) == [0, 3]
        assert sources.yes24.isbns == isbns
    finally:
        async with AsyncSession(engine) as cleanup:
            for table, column in (("registration_candidates", "library_id"), ("libraries", "id")):
                await cleanup.execute(
                    text(f"DELETE FROM {table} WHERE {column} = :id"), {"id": library["id"]}
                )
            await cleanup.commit()


# --- 출처 순서 ---


async def test_yes24_only(admin_client: AsyncClient, session: AsyncSession, sources) -> None:
    """[catalog/registration-candidates] 출처 순서 / YES24에 있는 책"""
    sources.yes24_has(VALID_ISBN)
    sources.kakao_has(VALID_ISBN, publisher="다른 출판사")
    found = (await _look_up_one(admin_client, isbn=VALID_ISBN))["found"]
    assert sources.counts == (1, 0, 0)
    assert (found["source"], found["cover_source"], found["publisher"]) == (
        "yes24",
        "yes24",
        "길벗어린이",
    )
    assert found["cover_url"] and found["description"]
    assert (found["published_date"], found["list_price"]) == ("1996-04-01", 14000)
    assert await session.scalar(text("SELECT count(*) FROM books")) == 0


async def test_kakao_second(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 출처 순서 / YES24에 없는 책"""
    sources.kakao_has(VALID_ISBN)
    found = (await _look_up_one(admin_client, isbn=VALID_ISBN))["found"]
    assert (found["source"], sources.counts) == ("kakao", (1, 1, 0))


async def test_data4library_last(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 출처 순서 / 정보나루에만 있는 책"""
    sources.data4library.responses[VALID_ISBN] = d4l_ok(d4l_book(VALID_ISBN))
    found = (await _look_up_one(admin_client, isbn=VALID_ISBN))["found"]
    assert (found["source"], found["cover_url"], found["cover_source"]) == (
        "data4library",
        None,
        None,
    )
    assert sources.counts == (1, 1, 1)


@pytest.mark.parametrize("case", ["저자 없음", "다른 ISBN"])
async def test_yes24_unusable(admin_client: AsyncClient, sources: Sources, case: str) -> None:
    """[catalog/registration-candidates] 출처 순서 / 저자가 없는 응답, 다른 ISBN의 응답"""
    sources.yes24.responses[VALID_ISBN] = ok(
        item(VALID_ISBN, author="") if case == "저자 없음" else item(VALID_ISBN_2)
    )
    sources.kakao_has(VALID_ISBN)
    found = (await _look_up_one(admin_client, isbn=VALID_ISBN))["found"]
    assert (found["source"], found["isbn"]) == ("kakao", VALID_ISBN)


async def test_nowhere(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 출처 순서 / 세 출처에 모두 없음"""
    result = await _look_up_one(admin_client, isbn=VALID_ISBN, accession_number="R1")
    assert result["group"] == "review"
    assert result["reasons"][0] == "not_found"
    assert sources.counts == (1, 1, 1)


async def test_existing_official(
    admin_client: AsyncClient, session: AsyncSession, sources: Sources
) -> None:
    """[catalog/registration-candidates] 출처 순서 / 이미 있는 공식 서지"""
    await add_book(
        session,
        VALID_ISBN,
        title="모모",
        author="미하엘 엔데 저",
        cover_url="https://image.example/momo",
        external_source="yes24",
    )
    found = (await _look_up_one(admin_client, isbn=VALID_ISBN))["found"]
    assert (found["title"], found["cover_source"], sources.calls) == ("모모", "yes24", 0)


async def test_two_copies(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 출처 순서 / 같은 책 두 권"""
    sources.yes24_has(VALID_ISBN)
    await add_file(admin_client, ["ISBN"], [VALID_ISBN], [VALID_ISBN])
    await look_up(admin_client)
    items = (await listed(admin_client))["items"]
    assert [i["found"]["isbn"] for i in items] == [VALID_ISBN] * 2
    assert sources.counts == (1, 0, 0)


# --- 제목으로 찾기 ---


async def test_single_match(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 제목으로 찾기 / 한 권만 맞음"""
    sources.yes24.responses["아몬드"] = ok(
        item(VALID_ISBN_2, title="아몬드 나무", author="손원평 저"),
        item(VALID_ISBN, title="아몬드 (양장)", author="손원평 저"),
        item(VALID_ISBN_3, title="아몬드", author="다른 사람 저"),
        item("", title="아몬드", author="손원평 저"),
    )
    result = await _look_up_one(admin_client, title="아몬드", author="손원평")
    assert (result["found"]["isbn"], result["isbn"]) == (VALID_ISBN, None)
    assert sources.counts == (1, 0, 0)


async def test_many_editions(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 제목으로 찾기 / 여러 판본"""
    sources.yes24.responses["모모"] = ok(
        *[item(make_isbn(n), title="모모", author="미하엘 엔데 저/한미희 역") for n in range(7)]
    )
    result = await _look_up_one(admin_client, title="모모", author="미하엘 엔데")
    assert (result["group"], len(result["choices"]), result["found"]) == ("review", 5, None)


async def test_corrected_query(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 제목으로 찾기 / 교정된 검색어의 결과"""
    sources.yes24_has(VALID_ISBN, query="모모", title="전혀 다른 책")
    sources.kakao_has(VALID_ISBN_2, query="모모", title="모모")
    result = await _look_up_one(admin_client, title="모모")
    assert (result["found"]["source"], sources.counts) == ("kakao", (1, 1, 0))
    assert sources.kakao.requests[0].url.params["target"] == "title"


async def test_subtitle(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 제목으로 찾기 / 부제가 붙은 제목"""
    title = "사피엔스 유인원에서 사이보그까지"
    sources.yes24_has(VALID_ISBN, query=title, title="사피엔스", author="유발 하라리 저")
    result = await _look_up_one(admin_client, title=title)
    assert (result["found"], [c["title"] for c in result["choices"]]) == (None, ["사피엔스"])
    assert result["reasons"][0] == "several_books"
    assert sources.counts == (1, 0, 0)


async def test_other_author(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 제목으로 찾기 / 저자가 다름"""
    sources.yes24_has(VALID_ISBN, query="모모", title="모모", author="김모모 저")
    sources.kakao.responses["모모"] = kakao_ok(
        kakao_document(VALID_ISBN_2, title="모모", authors=["이모모"])
    )
    result = await _look_up_one(admin_client, title="모모", author="미하엘 엔데")
    assert result["reasons"][0] == "not_found"


# --- 제목이 다른 책 ---


async def test_title_mismatch(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 제목이 다른 책 확인 / 잘못 적은 ISBN"""
    sources.yes24_has(VALID_ISBN, title="코스모스")
    result = await _look_up_one(admin_client, title="아몬드", isbn=VALID_ISBN)
    assert result["reasons"][0] == "title_mismatch"
    assert (result["found"], result["choices"][0]["title"]) == (None, "코스모스")


async def test_title_with_subtitle(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 제목이 다른 책 확인 / 부제만 다름"""
    sources.yes24_has(VALID_ISBN, title="사피엔스")
    result = await _look_up_one(
        admin_client, title="사피엔스: 유인원에서 사이보그까지", isbn=VALID_ISBN
    )
    assert result["found"]["title"] == "사피엔스"


# --- 멈춤과 키 ---


async def test_yes24_rate_limited(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 출처가 멈췄을 때 / YES24 한도 초과"""
    sources.yes24_has(VALID_ISBN)
    sources.yes24.responses[VALID_ISBN_2] = error(429)
    await add_file(admin_client, ["ISBN"], [VALID_ISBN], [VALID_ISBN_2], [VALID_ISBN_3])
    assert await look_up(admin_client) == {
        "processed": 1,
        "remaining": 2,
        "stopped_source": "yes24",
        "stopped_reason": "rate_limited",
    }
    groups = [i["lookup_status"] for i in (await listed(admin_client))["items"]]
    assert groups == ["found", "waiting", "waiting"]
    assert sources.counts == (2, 0, 0)


async def test_data4library_limit_then_retry(admin_client: AsyncClient, sources: Sources) -> None:
    """[catalog/registration-candidates] 출처가 멈췄을 때 / 정보나루 하루 한도, 다시 확인"""
    limited = d4l_error("일일 호출 건수를 초과하였습니다")
    sources.data4library.responses[VALID_ISBN_2] = limited
    sources.data4library.responses[VALID_ISBN_3] = limited
    sources.yes24_has(VALID_ISBN)
    await add_file(admin_client, ["ISBN"], [VALID_ISBN_2], [VALID_ISBN_3], [VALID_ISBN])
    result = await look_up(admin_client)
    assert (result["processed"], result["stopped_source"]) == (3, None)
    items = (await listed(admin_client))["items"]
    assert [i["lookup_status"] for i in items] == ["unavailable", "unavailable", "found"]
    assert len(sources.data4library.requests) == 1

    retried = await admin_client.post(f"{URL}/{items[0]['id']}/retry")
    assert retried.json()["group"] == "waiting"
    assert (await admin_client.post(f"{URL}/{items[2]['id']}/retry")).status_code == 409
    sources.data4library.responses[VALID_ISBN_2] = d4l_ok(d4l_book(VALID_ISBN_2))
    await look_up(admin_client)
    assert (await get_one(admin_client, items[0]["id"]))["lookup_status"] == "found"


async def test_no_keys(admin_client: AsyncClient) -> None:
    """[catalog/registration-candidates] 키가 없을 때 / 카카오 키 없음"""
    values = {"database_url": "postgresql+asyncpg://x", "yes24_api_key": "y"}
    settings = Settings(_env_file=None, **values, kakao_rest_api_key="", library_bigdata_key="d")
    assert open_book_finder(settings) is None
    await add(admin_client, isbn=VALID_ISBN)
    with finder_of(None):
        res = await admin_client.post(f"{URL}/lookup")
    assert res.status_code == 503
    assert res.json()["detail"]
    assert (await listed(admin_client))["counts"]["waiting"] == 1


async def test_finder_opens_with_all_keys() -> None:
    """[catalog/registration-candidates] 키가 없을 때 (세 키가 모두 있으면 조회기를 만든다)"""
    settings = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://x",
        yes24_api_key="y",
        kakao_rest_api_key="k",
        library_bigdata_key="d",
    )
    opened = open_book_finder(settings)
    assert opened is not None
    await opened[1]()


async def test_key_not_logged(
    admin_client: AsyncClient, sources: Sources, caplog: pytest.LogCaptureFixture
) -> None:
    """[catalog/registration-candidates] 키가 없을 때 / 실패한 호출의 로그"""
    sources.data4library.responses[VALID_ISBN] = httpx.ConnectError("boom")
    await add(admin_client, isbn=VALID_ISBN)
    with caplog.at_level(logging.INFO):
        res = await admin_client.post(f"{URL}/lookup")
    assert TEST_D4L_KEY not in res.text + caplog.text
    assert "정보나루 실패" in caplog.text
