"""운영자용 전국 인기 순위 갱신: uv run python scripts/refresh_popular_books.py [--status]

도서관 정보나루의 인기대출도서(최근 365일, 전체와 어린이 2,000위까지)를 받아 저장된 순위를 통째로
바꾼다. 정보나루를 두 번 부르고 LIBRARY_BIGDATA_KEY가 있어야 한다. 보통은 운영자 현황판의
[최신 인기 도서로 갱신] 버튼을 쓰고, 화면을 쓸 수 없을 때 이것을 돌린다.
실패하면 이전 순위가 그대로 남는다. 스스로 다시 부르지 않으니 사람이 다시 돌린다.
`--status`는 정보나루를 부르지 않고 저장된 권수와 받은 날짜만 출력한다(키가 없어도 된다).
종료 코드: 0 완료, 1 전제 조건·인자·키·저장 문제·이미 갱신 중, 2 외부 장애나 모자란 응답.
"""

import argparse
import asyncio
import sys
from pathlib import Path

import httpx
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.central.external.data4library import definitions as data4library  # noqa: E402
from app.central.external.data4library.client import Data4LibraryClient  # noqa: E402
from app.central.external.http import SourceStopped  # noqa: E402
from app.central.models import LoanAgeGroup  # noqa: E402
from app.central.popular_loans import (  # noqa: E402
    GroupStatus,
    RefreshRunning,
    TooFewBooks,
    refresh,
    status,
)
from app.core import clock  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.seed.runner import (  # noqa: E402
    CONNECT_TIMEOUT_SECONDS,
    SeedPreconditionError,
    check_migrations,
)

EXIT_OK = 0
EXIT_PRECONDITION = 1
EXIT_STOPPED = 2
KEPT = "이전 순위는 그대로입니다."
GROUP_LABELS = {LoanAgeGroup.ALL: "전체", LoanAgeGroup.CHILDREN: "어린이"}


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        print(message, file=sys.stderr)
        raise SystemExit(EXIT_PRECONDITION)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = _Parser(description="정보나루 전국 인기대출도서 순위를 새로 받아 바꾼다")
    parser.add_argument(
        "--status", action="store_true", help="정보나루를 부르지 않고 저장된 순위의 상태만 출력"
    )
    return parser.parse_args(argv)


def _line(group: GroupStatus) -> str:
    return f"{GROUP_LABELS[group.age_group]}: {group.count}권, 받은 날짜 {group.received_on}"


async def show_status(session: AsyncSession) -> int:
    groups = await status(session)
    if not groups:
        print("저장된 전국 인기 순위가 없습니다.")
    for group in groups:
        print(f"{_line(group)} ({(clock.today() - group.received_on).days}일 지남)")
    return EXIT_OK


async def execute(session: AsyncSession, client: Data4LibraryClient) -> int:
    """갱신하고 결과를 출력한 뒤 종료 코드를 돌려준다."""
    try:
        groups = await refresh(session, client)
    except RefreshRunning:
        print(f"다른 갱신이 이미 받는 중입니다. {KEPT}", file=sys.stderr)
        return EXIT_PRECONDITION
    except SourceStopped as exc:
        print(f"중단: {exc.source} {exc.reason.value}. {KEPT}", file=sys.stderr)
        return EXIT_STOPPED
    except TooFewBooks as exc:
        label = GROUP_LABELS[exc.age_group]
        print(f"중단: {label} 순위의 응답이 {exc.count}권뿐입니다. {KEPT}", file=sys.stderr)
        return EXIT_STOPPED
    except DBAPIError as exc:
        print(f"순위를 저장하지 못했습니다 ({type(exc).__name__}). {KEPT}", file=sys.stderr)
        return EXIT_PRECONDITION
    for group in groups:
        print(_line(group))
    return EXIT_OK


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    key = settings.library_bigdata_key.get_secret_value() if settings.library_bigdata_key else ""
    if not key and not args.status:
        print(
            "LIBRARY_BIGDATA_KEY가 없습니다. .env에 설정하세요 (.env.example 참고).",
            file=sys.stderr,
        )
        return EXIT_PRECONDITION

    engine = create_async_engine(
        settings.database_url,
        poolclass=NullPool,
        connect_args={"timeout": CONNECT_TIMEOUT_SECONDS},
    )
    try:
        async with (
            AsyncSession(engine, expire_on_commit=False) as session,
            httpx.AsyncClient(
                base_url=settings.data4library_base_url,
                timeout=data4library.REQUEST_TIMEOUT_SECONDS,
            ) as http,
        ):
            await check_migrations(await session.connection())
            await session.commit()
            if args.status:
                return await show_status(session)
            return await execute(session, Data4LibraryClient(http, key))
    except SeedPreconditionError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_PRECONDITION
    except (OSError, TimeoutError, DBAPIError) as exc:
        print(
            f"DB에 연결할 수 없습니다 ({type(exc).__name__}). "
            "`docker compose up -d db`로 DB를 실행했는지, DATABASE_URL이 맞는지 확인하세요.",
            file=sys.stderr,
        )
        return EXIT_PRECONDITION
    finally:
        await engine.dispose()


def main() -> int:
    return asyncio.run(run(parse_args(sys.argv[1:])))


if __name__ == "__main__":
    sys.exit(main())
