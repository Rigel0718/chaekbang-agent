"""[platform/bench-collection] 검색 시간 측정. 허용 이름을 테스트 DB로 넘겨 돈다.

임베딩 서버를 부르지 않는다(저장한 질의 벡터 파일만). 시간 값은 "있고 0 이상"만 본다.
"""

import hashlib
import json
from pathlib import Path

import pytest
from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.models import OfficialBookEmbedding
from app.core import embedding_text as rules
from app.library.recommendation import topic
from evals.bench import search
from evals.bench.load import library_name
from tests.embedding_helpers import unit
from tests.evals.test_bench_embed import MODEL, Bench, all_counts, make_bench
from tests.helpers import add_book, add_holding, add_library, add_library_book, make_isbn

EXIT_OK = 0
QUERIES = [
    {"id": "q1", "text": "공룡 좋아하는 아이", "keywords": ["공룡"]},
    {"id": "q2", "text": "우주 이야기", "keywords": ["우주", "여행"]},
    {"id": "q3", "text": "바다에 사는 동물", "keywords": ["바다"]},  # 저장한 벡터가 없다
]


@pytest.fixture
async def test_db(session: AsyncSession) -> str:
    return await session.scalar(text("SELECT current_database()"))


def key(query: str) -> str:
    return hashlib.sha256(f"{MODEL}\n{query}".encode()).hexdigest()


def write_query_files(tmp_path: Path) -> tuple[Path, Path]:
    queries = tmp_path / "topic.json"
    queries.write_text(json.dumps({"version": 1, "queries": QUERIES}), encoding="utf-8")
    vectors = tmp_path / "query_vectors.json"
    stored = {key("공룡"): unit(1.0, 0.1), key("우주 여행"): unit(0.1, 1.0)}
    vectors.write_text(json.dumps(stored), encoding="utf-8")
    return queries, vectors


async def make_search_bench(session: AsyncSession) -> Bench:
    """L1(A·B), L2(B·C)에 A·B의 벡터. L3은 벡터 없는 책 D 하나만 소장한다."""
    bench = await make_bench(session)
    for index, name in enumerate(("A", "B")):
        await session.execute(
            insert(OfficialBookEmbedding).values(
                book_id=bench.books[name],
                model_name=MODEL,
                text_version=rules.TEXT_VERSION,
                kind="full",
                embedding=unit(*([0.0] * index + [1.0])),
                content_hash="0" * 64,
            )
        )
    book = await add_book(session, make_isbn(8100), title="벡터 없는 책", kdc="400")
    library = await add_library(session, name=library_name("L3", "L3 도서관"))
    item = await add_library_book(
        session, library["id"], make_isbn(8100), title="벡터 없는 책", book_id=book["id"]
    )
    await add_holding(session, library["id"], item["id"], "L3-D")
    bench.libraries["L3"] = library["id"]
    await session.commit()
    return bench


async def measure(session: AsyncSession, tmp_path: Path, test_db: str, codes: list[str]):
    queries, vectors = write_query_files(tmp_path)
    return await search.measure(
        session,
        queries_path=queries,
        vectors_path=vectors,
        codes=codes,
        repeat=2,
        warmup=1,
        allowed=test_db,
    )


