"""제품 경로 결과의 판본 합치기: 비슷한 책, 최근 기록, 주제로 찾기.

[catalog/related-recommendation] 제품 경로 결과의 판본 합치기, 비슷한 책 API
[catalog/topic-recommendation] 제품 경로의 주제로 찾기

가짜 인코더로 적재한다. 비슷한 책은 저장된 벡터만 쓰고, 주제로 찾기는 가짜 질의 인코더를 쓴다.
"""

from dataclasses import replace

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.official_embeddings import run_official_embedding
from app.core.config import get_settings
from app.library import hooks
from app.library.recommendation.embeddings import run_library_embedding
from app.library.recommendation.related import SimilarSettings, find_from_history, find_similar
from app.library.recommendation.search import search_collection
from app.library.recommendation.topic import TopicSettings, find_by_topic, keyword_ranking
from app.library.services.related import related_for_session, similar_for_book
from app.library.services.topic import search_by_topic
from tests.conftest import Tenant
from tests.embedding_helpers import FakeEmbedder, toward, unit
from tests.helpers import add_held_book
from tests.library.test_related_books import load_product
from tests.library.test_related_recommendation import unlinked

HAN = "한강 지음"
# 벡터 이웃 순서: 일번 .95, 이번 .9, 삼번 .85, 리커버 .8, 사번 .75, 오번 .7, 육번 .65.
# `리커버`를 앞에 두어 `이번책 (리커버)`가 `이번`보다 `리커버` 벡터를 먼저 받는다.
COSINES = {
    "리커버": 0.8,
    "일번": 0.95,
    "이번": 0.9,
    "삼번": 0.85,
    "사번": 0.75,
    "오번": 0.7,
    "육번": 0.65,
}


@pytest.fixture
def no_scopes(monkeypatch: pytest.MonkeyPatch) -> list:
    """등록된 범위 제공자를 비운다(어린이 기능의 범위가 결과를 좁히지 않게)."""
    scopes: list = []
    monkeypatch.setattr(hooks, "_related_scopes", scopes)
    return scopes


def _ids(items) -> list[int]:
    return [item.candidate.library_book.id for item in items]


async def _neighbors(session: AsyncSession, library_id: int) -> dict[str, int]:
    """기준 책과 벡터 이웃 일곱. `이번책`과 `이번책 (리커버)`는 같은 책의 두 판본이다."""
    ids = {"base": await unlinked(session, library_id, "기준")}
    for word in ("일번", "삼번", "사번", "오번", "육번"):
        ids[word] = await unlinked(session, library_id, f"{word}책")
    ids["old"] = await unlinked(session, library_id, "이번책", author=HAN)
    ids["new"] = await unlinked(session, library_id, "이번책 (리커버)", author=HAN)
    await load_product(session, library_id, COSINES)
    return ids


async def _plain(session: AsyncSession, library_id: int, base: int, **options) -> list[int]:
    found = await find_similar(
        session,
        get_settings().embedding_model,
        library_id=library_id,
        library_book_id=base,
        **options,
    )
    return [item.library_book_id for item in found]


async def test_similar_keeps_one_edition(
    session: AsyncSession, library_a: Tenant, no_scopes: list
) -> None:
    """[catalog/related-recommendation] 제품 경로 결과의 판본 합치기 / 같은 책 두 판본"""
    ids = await _neighbors(session, library_a.id)
    found = _ids(await similar_for_book(session, library_a.id, ids["base"]))
    assert found == [ids["일번"], ids["old"], ids["삼번"], ids["사번"], ids["오번"]]


async def test_experiment_similar_unchanged(
    session: AsyncSession, library_a: Tenant, no_scopes: list
) -> None:
    """[catalog/related-recommendation] 제품 경로 결과의 판본 합치기 / 실험 순위는 그대로"""
    ids = await _neighbors(session, library_a.id)
    plain = await _plain(session, library_a.id, ids["base"], settings=SimilarSettings())
    assert plain == [ids["일번"], ids["old"], ids["삼번"], ids["new"], ids["사번"]]


async def test_similar_namesake_stays(
    session: AsyncSession, library_a: Tenant, no_scopes: list
) -> None:
    """[catalog/related-recommendation] 제품 경로 결과의 판본 합치기 / 도서명만 같은 다른 책"""
    base = await unlinked(session, library_a.id, "기준")
    first = await unlinked(session, library_a.id, "일번책", author="김하나 지음")
    second = await unlinked(session, library_a.id, "일번책", author="이둘 지음")
    await load_product(session, library_a.id, {"일번": 0.9})
    found = _ids(await similar_for_book(session, library_a.id, base))
    assert set(found) == {first, second}


async def test_history_keeps_one_edition(
    session: AsyncSession, library_a: Tenant, no_scopes: list
) -> None:
    """[catalog/related-recommendation] 제품 경로 결과의 판본 합치기 / 최근 기록 추천"""
    ids = await _neighbors(session, library_a.id)
    plain = await find_from_history(
        session,
        get_settings().embedding_model,
        library_id=library_a.id,
        library_book_ids=[ids["base"]],
    )
    assert {ids["old"], ids["new"]} <= {item.library_book_id for item in plain}
    found = _ids(await related_for_session(session, library_a.id, [ids["base"]]))
    assert ids["old"] in found and ids["new"] not in found
    assert len(found) == len(plain)


