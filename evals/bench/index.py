"""벤치용 DB에서 벡터 색인(HNSW)과 색인 없는 검색을 비교한다: uv run python -m evals.bench.index

- 공식 서지 벡터 전체 위에 HNSW 색인 하나(`bench_official_embeddings_hnsw`, 코사인, pgvector 기본
  `m` 16·`ef_construction` 64)를 만든다. 이미 있으면 다시 만들지 않는다. 만든 시간과 크기를 적는다.
- 기관 하나 안에서 질의와 가까운 상위 k권(기본 30)을 찾는 **벤치 전용 쿼리**를 쓴다: 공식 서지
  벡터를 질의와의 거리로 줄 세우고 그 기관의 추천 가능한 기관 도서가 가리키는 공식 서지만
  남긴다. 제품 쿼리는 색인을 타지 못하는 모양이라 쓰지 않는다(지금 방식의 시간은 `search`가 답한다).
- 기준(정확): 같은 쿼리를 색인을 끄고(`enable_indexscan` off) 돌린 결과.
- 색인 쪽은 플래너가 다른 길(거른 뒤 정렬)을 고르지 않게 `enable_sort`·`enable_seqscan`을 끈다.
- 색인: `hnsw.ef_search` 40·100·200 × 되풀이 훑기(`hnsw.iterative_scan`) off·relaxed_order 여섯
  조합. 조합마다 시간(p50·p95), 재현율(기준과 겹친 수 ÷ 기준 수), 채운 권수, 색인을 탔는지 적는다.
- `--drop`은 이 실행이 붙인 이름의 색인만 지우고 끝난다. 마이그레이션은 바꾸지 않는다.

질의와 질의 벡터는 `search`와 같다(저장한 벡터만, 임베딩 서버 없음). 설정은 트랜잭션 안에서만
바꾸고(`set_config(..., true)`) 측정 뒤 롤백한다. 결과는 `data/index_<날짜>.json`에 쓴다.
벤치용 데이터베이스(`chaekbang_bench`)가 아니면 색인을 만들지 않고 멈춘다.
종료 코드: 0 완료, 1 전제 조건(벤치용 DB가 아님, 파일 없음, 측정할 질의나 기관이 없음).
"""

import argparse
import asyncio
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import Select, select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.central.models import OfficialBookEmbedding
from app.core import embedding_text as rules
from app.core.config import get_settings
from app.core.embedding_text import TextKind
from app.library.models.catalog import LibraryBook
from app.library.recommendation.search import recommendable_ids
from app.library.recommendation.topic import TOPIC_DEPTH
from app.seed.runner import CONNECT_TIMEOUT_SECONDS, SeedPreconditionError, check_migrations
from evals.bench.common import DATA_DIR, EXIT_OK, EXIT_PRECONDITION, write_json
from evals.bench.embed import bench_libraries
from evals.bench.load import (
    BENCH_DATABASE,
    DB_HINT,
    WrongDatabaseError,
    bench_url,
    check_database,
)
from evals.bench.search import (
    REPEAT,
    WARMUP,
    SearchPreconditionError,
    StoredEmbedder,
    percentile,
    pick_three,
    read_queries,
    read_vectors,
    recommendable_count,
)
from evals.recommendation.cache import CACHE_FILE
from evals.recommendation.sets import TOPIC_FILE

INDEX_NAME = "bench_official_embeddings_hnsw"
MAINTENANCE_WORK_MEM = "1GB"
EF_SEARCH = (40, 100, 200)
ITERATIVE = ("off", "relaxed_order")


@dataclass
class Timing:
    p50_ms: float
    p95_ms: float


@dataclass
class Combination:
    ef_search: int
    iterative_scan: str
    times: Timing
    recall: float  # 질의들의 평균
    filled: float  # 채운 권수의 평균(k에 못 미친 정도)
    used_index: bool  # 첫 질의의 실행 계획이 색인을 탔는지


@dataclass
class LibraryComparison:
    code: str
    library_id: int
    recommendable: int
    exact: Timing | None = None
    exact_filled: float = 0.0
    combinations: list[Combination] = field(default_factory=list)


@dataclass
class IndexReport:
    index: str
    built: bool  # 이번 실행이 만들었는지(아니면 이미 있었다)
    build_seconds: float | None
    index_bytes: int
    vectors: int  # 공식 서지 벡터 행 수
    k: int
    queries: int
    missing_vectors: list[str]
    repeat: int
    warmup: int
    libraries: list[LibraryComparison]


