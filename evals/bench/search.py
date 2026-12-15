"""벤치용 도서에서 주제로 찾기의 검색 시간을 측정한다: uv run python -m evals.bench.search

- 전체 시간: 제품의 주제로 찾기 본체(`find_by_topic`)를 제품의 설정(`TopicSettings()`, 깊이 30,
  권수 5) 그대로 불러 측정한다. 키워드 순위(`keyword_ranking`)와 벡터 순위(`similar_books`)도 따로
  불러 측정한다. 어디가 느린지 보기 위해서다.
- 질의는 추천 실험의 주제 질의(`evals/recommendation/sets/topic.json`)다. 벡터 질의는 제품처럼
  낱말을 이은 것이다. 질의 벡터는 저장해 둔 파일(`evals/recommendation/data/query_vectors.json`)의
  값만 쓴다. 저장되지 않은 질의는 측정하지 않고 수를 센다. 그래서 임베딩 서버가 꺼져 있어도 돈다.
- 기관을 주지 않으면 벤치 기관을 추천 가능한 책 수로 줄 세워 가장 작은 곳, 가운데, 가장 큰 곳을
  고른다. 벡터가 하나도 없는 기관은 측정하지 않고 알린다.
- 질의마다 준비 실행(기본 1번)을 버리고 기본 5번을 측정해 p50과 p95를 낸다.
- 읽기만 한다(끝에 롤백). 결과는 `data/search_<날짜>.json`에 쓴다.

벤치용 데이터베이스(`chaekbang_bench`)가 아니면 멈춘다. 외부 호출은 없다.
종료 코드: 0 완료, 1 전제 조건(벤치용 DB가 아님, 파일 없음, 책 벡터의 모델이 다름, 측정할 질의나
기관이 없음).
"""

import argparse
import asyncio
import hashlib
import json
import math
import os
import platform
import sys
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.central.embedding import EmbeddingError, EmbeddingFailure
from app.central.models import EMBEDDING_DIM, OfficialBookEmbedding
from app.core import embedding_text as rules
from app.core.config import get_settings
from app.core.embedding_text import TextKind
from app.library.models.catalog import LibraryBook
from app.library.recommendation.embeddings import similar_books
from app.library.recommendation.search import recommendable_ids
from app.library.recommendation.topic import (
    TOPIC_DEPTH,
    TopicSettings,
    find_by_topic,
    keyword_ranking,
)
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
from evals.recommendation.cache import CACHE_FILE
from evals.recommendation.sets import TOPIC_FILE

REPEAT = 5
WARMUP = 1
STAGES = ("total", "keyword", "vector")
_SETTINGS = (
    "shared_buffers",
    "work_mem",
    "effective_cache_size",
    "max_parallel_workers_per_gather",
)


class SearchPreconditionError(Exception):
    """측정할 수 없다. 아무것도 측정하지 않았다."""


class StoredEmbedder:
    """저장해 둔 질의 벡터만 돌려주는 인코더. 임베딩 서버를 부르지 않는다.

    키는 추천 실험의 캐시(`CachedEmbedder`)와 같다(모델 이름과 질의의 해시).
    """

    def __init__(self, name: str, vectors: dict[str, list[float]]) -> None:
        self.name = name
        self.dim = EMBEDDING_DIM
        self.vectors = vectors

    def _key(self, query: str) -> str:
        return hashlib.sha256(f"{self.name}\n{query}".encode()).hexdigest()

    def has(self, query: str) -> bool:
        return self._key(query) in self.vectors

    async def check(self) -> None:
        pass

    async def encode_documents(self, texts: Sequence[str]) -> list[list[float]]:
        raise EmbeddingError(EmbeddingFailure.BAD_RESPONSE, "측정은 문서를 인코딩하지 않는다")

    async def encode_queries(self, texts: Sequence[str]) -> list[list[float]]:
        missing = [query for query in texts if not self.has(query)]
        if missing:
            raise EmbeddingError(EmbeddingFailure.BAD_RESPONSE, "저장된 질의 벡터가 없다")
        return [self.vectors[self._key(query)] for query in texts]


@dataclass(frozen=True)
class Query:
    id: str
    text: str
    keywords: tuple[str, ...]

    @property
    def vector_input(self) -> str:
        """제품의 벡터 질의: 낱말을 이은 것. 낱말이 비면 문장이다(`TopicSettings.vector_input`)."""
        joined = " ".join(word.strip() for word in self.keywords if word.strip())
        return joined or self.text


def read_queries(path: Path) -> list[Query]:
    if not path.exists():
        raise SearchPreconditionError(f"질의 파일이 없습니다: {path}")
    rows = json.loads(path.read_text(encoding="utf-8"))["queries"]
    return [Query(row["id"], row["text"], tuple(row["keywords"])) for row in rows]


