"""[catalog/book-embeddings] 관리자의 벡터 준비: 남은 수, 나눠서 만들기, 중단, 기관 분리."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

import app.library.api.book_embeddings as api
from app.central.embedding import EmbeddingError, EmbeddingFailure
from app.central.official_embeddings import run_official_embedding
from app.core.config import get_settings
from app.library.recommendation.embeddings import run_library_embedding, similar_books
from app.library.services import book_vectors as svc
from app.library.services.book_vectors import VectorBuilder
from app.main import app
from tests.conftest import Tenant
from tests.embedding_helpers import FakeEmbedder
from tests.helpers import add_held_book, add_holding, add_library, add_library_book

URL = "/book-embeddings"


class CheckedEmbedder(FakeEmbedder):
    """설정한 모델 이름의 가짜 인코더. 모델 확인을 세고 실패하게 할 수 있다."""

    def __init__(self, *, check_failure: EmbeddingFailure | None = None, **options) -> None:  # noqa: ANN003
        super().__init__(get_settings().embedding_model, **options)
        self.check_failure = check_failure
        self.checks = 0

    async def check(self) -> None:
        self.checks += 1
        if self.check_failure is not None:
            raise EmbeddingError(self.check_failure, "가짜 실패")

    @property
    def texts(self) -> list[str]:
        return [one for call in self.document_calls for one in call]


@contextmanager
def builder_of(embedder: FakeEmbedder | None) -> Iterator[None]:
    """서버가 이 인코더를 쓰게 한다. None이면 임베딩을 끈 설정과 같다."""
    builder = VectorBuilder(embedder) if embedder is not None else None
    app.dependency_overrides[api.get_vector_builder] = lambda: builder
    try:
        yield
    finally:
        app.dependency_overrides.pop(api.get_vector_builder, None)


async def _remaining(client: AsyncClient) -> int:
    res = await client.get(f"{URL}/status")
    assert res.status_code == 200, res.text
    return res.json()["remaining"]


async def _build(client: AsyncClient) -> tuple[int, int, str | None]:
    res = await client.post(f"{URL}/build")
    assert res.status_code == 200, res.text
    body = res.json()
    return body["built"], body["remaining"], body["stopped_reason"]


async def _books(session: AsyncSession, library_id: int, linked: int, own: int) -> list[int]:
    books = [
        await add_held_book(session, library_id, title=f"연결 {n}", official={"title": f"공식 {n}"})
        for n in range(linked)
    ]
    books += [await add_held_book(session, library_id, title=f"기관 {n}") for n in range(own)]
    return [book["id"] for book in books]


async def _vector_count(session: AsyncSession) -> int:
    return await session.scalar(
        text(
            "SELECT (SELECT count(*) FROM book_embeddings)"
            " + (SELECT count(*) FROM official_book_embeddings)"
        )
    )


# --- 벡터가 없는 책의 수 ---


async def test_both_layers_are_counted(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[catalog/book-embeddings] 벡터가 없는 책의 수 / 두 층을 함께 셈"""
    await _books(session, library_a.id, linked=2, own=1)
    await add_held_book(session, library_a.id, "withdrawn", title="제적된 책")
    embedder = CheckedEmbedder()
    with builder_of(embedder):
        assert await _remaining(admin_client) == 3
    assert (embedder.checks, embedder.texts) == (0, [])


async def test_vector_made_by_other_library(
    admin_client: AsyncClient,
    admin_client_b: AsyncClient,
    session: AsyncSession,
    library_a: Tenant,
    library_b: Tenant,
) -> None:
    """[catalog/book-embeddings] 벡터가 없는 책의 수 / 다른 기관이 만든 공식 서지 벡터,
    소개를 고쳐 등록한 책"""
    theirs = await add_held_book(session, library_b.id, title="모모", official={"title": "모모"})
    with builder_of(CheckedEmbedder()):
        assert await _build(admin_client_b) == (1, 0, None)
    mine = await add_library_book(
        session, library_a.id, theirs["isbn"], book_id=theirs["book_id"], title="모모"
    )
    await add_holding(session, library_a.id, mine["id"], "A-1")
    assert await _remaining(admin_client) == 0

    await session.execute(
        text("UPDATE library_books SET description = '고친 소개' WHERE id = :id"),
        {"id": mine["id"]},
    )
    assert (await _remaining(admin_client), await _remaining(admin_client_b)) == (1, 0)


async def test_admin_only(kiosk_client: AsyncClient, client: AsyncClient) -> None:
    """[catalog/book-embeddings] 벡터가 없는 책의 수 / 키오스크의 요청"""
    with builder_of(CheckedEmbedder()):
        assert (await kiosk_client.get(f"{URL}/status")).status_code == 403
        assert (await kiosk_client.post(f"{URL}/build")).status_code == 403
        assert (await client.post(f"{URL}/build")).status_code == 401


# --- 관리자의 벡터 준비 ---