def recall(found: Sequence[int], exact: Sequence[int]) -> float:
    """색인 결과가 기준(색인 없는 정확한 결과)과 겹친 비율. 기준이 비면 1.0이다."""
    if not exact:
        return 1.0
    return len(set(found) & set(exact)) / len(exact)


def bench_query(library_id: int, vector: Sequence[float], k: int, model: str) -> Select:
    """기관 하나 안에서 질의와 가까운 공식 서지 k개. 색인이 탈 수 있는 모양(거리로 줄 세워 자름)."""
    held = select(LibraryBook.book_id).where(
        LibraryBook.library_id == library_id,
        LibraryBook.id.in_(recommendable_ids(library_id)),
        LibraryBook.book_id.is_not(None),
    )
    return (
        select(OfficialBookEmbedding.book_id)
        .where(
            OfficialBookEmbedding.book_id.in_(held),
            OfficialBookEmbedding.model_name == model,
            OfficialBookEmbedding.text_version == rules.TEXT_VERSION,
            OfficialBookEmbedding.kind == TextKind.FULL.value,
        )
        .order_by(OfficialBookEmbedding.embedding.cosine_distance(list(vector)))
        .limit(k)
    )


async def index_exists(session: AsyncSession) -> bool:
    found = await session.scalar(text("SELECT to_regclass(:name)"), {"name": INDEX_NAME})
    return found is not None


async def build_index(
    session: AsyncSession, *, maintenance_work_mem: str = MAINTENANCE_WORK_MEM
) -> float | None:
    """색인을 만들고 걸린 초를 돌려준다. 이미 있으면 None이다. 커밋한다."""
    if await index_exists(session):
        return None
    await session.execute(
        text("SELECT set_config('maintenance_work_mem', :value, true)"),
        {"value": maintenance_work_mem},
    )
    # 병렬로 만들면 maintenance_work_mem만큼의 공유 메모리(/dev/shm)를 쓰는데, Docker의 기본값은
    # 64MB라 실패한다(2026-12-09). 혼자 만들어 프로세스 메모리를 쓴다
    await session.execute(text("SELECT set_config('max_parallel_maintenance_workers', '0', true)"))
    started = time.perf_counter()
    await session.execute(
        text(
            f"CREATE INDEX {INDEX_NAME} ON official_book_embeddings"
            " USING hnsw (embedding vector_cosine_ops)"
        )
    )
    await session.commit()
    return time.perf_counter() - started


async def drop_index(session: AsyncSession, *, allowed: str = BENCH_DATABASE) -> bool:
    """이 실행이 붙인 이름의 색인만 지운다. 있었으면 True. 커밋한다."""
    await check_database(session, allowed)
    existed = await index_exists(session)
    await session.execute(text(f"DROP INDEX IF EXISTS {INDEX_NAME}"))
    await session.commit()
    return existed


async def _set(session: AsyncSession, **values: str) -> None:
    for name, value in values.items():
        await session.execute(
            text("SELECT set_config(:name, :value, true)"),
            {"name": name.replace("__", "."), "value": value},
        )


async def _uses_index(session: AsyncSession, statement: Select) -> bool:
    """실행 계획에 이 색인이 있는지. 값을 글자로 넣어 계획을 본다(값은 코드가 만든 숫자·이름뿐)."""
    sql = statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    plan = await session.execute(text(f"EXPLAIN {sql}"))
    return any(INDEX_NAME in line for (line,) in plan)


async def _run(
    session: AsyncSession, statements: list[Select], *, repeat: int, warmup: int
) -> tuple[list[float], list[list[int]]]:
    """질의마다 준비 실행을 버리고 측정한다. (시간들 ms, 질의마다 마지막 결과)."""
    times: list[float] = []
    results: list[list[int]] = []
    for statement in statements:
        found: list[int] = []
        for run in range(warmup + repeat):
            started = time.perf_counter()
            found = list(await session.scalars(statement))
            if run >= warmup:
                times.append((time.perf_counter() - started) * 1000)
        results.append(found)
    return times, results


def _timing(values: list[float]) -> Timing:
    return Timing(round(percentile(values, 0.5), 2), round(percentile(values, 0.95), 2))


