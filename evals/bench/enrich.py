"""평가용 도서의 공식 서지를 YES24·카카오로 채운다.

    uv run python -m evals.bench.enrich --dry-run
    uv run python -m evals.bench.enrich --max-calls N

실제 도서관 평가(`prepare-bench-eval-collections`)의 첫 걸음이다. 평가 기관 셋이 소장한
공식 서지마다 YES24 상품 상세와 카카오 ISBN 검색을 한 번씩 부르고, 서비스 채움의 합치기
(`sources.merge`)로 고른 값을 벤치 공식 서지에 덮어쓴다. 정보나루는 부르지 않고, 그 자리에는
벤치 공식 서지에 이미 있는 값(정보나루 도서 목록에서 온 값)을 넣는다. 그래서 필드별 우선순위가
서비스와 같고 소개는 YES24 → 카카오다.

- **벤치용 데이터베이스(`chaekbang_bench`)에만 쓴다.** 서비스 채움은 이미 있는 공식 서지를
  고치지 않으므로 이 실행은 서비스 경로가 아니다. 공식 서지의 id는 그대로이고 기여자와 시리즈
  키를 다시 만든다.
- 소장 도서가 적은 기관부터, 기관 안에서는 ISBN 순서로 간다. 앞 기관에서 처리한 ISBN은 다시
  부르지 않는다.
- ISBN마다 처리 결과를 공식 서지 커밋 뒤에 상태 파일(`data/enrich/state.jsonl`)에 붙인다.
  다시 돌리면 처리한 ISBN을 건너뛴다. 받은 서지 값은 파일에 남기지 않는다.
- `--max-calls N`: 두 출처 호출의 합이 N을 넘지 않는다. ISBN 하나는 호출 둘이라 나누지 않는다.
- 외부가 한도 초과·인증 실패·장애를 돌려주면 그 ISBN을 남기고 멈춘다.

종료 코드: 0 남은 ISBN 없음, 1 전제 조건(키 없음, 벤치용 DB가 아님, 평가 기관 없음, DB 연결),
2 호출 상한이나 외부 장애로 덜 처리하고 멈춤.
"""

import argparse
import asyncio
import json
import sys
import time
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.central.contributors import sync_contributors
from app.central.external.data4library.parsing import Data4LibraryRecord
from app.central.external.http import SourceStopped
from app.central.external.kakao import definitions as kakao_definitions
from app.central.external.kakao.client import KakaoClient, get_documents_by_isbn
from app.central.external.kakao.parsing import KakaoRecord
from app.central.external.yes24 import definitions as yes24_definitions
from app.central.external.yes24.client import Yes24Client
from app.central.external.yes24.goods import get_items_by_isbn
from app.central.external.yes24.parsing import Yes24Item
from app.central.models import Book
from app.central.official_books import series_keys
from app.central.sources import OfficialValues, merge
from app.core.config import Settings, get_settings
from app.library.models.catalog import LibraryBook
from app.library.services.author_keys import rebuild_author_keys
from app.seed.runner import CONNECT_TIMEOUT_SECONDS, SeedPreconditionError, check_migrations
from evals.bench.common import DATA_DIR, EXIT_OK, EXIT_PRECONDITION, EXIT_STOPPED
from evals.bench.embed import bench_libraries
from evals.bench.load import BENCH_DATABASE, DB_HINT, WrongDatabaseError, bench_url, check_database

# 평가 기관(도서관 정보나루 코드). 실행이 소장 도서가 적은 기관부터 줄 세운다.
EVAL_CODES = ("11134717", "148075", "711318")
STATE_NAME = "enrich/state.jsonl"
CALLS_PER_ISBN = 2  # YES24 하나, 카카오 하나
SECONDS_PER_ISBN = 0.5  # 미리 보기의 어림(두 출처 0.2초 간격 + 응답 시간)
KEY_NAMES = ("YES24_API_KEY", "KAKAO_REST_API_KEY")


class Outcome(StrEnum):
    ENRICHED = "enriched"  # 공식 서지를 고쳤다
    UNCHANGED = "unchanged"  # 합친 값이 지금과 같다
    NO_SOURCE = "no_source"  # 두 출처 모두 같은 ISBN의 결과가 없다


class EnrichPreconditionError(Exception):
    """실행 전에 멈춰야 하는 조건. 외부를 부르지 않았다."""