def read_vectors(path: Path) -> dict[str, list[float]]:
    if not path.exists():
        raise SearchPreconditionError(f"저장된 질의 벡터 파일이 없습니다: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def percentile(values: Sequence[float], share: float) -> float:
    """가장 가까운 순위 방식의 백분위 값. 값이 없으면 0이다."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


@dataclass
class StageTimes:
    p50_ms: float
    p95_ms: float
    samples: int


@dataclass
class LibraryResult:
    code: str
    library_id: int
    recommendable: int  # 추천 가능한 기관 도서 수
    with_vectors: int  # 그중 이 모델의 벡터가 있는 수
    queries: int = 0
    repeat: int = 0
    results: dict[str, int] = field(default_factory=dict)  # 질의 id → 주제로 찾기가 돌려준 권수
    times: dict[str, StageTimes] = field(default_factory=dict)  # 단계 → 시간
    skipped: str | None = None  # 측정하지 않은 이유


@dataclass
class SearchReport:
    model: str
    queries_file: str
    queries: int  # 측정한 질의 수
    missing_vectors: list[str]  # 저장한 벡터가 없어 뺀 질의 id
    repeat: int
    warmup: int
    libraries: list[LibraryResult]
    postgres: dict[str, str]
    machine: dict[str, Any]


async def recommendable_count(session: AsyncSession, library_id: int) -> int:
    return await session.scalar(
        select(func.count()).select_from(recommendable_ids(library_id).subquery())
    )


async def vector_count(session: AsyncSession, library_id: int, model: str) -> int:
    return await session.scalar(
        select(func.count(func.distinct(LibraryBook.id)))
        .join(OfficialBookEmbedding, OfficialBookEmbedding.book_id == LibraryBook.book_id)
        .where(
            LibraryBook.library_id == library_id,
            LibraryBook.id.in_(recommendable_ids(library_id)),
            OfficialBookEmbedding.model_name == model,
            OfficialBookEmbedding.text_version == rules.TEXT_VERSION,
            OfficialBookEmbedding.kind == TextKind.FULL.value,
        )
    )


def pick_three(sizes: dict[str, int]) -> list[str]:
    """추천 가능한 책 수로 줄 세워 가장 작은 곳, 가운데, 가장 큰 곳(겹치면 하나로)."""
    ordered = sorted(sizes, key=lambda code: (sizes[code], code))
    if not ordered:
        return []
    chosen = [ordered[0], ordered[(len(ordered) - 1) // 2], ordered[-1]]
    return list(dict.fromkeys(chosen))


async def _timed(call: Callable[[], Awaitable[Any]]) -> tuple[float, Any]:
    started = time.perf_counter()
    result = await call()
    return (time.perf_counter() - started) * 1000, result


async def _measure_library(
    session: AsyncSession,
    embedder: StoredEmbedder,
    result: LibraryResult,
    queries: list[Query],
    *,
    repeat: int,
    warmup: int,
) -> None:
    samples: dict[str, list[float]] = {stage: [] for stage in STAGES}
    library_id = result.library_id
    for query in queries:

        def total(query: Query = query) -> Awaitable[Any]:
            return find_by_topic(
                session,
                embedder,
                library_id=library_id,
                text=" ".join(query.keywords),
                keywords=query.keywords,
                settings=TopicSettings(),
            )

        def keyword(query: Query = query) -> Awaitable[Any]:
            return keyword_ranking(session, library_id, query.keywords, depth=TOPIC_DEPTH)

        def vector(query: Query = query) -> Awaitable[Any]:
            return similar_books(
                session,
                embedder,
                library_id=library_id,
                query=query.vector_input,
                limit=TOPIC_DEPTH,
                weights={TextKind.FULL: 1.0},
            )

        for stage, call in (("total", total), ("keyword", keyword), ("vector", vector)):
            for run in range(warmup + repeat):
                elapsed, found = await _timed(call)
                if run >= warmup:  # 준비 실행은 통계에 넣지 않는다
                    samples[stage].append(elapsed)
                if stage == "total":
                    result.results[query.id] = len(found)
    result.queries = len(queries)
    result.repeat = repeat
    result.times = {
        stage: StageTimes(
            round(percentile(values, 0.5), 2), round(percentile(values, 0.95), 2), len(values)
        )
        for stage, values in samples.items()
    }


async def _postgres_settings(session: AsyncSession) -> dict[str, str]:
    rows = await session.execute(
        text("SELECT name, setting, unit FROM pg_settings WHERE name = ANY(:names)"),
        {"names": list(_SETTINGS)},
    )
    return {name: f"{value}{' ' + unit if unit else ''}" for name, value, unit in rows}


async def measure(
    session: AsyncSession,
    *,
    queries_path: Path = TOPIC_FILE,
    vectors_path: Path = CACHE_FILE,
    codes: Sequence[str] | None = None,
    repeat: int = REPEAT,
    warmup: int = WARMUP,
    allowed: str = BENCH_DATABASE,
    model: str | None = None,
) -> SearchReport:
    """고른 기관에서 검색 시간을 측정한다. 읽기만 하고 끝에 롤백한다."""
    await check_database(session, allowed)
    model = model or get_settings().embedding_model
    queries = read_queries(queries_path)
    embedder = StoredEmbedder(model, read_vectors(vectors_path))
    stored_models = set(await session.scalars(select(OfficialBookEmbedding.model_name).distinct()))
    if stored_models and model not in stored_models:
        raise SearchPreconditionError(
            f"책 벡터의 모델({', '.join(sorted(stored_models))})이 설정의 임베딩 모델 '{model}'과 "
            "다릅니다. 질의 벡터와 비교할 수 없습니다."
        )
    measured = [query for query in queries if embedder.has(query.vector_input)]
    missing = [query.id for query in queries if not embedder.has(query.vector_input)]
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
    results = []
    for code in chosen:
        library_id = known[code]
        result = LibraryResult(
            code, library_id, sizes[code], await vector_count(session, library_id, model)
        )
        if result.with_vectors == 0:
            result.skipped = "벡터가 없다"
        else:
            await _measure_library(
                session, embedder, result, measured, repeat=repeat, warmup=warmup
            )
        results.append(result)
    report = SearchReport(
        model=model,
        queries_file=str(queries_path),
        queries=len(measured),
        missing_vectors=missing,
        repeat=repeat,
        warmup=warmup,
        libraries=results,
        postgres=await _postgres_settings(session),
        machine={"cpus": os.cpu_count(), "platform": platform.platform()},
    )
    await session.rollback()
    return report


def print_report(report: SearchReport) -> None:
    print(
        f"질의 {report.queries}개(저장한 벡터가 없어 뺀 질의 {len(report.missing_vectors)}개"
        + (f": {', '.join(report.missing_vectors)}" if report.missing_vectors else "")
        + f"), 준비 {report.warmup}번 버리고 {report.repeat}번 측정. 단위 ms."
    )
    print(
        "| 기관 | 추천 가능 | 벡터 있음 | 전체 p50 | 전체 p95 | 키워드 p50 | 키워드 p95 "
        "| 벡터 p50 | 벡터 p95 |"
    )
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for one in report.libraries:
        if one.skipped:
            print(f"| {one.code} | {one.recommendable:,} | {one.with_vectors:,} | {one.skipped} |")
            continue
        cells = [f"{one.times[s].p50_ms} | {one.times[s].p95_ms}" for s in STAGES]
        print(
            f"| {one.code} | {one.recommendable:,} | {one.with_vectors:,} | {' | '.join(cells)} |"
        )
    print("PostgreSQL:", ", ".join(f"{k}={v}" for k, v in sorted(report.postgres.items())))


async def execute(
    session: AsyncSession,
    out: Path,
    *,
    allowed: str = BENCH_DATABASE,
    **kwargs: Any,
) -> int:
    try:
        report = await measure(session, allowed=allowed, **kwargs)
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
            return await execute(
                session,
                args.out,
                queries_path=args.queries,
                vectors_path=args.query_vectors,
                codes=args.codes,
                repeat=args.repeat,
                warmup=args.warmup,
            )
    except (WrongDatabaseError, SeedPreconditionError) as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_PRECONDITION
    except (OSError, TimeoutError, DBAPIError) as exc:
        print(f"벤치용 DB에 연결할 수 없습니다 ({type(exc).__name__}). {DB_HINT}", file=sys.stderr)
        return EXIT_PRECONDITION
    finally:
        await engine.dispose()


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="벤치용 도서에서 주제로 찾기의 검색 시간 측정")
    parser.add_argument(
        "--library-code",
        dest="codes",
        action="append",
        help="이 도서관 코드만(여러 번. 기본은 가장 작은 곳·가운데·가장 큰 곳)",
    )
    parser.add_argument("--queries", type=Path, default=TOPIC_FILE, help="주제 질의 파일")
    parser.add_argument(
        "--query-vectors", type=Path, default=CACHE_FILE, help="저장한 질의 벡터 파일"
    )
    parser.add_argument("--repeat", type=int, default=REPEAT, help="질의마다 측정 횟수(기본 5)")
    parser.add_argument("--warmup", type=int, default=WARMUP, help="버리는 준비 실행(기본 1)")
    parser.add_argument(
        "--out",
        type=Path,
        default=DATA_DIR / f"search_{date.today().isoformat()}.json",
        help="결과 파일",
    )
    args = parser.parse_args(argv)
    if args.repeat < 1 or args.warmup < 0:
        parser.error("--repeat는 1 이상, --warmup은 0 이상이어야 합니다")
    return args


def main(argv: list[str]) -> int:
    return asyncio.run(run(parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