async def test_build_in_batches(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[catalog/book-embeddings] 관리자의 벡터 준비 / 나눠서 만들기, 만들 책이 없음,
    운영자 적재와 같은 벡터"""
    ids = await _books(session, library_a.id, linked=4, own=3)
    embedder = CheckedEmbedder()
    with builder_of(embedder):
        assert await _build(admin_client) == (5, 2, None)
        assert await _build(admin_client) == (2, 0, None)
        assert [len(call) for call in embedder.document_calls] == [1] * 7  # 한 권씩
        checks = embedder.checks
        assert await _build(admin_client) == (0, 0, None)
        assert (embedder.checks, len(embedder.texts)) == (checks, 7)
    found = await similar_books(
        session, embedder, library_id=library_a.id, query="아무거나", limit=10
    )
    assert {f.library_book.id for f in found} == set(ids)

    again = CheckedEmbedder()
    await run_official_embedding(session, again, full=False)
    await run_library_embedding(session, again, full=False)
    assert again.texts == []


async def test_server_is_down(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[catalog/book-embeddings] 관리자의 벡터 준비 / 임베딩 서버가 꺼져 있음, 다른 모델"""
    await _books(session, library_a.id, linked=1, own=1)
    for embedder, reason in (
        (CheckedEmbedder(check_failure=EmbeddingFailure.UNREACHABLE), "unavailable"),
        (CheckedEmbedder(check_failure=EmbeddingFailure.TIMEOUT), "unavailable"),
        (CheckedEmbedder(check_failure=EmbeddingFailure.MODEL_MISMATCH), "wrong_model"),
        (None, "unavailable"),
    ):
        with builder_of(embedder):
            assert await _build(admin_client) == (0, 2, reason)
        assert embedder is None or embedder.texts == []
    assert await _vector_count(session) == 0


async def test_stops_in_the_middle(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[catalog/book-embeddings] 관리자의 벡터 준비 / 중간에 멈춤"""
    await _books(session, library_a.id, linked=2, own=2)
    embedder = CheckedEmbedder(fail_on=3)
    with builder_of(embedder):
        assert await _build(admin_client) == (2, 2, "unavailable")
        assert await _vector_count(session) == 2
        assert len(embedder.document_calls) == 3  # 실패한 뒤 더 부르지 않는다
        assert await _build(admin_client) == (2, 0, None)
    assert len(embedder.document_calls) == 5


async def test_other_library_is_untouched(
    admin_client: AsyncClient,
    admin_client_b: AsyncClient,
    session: AsyncSession,
    library_a: Tenant,
    library_b: Tenant,
) -> None:
    """[catalog/book-embeddings] 관리자의 벡터 준비 / 다른 기관의 책"""
    await _books(session, library_a.id, linked=0, own=1)
    await _books(session, library_b.id, linked=1, own=1)
    embedder = CheckedEmbedder()
    with builder_of(embedder):
        assert await _build(admin_client) == (1, 0, None)
    assert embedder.texts == ["기관 0"]
    assert await _remaining(admin_client_b) == 2


async def test_no_transaction_while_encoding(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/book-embeddings] 관리자의 벡터 준비 (인코딩하는 동안 트랜잭션을 잡지 않는다)"""
    await _books(session, library_a.id, linked=1, own=1)
    opened = []

    class Watching(CheckedEmbedder):
        async def check(self) -> None:
            opened.append(session.in_transaction())

        async def encode_documents(self, texts) -> list[list[float]]:  # noqa: ANN001
            opened.append(session.in_transaction())
            return await super().encode_documents(texts)

    result = await svc.build_vectors(session, library_a.id, VectorBuilder(Watching()))
    assert (result.built, opened) == (2, [False] * 3)


async def test_concurrent(engine) -> None:  # noqa: ANN001
    """[catalog/book-embeddings] 관리자의 벡터 준비 / 동시에 두 번 (연결을 나눠 커밋한다)"""
    async with AsyncSession(engine) as setup:
        library = await add_library(setup, name="겹침 도서관")
        for n in range(3):
            await add_held_book(setup, library["id"], title=f"책 {n}")
        await setup.commit()
    embedder = CheckedEmbedder()
    builder = VectorBuilder(embedder)

    async def run() -> int:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            return (await svc.build_vectors(session, library["id"], builder)).built

    try:
        assert sorted(await asyncio.gather(run(), run())) == [0, 3]
        assert len(embedder.texts) == 3
    finally:
        async with AsyncSession(engine) as cleanup:
            for table in ("holdings", "library_books"):
                await cleanup.execute(
                    text(f"DELETE FROM {table} WHERE library_id = :id"), {"id": library["id"]}
                )
            await cleanup.execute(
                text("DELETE FROM libraries WHERE id = :id"), {"id": library["id"]}
            )
            await cleanup.commit()


# --- 문서 인코더 ---


def test_builder_is_made_once_and_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """[catalog/book-embeddings] 관리자의 벡터 준비 (인코더 하나를 두고 닫는다)"""
    on = get_settings().model_copy(update={"embedding_query_enabled": True})
    monkeypatch.setattr(api, "get_settings", lambda: on)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    first = api.get_vector_builder(request)
    assert first is not None and api.get_vector_builder(request) is first
    http = request.app.state.vector_http
    assert http.timeout.read == on.embedding_build_timeout_seconds
    asyncio.run(api.close_vector_builder(request.app))
    assert http.is_closed and request.app.state.vector_builder is None

    off = on.model_copy(update={"embedding_query_enabled": False})
    monkeypatch.setattr(api, "get_settings", lambda: off)
    assert api.get_vector_builder(request) is None