async def _compare_library(
    session: AsyncSession,
    result: LibraryComparison,
    vectors: list[list[float]],
    *,
    k: int,
    model: str,
    repeat: int,
    warmup: int,
) -> None:
    statements = [bench_query(result.library_id, vector, k, model) for vector in vectors]
    # 같은 문장을 되풀이하면 저장된 일반 계획(generic plan)을 다시 쓰는데, 그 계획은 아래의
    # enable_*·hnsw.* 설정을 바꿔도 다시 세우지 않는다. 그러면 색인 쪽이 색인 없는 계획으로
    # 돈다(2026-12-09 첫 실행). 매번 지금 설정으로 계획을 세운다
    await _set(session, plan_cache_mode="force_custom_plan", enable_indexscan="off")
    times, exact = await _run(session, statements, repeat=repeat, warmup=warmup)
    result.exact = _timing(times)
    result.exact_filled = sum(map(len, exact)) / len(exact)
    # 작은 기관에서는 플래너가 다른 색인으로 거른 뒤 정렬(정확 검색)을 고른다. 색인 쪽을 재려고
    # 정렬과 순차 읽기를 끈다. 탔는지는 실행 계획으로 적는다
    await _set(session, enable_indexscan="on", enable_seqscan="off", enable_sort="off")
    for ef in EF_SEARCH:
        for iterative in ITERATIVE:
            await _set(session, hnsw__ef_search=str(ef), hnsw__iterative_scan=iterative)
            used = await _uses_index(session, statements[0])
            times, found = await _run(session, statements, repeat=repeat, warmup=warmup)
            recalls = [recall(f, e) for f, e in zip(found, exact, strict=True)]
            result.combinations.append(
                Combination(
                    ef,
                    iterative,
                    _timing(times),
                    round(sum(recalls) / len(recalls), 4),
                    sum(map(len, found)) / len(found),
                    used,
                )
            )
    await _set(session, enable_seqscan="on", enable_sort="on")


async def compare(
    session: AsyncSession,
    *,
    queries_path: Path = TOPIC_FILE,
    vectors_path: Path = CACHE_FILE,
    codes: Sequence[str] | None = None,
    k: int = TOPIC_DEPTH,
    repeat: int = REPEAT,
    warmup: int = WARMUP,
    maintenance_work_mem: str = MAINTENANCE_WORK_MEM,
    allowed: str = BENCH_DATABASE,
    model: str | None = None,
) -> IndexReport:
    """색인을 (없으면) 만들고 고른 기관에서 색인 없는 검색과 비교한다."""
    await check_database(session, allowed)
    model = model or get_settings().embedding_model
    queries = read_queries(queries_path)
    embedder = StoredEmbedder(model, read_vectors(vectors_path))
    measured = [query for query in queries if embedder.has(query.vector_input)]
    if not measured:
        raise SearchPreconditionError("저장한 벡터가 있는 질의가 없습니다.")
    known = await bench_libraries(session)
    unknown = [code for code in codes or [] if code not in known]
    if unknown:
        raise SearchPreconditionError(f"벤치용 DB에 없는 도서관 코드입니다: {', '.join(unknown)}")
    sizes = {code: await recommendable_count(session, known[code]) for code in known}
    chosen = list(codes) if codes else pick_three(sizes)
    if not chosen:
        raise SearchPreconditionError("벤치용 DB에 실린 기관이 없습니다.")
    seconds = await build_index(session, maintenance_work_mem=maintenance_work_mem)
    size = await session.scalar(text("SELECT pg_relation_size(:name)"), {"name": INDEX_NAME})
    rows = await session.scalar(text("SELECT count(*) FROM official_book_embeddings"))
    vectors = await embedder.encode_queries([query.vector_input for query in measured])
    results = []
    for code in chosen:
        result = LibraryComparison(code, known[code], sizes[code])
        await _compare_library(
            session, result, vectors, k=k, model=model, repeat=repeat, warmup=warmup
        )
        results.append(result)
    await session.rollback()  # 바꾼 설정을 되돌린다(쓴 것은 없다)
    return IndexReport(
        index=INDEX_NAME,
        built=seconds is not None,
        build_seconds=round(seconds, 1) if seconds is not None else None,
        index_bytes=size,
        vectors=rows,
        k=k,
        queries=len(measured),
        missing_vectors=[query.id for query in queries if query not in measured],
        repeat=repeat,
        warmup=warmup,
        libraries=results,
    )