@dataclass
class Target:
    code: str
    library_id: int
    isbns: list[str]  # 이 기관에서 처음 나오는 ISBN(앞 기관과 겹치는 것은 빠진다)


@dataclass
class EnrichReport:
    calls: dict[str, int] = field(default_factory=lambda: {"yes24": 0, "kakao": 0})
    outcomes: dict[str, int] = field(default_factory=lambda: {o.value: 0 for o in Outcome})
    remaining: dict[str, int] = field(default_factory=dict)  # 기관 코드 → 남은 ISBN
    stopped: str | None = None  # 멈춘 사유(`max_calls` 또는 `<출처>: <사유>`)
    seconds: float = 0.0

    @property
    def processed(self) -> int:
        return sum(self.outcomes.values())

    @property
    def left(self) -> int:
        return sum(self.remaining.values())


# --- 대상과 상태 ---


async def eval_targets(session: AsyncSession, codes: Sequence[str], done: set[str]) -> list[Target]:
    """평가 기관마다 처리할 ISBN. 기관 도서 수가 적은 기관부터, 기관 안에서는 ISBN 순서."""
    known = await bench_libraries(session)
    missing = [code for code in codes if code not in known]
    if missing:
        raise EnrichPreconditionError(f"벤치용 DB에 없는 평가 기관입니다: {', '.join(missing)}")
    sizes = {
        code: await session.scalar(
            select(func.count()).where(LibraryBook.library_id == known[code])
        )
        for code in codes
    }
    seen = set(done)
    targets: list[Target] = []
    for code in sorted(codes, key=lambda c: (sizes[c], c)):
        isbns = await session.scalars(
            select(Book.isbn)
            .join(LibraryBook, LibraryBook.book_id == Book.id)
            .where(LibraryBook.library_id == known[code])
            .distinct()
            .order_by(Book.isbn)
        )
        fresh = [isbn for isbn in isbns if isbn not in seen]
        seen.update(fresh)
        targets.append(Target(code, known[code], fresh))
    return targets


def read_state(path: Path) -> set[str]:
    """처리한 ISBN. 마지막 줄이 반쯤 쓰였으면 그 줄은 처리하지 않은 것으로 본다."""
    if not path.exists():
        return set()
    done: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            done.add(json.loads(line)["isbn"])
        except (json.JSONDecodeError, KeyError):
            continue
    return done