async def test_calls_product_function(
    session: AsyncSession, test_db: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """[platform/bench-collection] 검색 시간 측정 / 제품 함수를 그대로 부른다"""
    bench = await make_search_bench(session)
    assert search.find_by_topic is topic.find_by_topic
    calls = []

    async def counted(*args, **kwargs):
        calls.append(kwargs)
        return await topic.find_by_topic(*args, **kwargs)

    monkeypatch.setattr(search, "find_by_topic", counted)
    report = await measure(session, tmp_path, test_db, ["L1"])
    assert len(calls) == 2 * (1 + 2)  # 질의 둘 × (준비 1 + 측정 2)
    assert all(call["settings"] == topic.TopicSettings() for call in calls)
    embedder = search.StoredEmbedder(
        MODEL, json.loads((tmp_path / "query_vectors.json").read_text())
    )
    direct = await topic.find_by_topic(
        session, embedder, library_id=bench.libraries["L1"], text="공룡", keywords=["공룡"]
    )
    assert report.libraries[0].results["q1"] == len(direct) > 0


async def test_uses_stored_query_vectors_only(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 검색 시간 측정 / 저장한 질의 벡터만 쓴다"""
    await make_search_bench(session)
    queries, vectors = write_query_files(tmp_path)
    code = await search.execute(
        session,
        tmp_path / "out.json",
        allowed=test_db,
        queries_path=queries,
        vectors_path=vectors,
        codes=["L1"],
        repeat=1,
        warmup=0,
    )
    assert code == EXIT_OK  # 임베딩 서버 없이 끝까지 돈다
    stored = search.StoredEmbedder(MODEL, {})
    with pytest.raises(search.EmbeddingError):
        await stored.encode_queries(["저장 안 된 질의"])


async def test_skips_queries_without_vectors(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 검색 시간 측정 / 저장한 벡터가 없는 질의"""
    await make_search_bench(session)
    report = await measure(session, tmp_path, test_db, ["L1"])
    assert report.missing_vectors == ["q3"]
    assert report.queries == report.libraries[0].queries == 2
    assert set(report.libraries[0].results) == {"q1", "q2"}


async def test_reads_only(session: AsyncSession, test_db: str, tmp_path: Path) -> None:
    """[platform/bench-collection] 검색 시간 측정 / 읽기만 한다"""
    await make_search_bench(session)
    before = await all_counts(session)
    await measure(session, tmp_path, test_db, ["L1", "L2"])
    assert await all_counts(session) == before


async def test_library_without_vectors(session: AsyncSession, test_db: str, tmp_path: Path) -> None:
    """[platform/bench-collection] 검색 시간 측정 / 벡터가 없는 기관"""
    await make_search_bench(session)
    report = await measure(session, tmp_path, test_db, ["L3", "L1"])
    by_code = {one.code: one for one in report.libraries}
    assert by_code["L3"].skipped == "벡터가 없다" and not by_code["L3"].times
    assert by_code["L1"].skipped is None and by_code["L1"].times


async def test_result_fields(
    session: AsyncSession, test_db: str, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """[platform/bench-collection] 검색 시간 측정 / 결과의 항목"""
    await make_search_bench(session)
    queries, vectors = write_query_files(tmp_path)
    out = tmp_path / "search.json"
    code = await search.execute(
        session,
        out,
        allowed=test_db,
        queries_path=queries,
        vectors_path=vectors,
        codes=["L1"],
        repeat=3,
        warmup=1,
    )
    assert code == EXIT_OK
    saved = json.loads(out.read_text(encoding="utf-8"))["libraries"][0]
    assert (saved["recommendable"], saved["with_vectors"]) == (2, 2)
    assert (saved["queries"], saved["repeat"]) == (2, 3)
    for stage in ("total", "keyword", "vector"):
        times = saved["times"][stage]
        assert times["p50_ms"] >= 0 and times["p95_ms"] >= times["p50_ms"]
        assert times["samples"] == 2 * 3  # 준비 실행은 들지 않는다
    printed = capsys.readouterr().out
    assert "전체 p50" in printed and "| L1 | 2 | 2 |" in printed


def test_pick_three_and_percentile() -> None:
    """[platform/bench-collection] 검색 시간 측정 (가장 작은 곳·가운데·가장 큰 곳, 백분위)"""
    sizes = {"a": 50, "b": 10, "c": 30, "d": 20, "e": 40}
    assert search.pick_three(sizes) == ["b", "c", "a"]
    assert search.pick_three({"x": 1}) == ["x"]
    assert search.percentile([1, 2, 3, 4, 100], 0.5) == 3
    assert search.percentile([1, 2, 3, 4, 100], 0.95) == 100