async def test_similar_short_when_books_run_out(
    session: AsyncSession, library_a: Tenant, no_scopes: list
) -> None:
    """[catalog/related-recommendation] 제품 경로 결과의 판본 합치기 / 채울 책이 모자람"""
    base = await unlinked(session, library_a.id, "기준")
    old = await unlinked(session, library_a.id, "이번책", author=HAN)
    await unlinked(session, library_a.id, "이번책 (리커버)", author=HAN)
    await unlinked(session, library_a.id, "일번책")
    await unlinked(session, library_a.id, "삼번책")
    await load_product(session, library_a.id, COSINES)
    found = _ids(await similar_for_book(session, library_a.id, base))
    assert len(found) == 3 and old in found


async def test_similar_other_library_edition(
    session: AsyncSession, library_a: Tenant, library_b: Tenant, no_scopes: list
) -> None:
    """[catalog/related-recommendation] 제품 경로 결과의 판본 합치기 / 다른 기관의 같은 책"""
    base = await unlinked(session, library_a.id, "기준")
    await unlinked(session, library_a.id, "일번책")
    await unlinked(session, library_a.id, "이번책", author=HAN)
    await unlinked(session, library_a.id, "삼번책")
    await unlinked(session, library_b.id, "이번책 (리커버)", author=HAN)
    await load_product(session, library_a.id, COSINES)
    found = _ids(await similar_for_book(session, library_a.id, base))
    assert found == await _plain(session, library_a.id, base, settings=SimilarSettings())


async def test_similar_api_merges_editions(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, no_scopes: list
) -> None:
    """[catalog/related-recommendation] 비슷한 책 API / 판본을 합친 결과"""
    ids = await _neighbors(session, library_a.id)
    response = await admin_client.get(f"/catalog/books/{ids['base']}/similar")
    assert response.status_code == 200
    body = response.json()
    assert [item["library_book_id"] for item in body][:2] == [ids["일번"], ids["old"]]
    assert ids["new"] not in [item["library_book_id"] for item in body]


# --- 주제로 찾기 ---


def _topic_embedder() -> FakeEmbedder:
    """도서명의 `01번`…`12번`마다 질의 `공룡`과의 유사도를 정한다(큰 번호가 낮은 유사도)."""
    vectors = {f"{n:02d}번": toward(1 - n / 20) for n in range(1, 13)}
    return FakeEmbedder(vectors={**vectors, "공룡": unit(1)})


async def _topic_shelf(session: AsyncSession, library_id: int) -> dict[int, int]:
    """키워드 `공룡`이 맞는 열두 권. 3번과 7번은 같은 책의 두 판본이다.

    두 판본의 도서명은 판본 표기를 지우면 같고(`공룡 가판본책`), 표기 안의 `03번`·`07번`으로 벡터를
    나눈다. `가`로 시작해 가나다순 키워드 순위에서 앞에 온다.
    """
    ids = {}
    for n in range(1, 13):
        title, author = f"공룡 이야기 {n:02d}번", f"작가{n} 지음"
        if n == 3:
            title, author = "공룡 가판본책 [03번]", HAN
        elif n == 7:
            title, author = "공룡 가판본책 (개정판 07번)", HAN
        ids[n] = (await add_held_book(session, library_id, title=title, author=author))["id"]
    return ids


async def _load_topic(session: AsyncSession, embedder: FakeEmbedder, library_id: int) -> None:
    await run_official_embedding(session, embedder, full=True)
    await run_library_embedding(session, embedder, full=True, library_id=library_id)


def _topic_ids(result) -> list[int]:
    return [c.library_book.id for c in result.candidates]


async def test_topic_keeps_one_edition(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/topic-recommendation] 제품 경로의 주제로 찾기

    같은 책 두 판본, 실험 순위는 그대로
    """
    ids = await _topic_shelf(session, library_a.id)
    embedder = _topic_embedder()
    await _load_topic(session, embedder, library_a.id)
    core = await find_by_topic(
        session, embedder, library_id=library_a.id, text="", keywords=["공룡"],
        settings=replace(TopicSettings(), limit=20),
    )  # fmt: skip
    order = [item.library_book_id for item in core]
    assert ids[3] in order[:10] and ids[7] in order[:10]  # 실험 순위에는 두 판본이 모두 있다
    first, later = sorted((ids[3], ids[7]), key=order.index)
    result = await search_by_topic(session, library_a.id, ["공룡"], encoder=embedder)
    assert _topic_ids(result) == [i for i in order if i != later][:10]
    assert first in _topic_ids(result)


async def test_topic_fallback_keeps_one_edition(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/topic-recommendation] 제품 경로의 주제로 찾기 / 내려간 결과의 판본"""
    ids = await _topic_shelf(session, library_a.id)
    order = await keyword_ranking(session, library_a.id, ["공룡"], depth=20)
    assert ids[3] in order[:10] and ids[7] in order[:10]
    first, later = sorted((ids[3], ids[7]), key=order.index)
    result = await search_by_topic(session, library_a.id, ["공룡"], encoder=None)
    assert _topic_ids(result) == [i for i in order if i != later][:10]
    assert not result.vector_used


async def test_topic_browse_keeps_one_edition(session: AsyncSession, library_a: Tenant) -> None:
    """[catalog/topic-recommendation] 제품 경로의 주제로 찾기 / 낱말 없음(판본 합치기)"""
    old = await add_held_book(session, library_a.id, title="가나 판본책", author=HAN)
    new = await add_held_book(session, library_a.id, title="가나 판본책 (개정판)", author=HAN)
    other = await add_held_book(session, library_a.id, title="다라 다른 책")
    browse = [c.library_book.id for c in await search_collection(session, library_a.id, [])]
    assert {old["id"], new["id"]} <= set(browse)
    result = await search_by_topic(session, library_a.id, [" "], encoder=FakeEmbedder())
    found = _topic_ids(result)
    assert other["id"] in found
    assert len({old["id"], new["id"]} & set(found)) == 1
