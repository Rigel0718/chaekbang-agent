"""운영자: 운영자 현황판(`/ui/operator/`)에 로그인할 운영자 계정을 만든다.

    uv run python scripts/create_operator.py --login-id ops

비밀번호는 실행 중에 두 번 입력받는다(화면에 보이지 않는다). 인자·환경변수·`.env`에서 읽지 않고
출력하지 않는다. 같은 아이디가 이미 있으면 아무것도 쓰지 않고 끝난다. 계정을 만들거나 고치는 API는
없다. 이 스크립트가 유일한 길이다.

종료 코드: 0 성공, 1 인자·DB·마이그레이션·겹침·비밀번호 문제(아무것도 쓰지 않는다).
"""

import argparse
import asyncio
import getpass
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.exc import DBAPIError  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.errors import ConflictError  # noqa: E402
from app.operator.services.auth import create_operator, ensure_available  # noqa: E402
from app.seed.runner import SeedPreconditionError, check_migrations  # noqa: E402

EXIT_OK = 0
EXIT_FAILED = 1
CONNECT_TIMEOUT_SECONDS = 5
MIN_PASSWORD_LENGTH = 8

Prompt = Callable[[str], str]


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # 사용법 한 줄 + 종료 코드 1
        self.print_usage(sys.stderr)
        print(f"인자가 맞지 않습니다: {message}", file=sys.stderr)
        sys.exit(EXIT_FAILED)


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = _Parser(description="운영자 계정을 만든다")
    parser.add_argument("--login-id", required=True, help="로그인 아이디 (겹치면 안 된다)")
    args = parser.parse_args(argv)
    args.login_id = args.login_id.strip()
    if not args.login_id:
        parser.error("--login-id는 비울 수 없습니다")
    return args


class PasswordError(Exception):
    pass


def read_password(prompt: Prompt, login_id: str) -> str:
    """두 번 받아 같고 8자 이상이면 돌려준다. 다시 묻지 않는다. 메시지에 입력값을 넣지 않는다."""
    first = prompt(f"{login_id} 비밀번호: ")
    if len(first) < MIN_PASSWORD_LENGTH:
        raise PasswordError(f"{login_id} 비밀번호는 {MIN_PASSWORD_LENGTH}자 이상이어야 합니다.")
    if prompt(f"{login_id} 비밀번호 확인: ") != first:
        raise PasswordError(f"{login_id} 비밀번호 확인이 첫 입력과 다릅니다.")
    return first


async def run(args: argparse.Namespace, database_url: str, prompt: Prompt = getpass.getpass) -> int:
    engine = create_async_engine(
        database_url, poolclass=NullPool, connect_args={"timeout": CONNECT_TIMEOUT_SECONDS}
    )
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            await check_migrations(await session.connection())
            # 비밀번호를 다 넣은 뒤에 실패하지 않게 겹침을 먼저 본다.
            await ensure_available(session, args.login_id)
            await session.rollback()
            password = read_password(prompt, args.login_id)
            await create_operator(session, args.login_id, password)
    except (SeedPreconditionError, ConflictError, PasswordError) as exc:
        print(getattr(exc, "message", None) or str(exc), file=sys.stderr)
        return EXIT_FAILED
    except (OSError, TimeoutError, DBAPIError) as exc:
        print(
            f"DB에 연결할 수 없습니다 ({type(exc).__name__}). "
            "DB가 떠 있는지, DATABASE_URL이 맞는지 확인하세요.",
            file=sys.stderr,
        )
        return EXIT_FAILED
    finally:
        await engine.dispose()

    print(f"운영자 계정을 만들었습니다: {args.login_id}")
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    return asyncio.run(run(args, get_settings().database_url))


if __name__ == "__main__":
    sys.exit(main())