def print_report(report: IndexReport) -> None:
    built = f"{report.build_seconds}초에 만듦" if report.built else "이미 있던 색인"
    print(
        f"색인 {report.index}: {built}, 크기 {report.index_bytes / 1024 / 1024:.1f}MB, "
        f"벡터 {report.vectors:,}건. k={report.k}, 질의 {report.queries}개, "
        f"준비 {report.warmup}번 버리고 {report.repeat}번 측정. 단위 ms."
    )
    print("| 기관 | 추천 가능 | 방식 | p50 | p95 | 재현율 | 채운 권수 | 색인 탐 |")
    print("| --- | ---: | --- | ---: | ---: | ---: | ---: | --- |")
    for one in report.libraries:
        exact = one.exact or Timing(0, 0)
        print(
            f"| {one.code} | {one.recommendable:,} | 색인 없음 | {exact.p50_ms} | {exact.p95_ms}"
            f" | 1.0 | {one.exact_filled:.1f} | - |"
        )
        for c in one.combinations:
            print(
                f"| {one.code} | {one.recommendable:,} | ef {c.ef_search}, {c.iterative_scan}"
                f" | {c.times.p50_ms} | {c.times.p95_ms} | {c.recall} | {c.filled:.1f}"
                f" | {'예' if c.used_index else '아니오'} |"
            )


async def execute(
    session: AsyncSession,
    out: Path,
    *,
    drop: bool = False,
    allowed: str = BENCH_DATABASE,
    **kwargs: Any,
) -> int:
    try:
        if drop:
            existed = await drop_index(session, allowed=allowed)
            print(f"색인 {INDEX_NAME}을(를) {'지웠습니다' if existed else '찾지 못했습니다'}.")
            return EXIT_OK
        report = await compare(session, allowed=allowed, **kwargs)
    except (WrongDatabaseError, SearchPreconditionError) as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_PRECONDITION
    print_report(report)
    write_json(out, asdict(report))
    print(f"결과: {out}")
    return EXIT_OK


async def run(args: argparse.Namespace) -> int:
    engine = create_async_engine(
        bench_url(get_settings().database_url),
        poolclass=NullPool,
        connect_args={"timeout": CONNECT_TIMEOUT_SECONDS},
    )
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            await check_database(session)
            await check_migrations(await session.connection())
            if args.drop:
                return await execute(session, args.out, drop=True)
            return await execute(
                session,
                args.out,
                queries_path=args.queries,
                vectors_path=args.query_vectors,
                codes=args.codes,
                k=args.k,
                repeat=args.repeat,
                warmup=args.warmup,
                maintenance_work_mem=args.maintenance_work_mem,
            )
    except (WrongDatabaseError, SeedPreconditionError) as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_PRECONDITION
    except DBAPIError as exc:
        reason = str(exc.orig).splitlines()[0] if exc.orig else type(exc).__name__
        print(f"벤치용 DB 오류로 멈췄습니다: {reason}. {DB_HINT}", file=sys.stderr)
        return EXIT_PRECONDITION
    except (OSError, TimeoutError) as exc:
        print(f"벤치용 DB에 연결할 수 없습니다 ({type(exc).__name__}). {DB_HINT}", file=sys.stderr)
        return EXIT_PRECONDITION
    finally:
        await engine.dispose()


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="벤치용 DB에서 HNSW 색인과 색인 없는 검색 비교")
    parser.add_argument("--drop", action="store_true", help="이 실행이 만든 색인을 지우고 끝낸다")
    parser.add_argument(
        "--library-code",
        dest="codes",
        action="append",
        help="이 도서관 코드만(여러 번. 기본은 가장 작은 곳·가운데·가장 큰 곳)",
    )
    parser.add_argument("--k", type=int, default=TOPIC_DEPTH, help="상위 몇 권(기본 30)")
    parser.add_argument("--queries", type=Path, default=TOPIC_FILE, help="주제 질의 파일")
    parser.add_argument(
        "--query-vectors", type=Path, default=CACHE_FILE, help="저장한 질의 벡터 파일"
    )
    parser.add_argument("--repeat", type=int, default=REPEAT, help="질의마다 측정 횟수(기본 5)")
    parser.add_argument("--warmup", type=int, default=WARMUP, help="버리는 준비 실행(기본 1)")
    parser.add_argument(
        "--maintenance-work-mem",
        default=MAINTENANCE_WORK_MEM,
        help="색인을 만들 때의 maintenance_work_mem(기본 1GB)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DATA_DIR / f"index_{date.today().isoformat()}.json",
        help="결과 파일",
    )
    args = parser.parse_args(argv)
    if args.k < 1 or args.repeat < 1 or args.warmup < 0:
        parser.error("--k와 --repeat는 1 이상, --warmup은 0 이상이어야 합니다")
    return args


def main(argv: list[str]) -> int:
    return asyncio.run(run(parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
