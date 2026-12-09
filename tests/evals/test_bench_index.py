"""[platform/bench-collection] 벡터 색인 비교. 색인은 테스트 트랜잭션 안에서 만들고 롤백된다."""

import json
import re
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from evals.bench import index
from tests.core.test_config import PROJECT_ROOT
from tests.embedding_helpers import unit
from tests.evals.test_bench_embed import MODEL
from tests.evals.test_bench_search import make_search_bench, write_query_files

EXIT_OK, EXIT_PRECONDITION = 0, 1


@pytest.fixture
async def test_db(session: AsyncSession) -> str:
    return await session.scalar(text("SELECT current_database()"))


async def vector_rows(session: AsyncSession) -> int:
    return await session.scalar(text("SELECT count(*) FROM official_book_embeddings"))


async def run_compare(session: AsyncSession, tmp_path: Path, test_db: str, **kwargs) -> int:
    queries, vectors = write_query_files(tmp_path)
    return await index.execute(
        session,
        tmp_path / "index.json",
        allowed=test_db,
        queries_path=queries,
        vectors_path=vectors,
        k=2,
        repeat=2,
        warmup=1,
        **kwargs,
    )


async def test_refuses_other_database(session: AsyncSession, tmp_path: Path) -> None:
    """[platform/bench-collection] 벡터 색인 비교 / 대상이 벤치용이 아님"""
    await make_search_bench(session)
    queries, vectors = write_query_files(tmp_path)
    code = await index.execute(
        session, tmp_path / "index.json", queries_path=queries, vectors_path=vectors
    )
    assert code == EXIT_PRECONDITION  # 기본은 벤치 이름
    assert await index.execute(session, tmp_path / "x.json", drop=True) == EXIT_PRECONDITION
    assert not await index.index_exists(session)


def test_recall_against_exact_results() -> None:
    """[platform/bench-collection] 벡터 색인 비교 / 재현율은 색인 없는 결과가 기준"""
    assert index.recall([1, 2, 3, 4], [4, 3, 2, 1]) == 1.0
    assert index.recall([1, 2, 7, 8], [1, 2, 3, 4]) == 0.5
    assert index.recall([1], [1, 2]) == 0.5  # 채우지 못한 권수도 놓친 것이다
    assert index.recall([], []) == 1.0


async def test_index_search_stays_in_library(session: AsyncSession, test_db: str) -> None:
    """[platform/bench-collection] 벡터 색인 비교 / 기관 하나로 거른 결과"""
    bench = await make_search_bench(session)
    await index.build_index(session)
    assert await index.index_exists(session)
    await index._set(
        session, enable_seqscan="off", enable_sort="off", hnsw__iterative_scan="relaxed_order"
    )
    for vector in (unit(1.0), unit(0.0, 1.0), unit(0.5, 0.5)):
        statement = index.bench_query(bench.libraries["L2"], vector, 5, MODEL)
        assert await index._uses_index(session, statement)
        found = list(await session.scalars(statement))
        assert found == [bench.books["B"]]  # L2의 책 중 벡터가 있는 것은 B뿐, L1만의 A는 없다


async def test_result_fields(
    session: AsyncSession, test_db: str, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """[platform/bench-collection] 벡터 색인 비교 / 결과의 항목"""
    await make_search_bench(session)
    assert await run_compare(session, tmp_path, test_db, codes=["L1", "L2"]) == EXIT_OK
    saved = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    assert saved["built"] is True and saved["build_seconds"] >= 0
    assert saved["index_bytes"] > 0 and saved["vectors"] == 2
    assert [one["code"] for one in saved["libraries"]] == ["L1", "L2"]
    for one in saved["libraries"]:
        assert one["exact"]["p50_ms"] >= 0 and one["exact"]["p95_ms"] >= one["exact"]["p50_ms"]
        combos = {(c["ef_search"], c["iterative_scan"]) for c in one["combinations"]}
        assert combos == {(ef, it) for ef in (40, 100, 200) for it in ("off", "relaxed_order")}
        for combo in one["combinations"]:
            assert combo["used_index"] is True
            assert combo["times"]["p95_ms"] >= combo["times"]["p50_ms"] >= 0
            assert 0.0 <= combo["recall"] <= 1.0
    printed = capsys.readouterr().out
    assert "재현율" in printed and "색인 없음" in printed and "ef 200, relaxed_order" in printed


async def test_settings_change_replans(session: AsyncSession, test_db: str) -> None:
    """[platform/bench-collection] 벡터 색인 비교 / 결과의 항목 (설정마다 계획을 새로)"""
    bench = await make_search_bench(session)
    await index.build_index(session)
    result = index.LibraryComparison("L1", bench.libraries["L1"], 2)
    await index._compare_library(session, result, [unit(1.0)], k=2, model=MODEL, repeat=6, warmup=1)
    mode = await session.scalar(text("SELECT current_setting('plan_cache_mode')"))
    assert mode == "force_custom_plan"  # 같은 문장을 되풀이해도 저장된 계획을 다시 쓰지 않는다


async def test_drop_index(session: AsyncSession, test_db: str, tmp_path: Path) -> None:
    """[platform/bench-collection] 벡터 색인 비교 / 색인 지우기"""
    await make_search_bench(session)
    await index.build_index(session)
    rows = await vector_rows(session)
    assert await index.execute(session, tmp_path / "x.json", drop=True, allowed=test_db) == EXIT_OK
    assert not await index.index_exists(session)
    assert await vector_rows(session) == rows


def test_no_vector_index_in_migrations() -> None:
    """[platform/bench-collection] 벡터 색인 비교 / 제품 마이그레이션에는 없다"""
    files = sorted((PROJECT_ROOT / "migrations" / "versions").glob("*.py"))
    assert files
    for path in files:
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"hnsw|ivfflat", source, flags=re.IGNORECASE), path.name
