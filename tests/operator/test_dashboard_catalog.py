"""[platform/operator-dashboard] 서지 현황."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import Tenant
from tests.helpers import add_book, add_holding, add_library_book, make_isbn
from tests.operator.dashboard_helpers import (
    add_library_vector,
    add_official_vector,
)

STATUSES = {"pending", "enriched", "not_found", "mismatch"}


async def _catalog(client: AsyncClient) -> dict:
    res = await client.get("/operator/catalog")
    assert res.status_code == 200, res.text
    return res.json()


def _row(body: dict, library: Tenant) -> dict:
    return next(row for row in body["libraries"] if row["library_id"] == library.id)


async def test_enrichment_counts(
    operator_client: AsyncClient,
    session: AsyncSession,
    library_a: Tenant,
    library_b: Tenant,
) -> None:
    """[platform/operator-dashboard] 서지 현황 / 채움 상태별 수"""
    await add_library_book(session, library_a.id, make_isbn(1))
    await add_library_book(session, library_a.id, make_isbn(2))
    await add_library_book(session, library_a.id, make_isbn(3), enrichment_status="enriched")
    body = await _catalog(operator_client)
    a, b = _row(body, library_a), _row(body, library_b)
    assert a["library_books"] == 3
    assert set(a["enrichment"]) == STATUSES
    assert (a["enrichment"]["pending"], a["enrichment"]["enriched"]) == (2, 1)
    assert (a["enrichment"]["not_found"], a["enrichment"]["mismatch"]) == (0, 0)
    assert b["library_books"] == 0
    assert b["enrichment"] == dict.fromkeys(STATUSES, 0)


async def test_official_vectors(operator_client: AsyncClient, session: AsyncSession) -> None:
    """[platform/operator-dashboard] 서지 현황 / 공식 서지 벡터"""
    first = await add_book(session, make_isbn(11))
    second = await add_book(session, make_isbn(12))
    await add_book(session, make_isbn(13))
    await add_official_vector(session, first["id"])
    await add_official_vector(session, second["id"], version=1)  # 옛 텍스트 버전
    body = await _catalog(operator_client)
    assert body["official_books"] == 3
    assert body["official_without_vector"] == 2


async def test_other_model_or_kind_counts_as_missing(
    operator_client: AsyncClient, session: AsyncSession
) -> None:
    """[platform/operator-dashboard] 서지 현황 / 공식 서지 벡터 (다른 모델·종류는 없는 것)"""
    book = await add_book(session, make_isbn(14))
    await add_official_vector(session, book["id"], model="other-model")
    await add_official_vector(session, book["id"], kind="title")
    assert (await _catalog(operator_client))["official_without_vector"] == 1


async def test_library_vectors(
    operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 서지 현황 / 기관 도서 벡터"""
    official = await add_book(session, make_isbn(21))
    linked = await add_library_book(session, library_a.id, make_isbn(21), book_id=official["id"])
    with_vector = await add_library_book(session, library_a.id, make_isbn(22))
    without = await add_library_book(session, library_a.id, make_isbn(23))
    for i, book in enumerate((linked, with_vector, without)):
        await add_holding(session, library_a.id, book["id"], f"R-{i}")
    await add_library_vector(session, library_a.id, with_vector["id"])
    assert _row(await _catalog(operator_client), library_a)["without_vector"] == 1


async def test_edited_description_needs_library_vector(
    operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 서지 현황 / 소개를 고친 책"""
    official = await add_book(session, make_isbn(24))
    await add_official_vector(session, official["id"])
    book = await add_library_book(
        session, library_a.id, make_isbn(24), book_id=official["id"], description="고친 소개"
    )
    await add_holding(session, library_a.id, book["id"], "R-1")
    assert _row(await _catalog(operator_client), library_a)["without_vector"] == 1
    await add_library_vector(session, library_a.id, book["id"])
    assert _row(await _catalog(operator_client), library_a)["without_vector"] == 0


async def test_not_recommendable_book_not_counted(
    operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 서지 현황 / 추천 가능하지 않은 책은 세지 않음"""
    book = await add_library_book(session, library_a.id, make_isbn(31))
    await add_holding(session, library_a.id, book["id"], "R-1", status="withdrawn")
    assert _row(await _catalog(operator_client), library_a)["without_vector"] == 0
