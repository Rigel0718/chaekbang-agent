"""벤치 평가 셋이 함께 쓰는 틀: 벤치용 DB 확인, 평가 기관, 기준일, 남은 행 세기.

- 벤치용 DB(`chaekbang_bench`)에만 접속한다. 접속하자마자 이름을 묻고(`check_database`) 다르면
  아무것도 읽거나 쓰지 않고 멈춘다.
- 평가 기관은 일원1동 `11134717`과 글혜윰 `148075` 둘뿐이다(창5동은 채우기가 남았다).
- 오늘은 가상 회원 파일(`evals/bench/data/members.json`)의 기준일, 지금은 그날 기관 시간대
  14:00이다.
- 평가 하나는 되돌리는 세션 하나 안에서 돈다. 끝난 뒤 새 연결로 평가 기관의 실행 기록·대화 세션·
  큐레이션·구매 요청서·희망도서 행을 다시 세어 시작 전과 같은지 본다.
"""

import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core import clock
from app.library.models.circulation import Loan, Member
from evals.bench.common import DATA_DIR as BENCH_DATA_DIR
from evals.bench.embed import bench_libraries
from evals.bench.load import BENCH_DATABASE, check_database
from evals.bench.members import TYPES_NAME

EVAL_CODES = ("11134717", "148075")
LIBRARY_NAMES = {"11134717": "일원1동", "148075": "글혜윰"}
MEMBERS_FILE = BENCH_DATA_DIR / TYPES_NAME
DATA_DIR = Path(__file__).parent / "data"
RUNS_DIR = DATA_DIR / "runs"
LOCAL_HOUR_UTC = 5  # 기관 시간대(한국) 14:00
LEFTOVER_TABLES = ("agent_runs", "chat_sessions", "curations", "purchase_requests", "book_requests")

EXIT_OK = 0
EXIT_FAILED = 1  # 전제 조건, 남은 행, 규칙 위반


class BenchEvalError(Exception):
    """평가 전에 멈춰야 하는 조건. 아무것도 쓰지 않았다."""


@dataclass(frozen=True)
class Basis:
    """가상 회원 파일의 기준일과 씨앗 값, 기관마다 회원번호 → 유형."""

    seed: int
    today: date
    member_types: dict[str, dict[str, str]]

    @property
    def now(self) -> datetime:
        return datetime.combine(self.today, time(LOCAL_HOUR_UTC), tzinfo=UTC)

    def head(self) -> str:
        return f"기준일 {self.today.isoformat()}, 씨앗 값 {self.seed}"


def read_basis(path: Path = MEMBERS_FILE) -> Basis:
    if not path.exists():
        raise BenchEvalError(
            f"가상 회원 파일이 없습니다: {path}. `uv run python -m evals.bench.members`로 만드세요"
        )
    body = json.loads(path.read_text(encoding="utf-8"))
    return Basis(
        seed=int(body["seed"]),
        today=date.fromisoformat(body["today"]),
        member_types=body.get("libraries", {}),
    )


def check_codes(codes: Sequence[str]) -> None:
    outside = [code for code in codes if code not in EVAL_CODES]
    if outside:
        raise BenchEvalError(
            f"평가 기관이 아닙니다: {', '.join(outside)}. 평가 기관은 {', '.join(EVAL_CODES)}"
        )


async def eval_libraries(
    session: AsyncSession, codes: Sequence[str] = EVAL_CODES, *, allowed: str = BENCH_DATABASE
) -> dict[str, int]:
    """평가 기관 코드 → 기관 id. 벤치용 DB가 아니거나 기관·회원이 없으면 멈춘다."""
    check_codes(codes)
    await check_database(session, allowed)
    known = await bench_libraries(session)
    missing = [code for code in codes if code not in known]
    if missing:
        raise BenchEvalError(f"벤치용 DB에 없는 평가 기관입니다: {', '.join(missing)}")
    found = {code: known[code] for code in codes}
    for code, library_id in found.items():
        members = await session.scalar(
            select(func.count()).select_from(Member).where(Member.library_id == library_id)
        )
        if not members:
            raise BenchEvalError(
                f"{code}: 회원이 없습니다. `uv run python -m evals.bench.members`로 만드세요"
            )
    return found


async def check_loan_dates(session: AsyncSession, library_ids: Sequence[int], today: date) -> None:
    """기준일 뒤의 대출일이 있으면(다른 기준일로 회원을 만들었으면) 멈춘다."""
    late = await session.scalar(
        select(func.max(Loan.loaned_on)).where(
            Loan.library_id.in_(list(library_ids)), Loan.loaned_on > today
        )
    )
    if late is not None:
        raise BenchEvalError(
            f"기준일 {today.isoformat()} 뒤의 대출({late.isoformat()})이 있습니다. "
            "`uv run python -m evals.bench.members --replace --today YYYY-MM-DD`로 다시 만드세요"
        )


async def leftover_counts(session: AsyncSession, library_ids: Sequence[int]) -> dict[str, int]:
    """평가 기관의 쓰기 대상 테이블 행 수(이름은 코드값)."""
    ids = list(library_ids)
    counts = {}
    for table in LEFTOVER_TABLES:
        counts[table] = await session.scalar(
            text(f"SELECT count(*) FROM {table} WHERE library_id = ANY(:ids)"), {"ids": ids}
        )
    return counts


async def count_fresh(url: str, library_ids: Sequence[int], allowed: str) -> dict[str, int]:
    """새 연결로 센다(평가 트랜잭션 밖)."""
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with AsyncSession(engine) as session:
            await check_database(session, allowed)
            return await leftover_counts(session, library_ids)
    finally:
        await engine.dispose()


def leftover_line(before: dict[str, int], after: dict[str, int]) -> tuple[bool, str]:
    changed = {k: after[k] - before[k] for k in before if after.get(k) != before[k]}
    if not changed:
        return True, "남은 행 0"
    return False, "남은 행 " + ", ".join(f"{k} {v:+d}" for k, v in changed.items())


@contextmanager
def fixed_clock(basis: Basis) -> Iterator[None]:
    """오늘을 기준일로, 지금은 기준일 14:00부터 실제로 흐른 만큼 더한다(실행 시간 기록이 남게)."""
    original_today, original_now = clock.today, clock.now
    started = original_now()
    clock.today = lambda: basis.today  # type: ignore[assignment]
    clock.now = lambda: basis.now + (original_now() - started)  # type: ignore[assignment]
    try:
        yield
    finally:
        clock.today, clock.now = original_today, original_now  # type: ignore[assignment]


def run_dir(kind: str, model: str | None = None) -> Path:
    tail = f"-{model}" if model else ""
    return RUNS_DIR / f"{datetime.now():%Y%m%d-%H%M%S}-{kind}{tail}"
