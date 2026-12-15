"""평가용 도서의 어린이 분류: uv run python -m evals.bench.children

평가 기관 셋의 기관 도서마다 서비스의 어린이 기능(`app/features/children`)을 그대로 부른다.
서비스 규칙을 다시 쓰지 않는다. 채우기(`evals.bench.enrich`) 뒤에 돌린다(분류 원문은
YES24에서 온다).

1. 외부 근거: `service.refresh`. 분류 원문이 어린이 분류이거나 부가기호 첫 자리가 6·7이면
   `external_category`로 저장한다.
2. 별치기호: 사본 청구기호의 별치기호를 서비스의 파일 근거 규칙(`apply_file_row`)으로 읽는다.
   `아`·`유`처럼 규칙의 표기와 완전히 같으면 `import_label`로 저장하고 외부 근거보다 앞선다.
   사본 하나라도 맞으면 어린이 도서다. 기관마다 다른 코드(`MJ`, `CJ` 등)는 근거가 아니다.

벤치 청구기호는 `별치기호 주제분류 도서기호 복본기호`를 공백으로 이은 값이다(`item_call_numbers`).
원본 파일이 없어 첫 토큰이 숫자로 시작하지 않으면 별치기호로 본다.

**벤치용 데이터베이스(`chaekbang_bench`)에만 쓴다.** 외부 호출이 없다. 다시 돌려도 같다.
종료 코드: 0 완료, 1 전제 조건(벤치용 DB가 아님, 평가 기관 없음, DB 연결).
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.features.children import service
from app.features.children.models import Audience, AudienceSource, LibraryBookAudience
from app.features.children.rules import has_children_label
from app.library.models.catalog import Holding, LibraryBook
from app.seed.runner import CONNECT_TIMEOUT_SECONDS, SeedPreconditionError, check_migrations
from evals.bench.common import EXIT_OK, EXIT_PRECONDITION
from evals.bench.embed import bench_libraries
from evals.bench.enrich import EVAL_CODES
from evals.bench.load import BENCH_DATABASE, DB_HINT, WrongDatabaseError, bench_url, check_database


class ChildrenPreconditionError(Exception):
    """실행 전에 멈춰야 하는 조건. 아무것도 쓰지 않았다."""


@dataclass
class LibraryCount:
    code: str
    library_books: int
    children: int
    sources: dict[str, int]  # 근거(`external_category`, `import_label`) → 어린이 도서 수


def separate_mark(call_number: str | None) -> str | None:
    """벤치 청구기호의 별치기호. 첫 토큰이 숫자로 시작하지 않을 때만이고, 없으면 None이다."""
    token = (call_number or "").strip().split(" ", 1)[0]
    if not token or token[0].isdigit():
        return None
    return token


async def apply_marks(session: AsyncSession, library_id: int) -> None:
    """사본 청구기호의 별치기호로 서비스의 파일 근거 규칙을 부른다. 기관 도서마다 한 번이다."""
    rows = await session.execute(
        select(LibraryBook, Holding.call_number)
        .join(Holding, Holding.library_book_id == LibraryBook.id)
        .where(LibraryBook.library_id == library_id)
        .order_by(LibraryBook.id)
    )
    marked: dict[int, tuple[LibraryBook, str]] = {}
    for library_book, call_number in rows.all():
        mark = separate_mark(call_number)
        if library_book.id not in marked and has_children_label(mark, None, None):
            marked[library_book.id] = (library_book, mark)
    for library_book, mark in marked.values():
        await service.apply_file_row(session, library_book, {"separate_mark": mark})
    await session.commit()


async def count(session: AsyncSession, code: str, library_id: int) -> LibraryCount:
    total = await session.scalar(select(func.count()).where(LibraryBook.library_id == library_id))
    rows = await session.execute(
        select(LibraryBookAudience.audience_source, func.count())
        .where(
            LibraryBookAudience.library_id == library_id,
            LibraryBookAudience.audience == Audience.CHILDREN,
        )
        .group_by(LibraryBookAudience.audience_source)
    )
    sources = {
        source.value: 0
        for source in (AudienceSource.EXTERNAL_CATEGORY, AudienceSource.IMPORT_LABEL)
    }
    for source, number in rows.all():
        sources[AudienceSource(source).value] = number
    return LibraryCount(code, total, sum(sources.values()), sources)


async def classify(
    session: AsyncSession,
    *,
    codes: Sequence[str] = EVAL_CODES,
    allowed: str = BENCH_DATABASE,
) -> list[LibraryCount]:
    """평가 기관마다 외부 근거 다음 별치기호 근거로 어린이 도서를 정한다."""
    await check_database(session, allowed)
    known = await bench_libraries(session)
    missing = [code for code in codes if code not in known]
    if missing:
        raise ChildrenPreconditionError(f"벤치용 DB에 없는 평가 기관입니다: {', '.join(missing)}")
    counts: list[LibraryCount] = []
    for code in codes:
        await service.refresh(session, known[code])  # 커밋한다
        await apply_marks(session, known[code])
        counts.append(await count(session, code, known[code]))
    await session.commit()
    return counts


def print_counts(counts: list[LibraryCount]) -> None:
    print("평가용 도서 어린이 분류")
    for row in counts:
        sources = ", ".join(f"{name} {number:,}" for name, number in row.sources.items())
        print(f"- {row.code}: 기관 도서 {row.library_books:,}, 어린이 {row.children:,} ({sources})")


async def execute(
    session: AsyncSession, *, codes: Sequence[str] = EVAL_CODES, allowed: str = BENCH_DATABASE
) -> int:
    try:
        counts = await classify(session, codes=codes, allowed=allowed)
    except (WrongDatabaseError, ChildrenPreconditionError) as exc:
        await session.rollback()
        print(str(exc), file=sys.stderr)
        return EXIT_PRECONDITION
    print_counts(counts)
    return EXIT_OK


async def run() -> int:
    settings = get_settings()
    engine = create_async_engine(
        bench_url(settings.database_url),
        poolclass=NullPool,
        connect_args={"timeout": CONNECT_TIMEOUT_SECONDS},
    )
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            await check_database(session)
            await check_migrations(await session.connection())
            await session.commit()
            return await execute(session)
    except (WrongDatabaseError, SeedPreconditionError) as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_PRECONDITION
    except (OSError, TimeoutError, DBAPIError) as exc:
        print(f"벤치용 DB에 연결할 수 없습니다 ({type(exc).__name__}). {DB_HINT}", file=sys.stderr)
        return EXIT_PRECONDITION
    finally:
        await engine.dispose()


def main(argv: list[str]) -> int:
    argparse.ArgumentParser(description="평가용 도서 어린이 분류(외부 근거, 별치기호)").parse_args(
        argv
    )
    return asyncio.run(run())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
