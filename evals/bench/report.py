"""벤치용 DB의 겹침과 적재 숫자를 낸다: uv run python -m evals.bench.report

기관 수, 기관 도서 수, 사본 수, 고유 공식 서지 수, 기관 도서를 고유 서지로 나눈 값, 책 한 종을
가진 기관 수의 분포(1곳, 2곳, 3~5곳, 6곳 이상), 기관마다의 기관 도서 수, DB 크기를 출력한다.
읽기만 하고 아무것도 쓰지 않는다. 벤치용 데이터베이스가 아니면 멈춘다.
종료 코드: 0 완료, 1 전제 조건(벤치용 DB가 아님, DB 연결).
"""

import asyncio
import sys
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.seed.runner import CONNECT_TIMEOUT_SECONDS
from evals.bench.common import EXIT_OK, EXIT_PRECONDITION
from evals.bench.load import (
    BENCH_DATABASE,
    DB_HINT,
    WrongDatabaseError,
    bench_url,
    check_database,
)

# 책 한 종을 가진 기관 수의 묶음(이름, 아래, 위). 위가 None이면 그 이상이다
SPREAD = (("1곳", 1, 1), ("2곳", 2, 2), ("3~5곳", 3, 5), ("6곳 이상", 6, None))

_TOTALS = text(
    "SELECT (SELECT count(*) FROM libraries),"
    " (SELECT count(*) FROM library_books),"
    " (SELECT count(*) FROM holdings),"
    " (SELECT count(DISTINCT book_id) FROM library_books),"
    " pg_database_size(current_database())"
)
_SPREAD = text(
    "SELECT holders, count(*) FROM ("
    " SELECT count(DISTINCT library_id) AS holders FROM library_books"
    " WHERE book_id IS NOT NULL GROUP BY book_id) AS per_book GROUP BY holders"
)
_PER_LIBRARY = text(
    "SELECT l.name,"
    " (SELECT count(*) FROM library_books lb WHERE lb.library_id = l.id),"
    " (SELECT count(*) FROM holdings h WHERE h.library_id = l.id)"
    " FROM libraries l ORDER BY 2 DESC, l.name"
)


@dataclass(frozen=True)
class Summary:
    libraries: int
    library_books: int
    holdings: int
    unique_books: int  # 기관 도서가 가리키는 공식 서지의 수
    ratio: float  # 기관 도서 / 고유 서지. 서지를 나눠 써서 줄어든 정도다
    distribution: dict[str, int]  # 묶음 이름마다 책(종) 수
    per_library: list[tuple[str, int, int]]  # (기관 이름, 기관 도서, 사본)
    database_bytes: int


async def summarize(session: AsyncSession) -> Summary:
    libraries, library_books, holdings, unique, size = (await session.execute(_TOTALS)).one()
    distribution = {name: 0 for name, _, _ in SPREAD}
    for holders, books in await session.execute(_SPREAD):
        for name, low, high in SPREAD:
            if holders >= low and (high is None or holders <= high):
                distribution[name] += books
    per_library = [tuple(row) for row in await session.execute(_PER_LIBRARY)]
    ratio = library_books / unique if unique else 0.0
    return Summary(
        libraries, library_books, holdings, unique, ratio, distribution, per_library, size
    )


def print_summary(summary: Summary) -> None:
    print(
        f"기관 {summary.libraries:,}곳, 기관 도서 {summary.library_books:,}건, "
        f"사본 {summary.holdings:,}권, 고유 공식 서지 {summary.unique_books:,}건."
    )
    print(f"기관 도서 / 고유 서지 = {summary.ratio:.2f}")
    spread = ", ".join(f"{name} {books:,}종" for name, books in summary.distribution.items())
    print(f"책 한 종을 가진 기관 수: {spread}")
    for name, library_books, holdings in summary.per_library:
        print(f"  {name}: 기관 도서 {library_books:,}건, 사본 {holdings:,}권")
    print(f"DB 크기 {summary.database_bytes / 1024 / 1024:.1f}MB")


async def execute(session: AsyncSession, *, allowed: str = BENCH_DATABASE) -> int:
    try:
        await check_database(session, allowed)
    except WrongDatabaseError as exc:
        print(str(exc).replace("싣습니다. 쓰지 않았습니다.", "요약합니다."), file=sys.stderr)
        return EXIT_PRECONDITION
    print_summary(await summarize(session))
    return EXIT_OK


async def run() -> int:
    engine = create_async_engine(
        bench_url(get_settings().database_url),
        poolclass=NullPool,
        connect_args={"timeout": CONNECT_TIMEOUT_SECONDS},
    )
    try:
        async with AsyncSession(engine) as session:
            return await execute(session)
    except (OSError, TimeoutError, DBAPIError) as exc:
        print(f"벤치용 DB에 연결할 수 없습니다 ({type(exc).__name__}). {DB_HINT}", file=sys.stderr)
        return EXIT_PRECONDITION
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(run()))