def append_state(path: Path, isbn: str, outcome: Outcome, *, yes24: bool, kakao: bool) -> None:
    """처리 결과 한 줄. 받은 서지 값은 넣지 않는다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "isbn": isbn,
        "outcome": outcome.value,
        "yes24": yes24,
        "kakao": kakao,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(row, ensure_ascii=False) + "\n")


# --- 합치기와 덮어쓰기 ---


def bench_record(book: Book) -> Data4LibraryRecord:
    """벤치 공식 서지에 있는 값(정보나루 도서 목록에서 왔다)을 정보나루 자리에 넣을 레코드로."""
    return Data4LibraryRecord(
        isbn13=book.isbn,
        title=book.title,
        subtitle=book.subtitle,
        author=book.author,
        publisher=book.publisher,
        published_date=book.published_date,
        kdc=book.kdc,
        category=book.kdc_name,
        addition_symbol=book.addition_symbol,
        volume=book.volume,
        description=book.description,
    )


def official_columns(values: OfficialValues) -> dict[str, Any]:
    """`official_books.create_official`이 넣는 열과 같은 열(isbn 빼고). 테스트가 둘을 비교한다."""
    return {
        "title": values.title,
        "author": values.author,
        "publisher": values.publisher,
        "published_date": values.published_date,
        "list_price": values.list_price,
        "kdc": values.kdc,
        "kdc_name": values.kdc_name,
        "cover_url": values.cover_url,
        "description": values.description,
        "subtitle": values.subtitle,
        "table_of_contents": values.table_of_contents,
        "series_name": values.series_name,
        "series_keys": series_keys(values.series_names),
        "addition_symbol": values.addition_symbol,
        "volume": values.volume,
        "external_source": values.source,
        "field_sources": values.field_sources,
        "external_url": values.url,
        "external_category": values.category,
    }


async def overwrite_official(session: AsyncSession, book: Book, values: OfficialValues) -> bool:
    """벤치 공식 서지를 합친 값으로 고친다(id 그대로). 같은 값이면 쓰지 않고 False다.

    고치면 기여자를 서비스 규칙으로 다시 만든다. 커밋은 부르는 쪽이 한다.
    """
    columns = official_columns(values)
    if all(getattr(book, name) == value for name, value in columns.items()):
        return False
    await session.execute(update(Book).where(Book.id == book.id).values(**columns))
    await session.refresh(book)
    await sync_contributors(session, book)
    return True


async def apply_results(
    session: AsyncSession,
    book: Book,
    items: Sequence[Yes24Item],
    documents: Sequence[KakaoRecord],
) -> tuple[Outcome, bool, bool]:
    """ISBN 하나의 두 출처 결과로 공식 서지를 고친다. (결과, YES24에 같은 ISBN 결과, 카카오에).

    두 출처 모두 같은 ISBN의 결과가 없으면 고치지 않는다(다른 ISBN의 결과만 온 경우도 같다).
    """
    isbn = book.isbn
    has_yes24 = any(item.isbn13 == isbn for item in items)
    has_kakao = any(document.isbn13 == isbn for document in documents)
    if not (has_yes24 or has_kakao):
        return Outcome.NO_SOURCE, False, False
    merged = merge(isbn, [bench_record(book)], documents, items)
    if not isinstance(merged, OfficialValues):  # 도서명·저자를 어디서도 얻지 못함
        return Outcome.NO_SOURCE, has_yes24, has_kakao
    changed = await overwrite_official(session, book, merged)
    return (Outcome.ENRICHED if changed else Outcome.UNCHANGED), has_yes24, has_kakao


async def enrich(
    session: AsyncSession,
    yes24: Yes24Client,
    kakao: KakaoClient,
    state_path: Path,
    *,
    max_calls: int,
    codes: Sequence[str] = EVAL_CODES,
    allowed: str = BENCH_DATABASE,
) -> EnrichReport:
    """평가 기관의 공식 서지를 채운다. 상한이나 외부 장애에서 멈춘다."""
    await check_database(session, allowed)
    started = time.perf_counter()
    report = EnrichReport()
    targets = await eval_targets(session, codes, read_state(state_path))
    await session.commit()
    report.remaining = {target.code: len(target.isbns) for target in targets}
    for target in targets:
        for isbn in target.isbns:
            if sum(report.calls.values()) + CALLS_PER_ISBN > max_calls:
                report.stopped = "max_calls"
                break
            book = await session.scalar(select(Book).where(Book.isbn == isbn))
            await session.commit()  # 외부 호출 전에 트랜잭션을 끝낸다
            try:
                report.calls["yes24"] += 1
                items = await get_items_by_isbn(yes24, isbn)
                report.calls["kakao"] += 1
                documents = await get_documents_by_isbn(kakao, isbn)
            except SourceStopped as exc:
                report.stopped = f"{exc.source}: {exc.reason.value}"
                break
            outcome, has_yes24, has_kakao = await apply_results(session, book, items, documents)
            await session.commit()
            append_state(state_path, isbn, outcome, yes24=has_yes24, kakao=has_kakao)
            report.outcomes[outcome.value] += 1
            report.remaining[target.code] -= 1
        if report.stopped:
            break
    report.seconds = time.perf_counter() - started
    return report


async def preview(
    session: AsyncSession,
    state_path: Path,
    *,
    codes: Sequence[str] = EVAL_CODES,
    allowed: str = BENCH_DATABASE,
) -> EnrichReport:
    """남은 ISBN을 센다. 외부를 부르지 않는다."""
    await check_database(session, allowed)
    targets = await eval_targets(session, codes, read_state(state_path))
    await session.rollback()
    return EnrichReport(remaining={target.code: len(target.isbns) for target in targets})


# --- 실행 ---


def source_keys(settings: Settings) -> tuple[str, str] | None:
    """(YES24 키, 카카오 키). 하나라도 없으면 빠진 이름을 알리고 None이다. 값은 출력하지 않는다."""
    keys = (settings.yes24_api_key, settings.kakao_rest_api_key)
    values = [key.get_secret_value() if key else "" for key in keys]
    missing = [name for name, value in zip(KEY_NAMES, values, strict=True) if not value]
    if missing:
        print(f"{', '.join(missing)}가 없습니다. .env에 설정하세요.", file=sys.stderr)
        return None
    return values[0], values[1]


Clients = Callable[[str, str], AbstractAsyncContextManager[tuple[Yes24Client, KakaoClient]]]


@asynccontextmanager
async def real_clients(
    yes24_key: str, kakao_key: str
) -> AsyncIterator[tuple[Yes24Client, KakaoClient]]:
    settings = get_settings()
    async with (
        httpx.AsyncClient(
            base_url=settings.yes24_base_url,
            timeout=yes24_definitions.REQUEST_TIMEOUT_SECONDS,
        ) as yes24_http,
        httpx.AsyncClient(
            base_url=settings.kakao_base_url,
            timeout=kakao_definitions.REQUEST_TIMEOUT_SECONDS,
        ) as kakao_http,
    ):
        yield Yes24Client(yes24_http, yes24_key), KakaoClient(kakao_http, kakao_key)


def print_preview(report: EnrichReport) -> None:
    left = report.left
    print("평가용 도서 채우기 미리 보기 (외부 호출 없음)")
    for code, count in report.remaining.items():
        print(f"- {code}: 남은 ISBN {count:,}")
    print(f"남은 ISBN {left:,} → 예상 호출 YES24 {left:,}, 카카오 {left:,} (합 {left * 2:,})")
    hours = left * SECONDS_PER_ISBN / 3600
    print(f"예상 시간 약 {hours:.1f}시간 (한도: YES24 하루 2만 번, 카카오 하루 3만 번)")


def print_report(report: EnrichReport, author_key_diff: int | None) -> None:
    outcomes = ", ".join(f"{name} {count:,}" for name, count in report.outcomes.items())
    print(f"처리 {report.processed:,} ({outcomes}), {report.seconds:.0f}초")
    print(f"호출 YES24 {report.calls['yes24']:,}, 카카오 {report.calls['kakao']:,}")
    for code, count in report.remaining.items():
        print(f"- {code}: 남은 ISBN {count:,}")
    if author_key_diff is not None:
        print(f"기관 도서 저자 키 차이 {author_key_diff:,}건 (0이어야 한다)")
    if report.stopped == "max_calls":
        print("호출 상한에 닿아 멈췄습니다. 다시 승인받은 수로 이어서 돌리세요.", file=sys.stderr)
    elif report.stopped:
        print(f"외부 오류로 멈췄습니다({report.stopped}). 남은 ISBN은 그대로다.", file=sys.stderr)


async def execute(
    session: AsyncSession,
    *,
    data_dir: Path = DATA_DIR,
    dry_run: bool = False,
    max_calls: int = 0,
    settings: Settings | None = None,
    clients: Clients = real_clients,
    codes: Sequence[str] = EVAL_CODES,
    allowed: str = BENCH_DATABASE,
) -> int:
    """미리 보기나 채우기를 돌리고 종료 코드를 돌려준다."""
    state_path = data_dir / STATE_NAME
    try:
        if dry_run:
            print_preview(await preview(session, state_path, codes=codes, allowed=allowed))
            return EXIT_OK
        keys = source_keys(settings or get_settings())
        if keys is None:
            return EXIT_PRECONDITION
        await check_database(session, allowed)
        async with clients(*keys) as (yes24, kakao):
            report = await enrich(
                session, yes24, kakao, state_path, max_calls=max_calls, codes=codes, allowed=allowed
            )
    except (WrongDatabaseError, EnrichPreconditionError) as exc:
        await session.rollback()
        print(str(exc), file=sys.stderr)
        return EXIT_PRECONDITION
    diff = None
    if report.outcomes[Outcome.ENRICHED.value]:
        diff, _ = await rebuild_author_keys(session, write=False)
        await session.rollback()
    print_report(report, diff)
    if report.stopped or report.left:
        return EXIT_STOPPED
    return EXIT_OK


async def run(args: argparse.Namespace) -> int:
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
            return await execute(
                session, data_dir=args.data_dir, dry_run=args.dry_run, max_calls=args.max_calls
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
    parser = argparse.ArgumentParser(description="평가용 도서의 공식 서지를 YES24·카카오로 채운다")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="상태 파일 폴더")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--dry-run", action="store_true", help="남은 ISBN과 예상 호출 수만(외부 호출 없음)"
    )
    mode.add_argument(
        "--max-calls", type=int, metavar="N", help="두 출처 호출 합의 상한(승인받은 수를 넣는다)"
    )
    args = parser.parse_args(argv)
    if args.max_calls is not None and args.max_calls < CALLS_PER_ISBN:
        parser.error(f"--max-calls는 {CALLS_PER_ISBN} 이상이어야 합니다")
    return args


def main(argv: list[str]) -> int:
    return asyncio.run(run(parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
