"""고른 도서관의 소장 도서를 받는다: uv run python -m evals.bench.fetch --max-calls N [--stage s]

도서관마다 처음부터 끝 쪽까지 받아 `data/items/<도서관 코드>.jsonl`(한 줄이 책 한 종)에 붙이고,
`<도서관 코드>.state.json`에 전체 건수, 받은 쪽 수, 다 받음 여부를 적는다. 쪽 하나를 파일에 붙인
뒤에 상태를 고친다. 표지 주소는 응답 해석에서 버려 파일에 없다.

- `--max-calls`는 꼭 넣는다(승인받은 호출 수). 닿으면 받은 쪽을 남기고 멈춘다.
- 다시 실행하면 다 받은 도서관은 부르지 않고, 받다 만 도서관은 다음 쪽부터 이어 받는다.
- 이어 받는 도중 전체 건수(또는 쪽 크기)가 달라지면 그 도서관만 처음부터 다시 받는다. 등록일이
  최신인 것부터 와서 새 책이 앞에 끼어들면 쪽 경계가 밀리기 때문이다.
- `--skip <도서관 코드>`: 그 도서관을 건너뛴다(여러 번 쓸 수 있다). 한 도서관이 계속 실패해
  뒤의 도서관을 막을 때 쓴다. 건너뛴 도서관은 다 받음이 아니라서 실리지 않는다.
- `--dry-run`: 남은 도서관과 남은 예상 호출 수만 출력한다. 외부를 부르지 않는다.

종료 코드: 0 고른 도서관을 모두 다 받음, 1 전제 조건(키 없음, 고른 결과 없음, 호출 상한 없음),
2 호출 상한이나 외부 장애로 덜 받고 멈춤.
"""

import argparse
import asyncio
import json
import math
import sys
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from app.central.external.data4library.client import library_items
from app.central.external.data4library.definitions import ITEM_PAGE_SIZE
from app.central.external.data4library.parsing import ItemPage
from app.central.external.http import SourceStopped
from evals.bench.common import (
    DATA_DIR,
    DEFAULT_STAGE,
    EXIT_OK,
    EXIT_PRECONDITION,
    EXIT_STOPPED,
    ITEMS_NAME,
    KEY_NAME,
    api_key,
    data4library,
    plan_name,
    read_json,
    write_json,
)

PageFetcher = Callable[[str, int], Awaitable[ItemPage]]


@dataclass
class State:
    """도서관 하나의 받기 상태. 이름은 싣기가 기관 이름을 만들 때 쓴다."""

    code: str
    name: str
    page_size: int
    total: int | None = None  # 외부가 알려 준 전체 건수(종). 첫 쪽을 받기 전에는 모른다
    pages: int = 0
    items: int = 0
    done: bool = False


@dataclass(frozen=True)
class FetchResult:
    exit_code: int
    calls: int


def items_file(items_dir: Path, code: str) -> Path:
    return items_dir / f"{code}.jsonl"


def state_file(items_dir: Path, code: str) -> Path:
    return items_dir / f"{code}.state.json"


def load_state(items_dir: Path, code: str) -> State | None:
    path = state_file(items_dir, code)
    return State(**read_json(path)) if path.exists() else None


def is_done(items_dir: Path, code: str) -> bool:
    """끝 쪽까지 받았는지. 시작하지 않은 도서관은 상태 파일이 없고 다 받은 것이 아니다."""
    state = load_state(items_dir, code)
    return state is not None and state.done


def planned(plan_path: Path) -> list[dict[str, Any]]:
    return read_json(plan_path)["libraries"]


def _pages(total: int, page_size: int) -> int:
    return math.ceil(total / page_size)


def remaining_calls(
    plan_path: Path, items_dir: Path, page_size: int, *, skip: frozenset[str] = frozenset()
) -> tuple[int, int]:
    """(남은 도서관 수, 남은 예상 호출 수). 첫 쪽을 받은 도서관은 실제 전체 건수로 센다.

    건너뛸 도서관은 세지 않는다.
    """
    libraries = calls = 0
    for row in planned(plan_path):
        if row["code"] in skip:
            continue
        state = load_state(items_dir, row["code"])
        if state is not None and state.done:
            continue
        libraries += 1
        if state is None or state.total is None or state.page_size != page_size:
            calls += max(1, _pages(row["book_count"], page_size))
        else:
            calls += max(1, _pages(state.total, page_size) - state.pages)
    return libraries, calls


def _keep_lines(path: Path, count: int) -> None:
    """파일을 상태가 아는 줄 수로 맞춘다(쪽을 붙인 뒤 상태를 고치기 전에 멈춘 경우)."""
    if not path.exists():
        return
    if count == 0:
        path.unlink()
        return
    with path.open(encoding="utf-8") as file:
        lines = file.readlines()
    if len(lines) > count:
        path.write_text("".join(lines[:count]), encoding="utf-8")


def _append(path: Path, items: tuple[dict[str, Any], ...]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        for item in items:
            file.write(json.dumps(item, ensure_ascii=False) + "\n")


def _save(items_dir: Path, state: State) -> None:
    write_json(state_file(items_dir, state.code), asdict(state))


async def fetch_items(
    fetch_page: PageFetcher,
    plan_path: Path,
    items_dir: Path,
    *,
    max_calls: int,
    page_size: int = ITEM_PAGE_SIZE,
    skip: frozenset[str] = frozenset(),
) -> FetchResult:
    """고른 순서대로 받는다. 호출 상한이나 외부 장애에서 받은 쪽을 남기고 멈춘다.

    `skip`의 도서관은 부르지 않고 파일과 상태도 건드리지 않는다(다 받음이 아닌 채로 남는다).
    """
    calls = 0
    skipped = 0
    for row in planned(plan_path):
        code = row["code"]
        if code in skip:
            skipped += 1
            continue
        state = load_state(items_dir, code)
        if state is not None and state.done:
            continue
        if state is None or state.page_size != page_size:
            state = State(code=code, name=row["name"], page_size=page_size)
        path = items_file(items_dir, code)
        _keep_lines(path, state.items)
        while not state.done:
            if calls >= max_calls:
                print(f"호출 상한 {max_calls}회에 닿아 멈춥니다. 받은 쪽은 남았습니다.")
                return FetchResult(EXIT_STOPPED, calls)
            calls += 1
            try:
                page = await fetch_page(code, state.pages + 1)
            except SourceStopped as exc:
                print(
                    f"중단: {exc.source} {exc.reason.value} ({code} {state.pages + 1}쪽). "
                    "받은 쪽은 남았습니다.",
                    file=sys.stderr,
                )
                return FetchResult(EXIT_STOPPED, calls)
            if state.pages and page.total != state.total:
                print(f"{code}: 전체 건수가 {state.total} → {page.total}. 처음부터 다시 받습니다.")
                state = State(code=code, name=row["name"], page_size=page_size)
                _save(items_dir, state)
                _keep_lines(path, 0)
                continue
            finished = (state.pages + 1) * page_size >= page.total
            if not page.items and not finished:
                print(
                    f"중단: {code} {state.pages + 1}쪽이 비어 있습니다. 받은 쪽은 남았습니다.",
                    file=sys.stderr,
                )
                return FetchResult(EXIT_STOPPED, calls)
            _append(path, page.items)
            state.total = page.total
            state.pages += 1
            state.items += len(page.items)
            state.done = finished
            _save(items_dir, state)
        print(f"{code} {state.name}: {state.items:,}종, {state.pages}쪽. 다 받음.")
    if skipped:
        print(f"건너뛴 도서관 {skipped}곳({', '.join(sorted(skip))})은 받지 않았습니다.")
    print(f"고른 도서관을 모두 다 받았습니다. 이번 호출 {calls}회.")
    return FetchResult(EXIT_OK, calls)


def dry_run(plan_path: Path, items_dir: Path, page_size: int, skip: frozenset[str]) -> int:
    libraries, calls = remaining_calls(plan_path, items_dir, page_size, skip=skip)
    if skip:
        print(f"건너뛸 도서관: {', '.join(sorted(skip))}")
    print(
        f"남은 도서관 {libraries}곳, 남은 예상 호출 {calls}회 (쪽 크기 {page_size}). "
        "정보나루 한도는 하루 500회(IP를 등록하면 더). 외부 호출 없음."
    )
    return EXIT_OK


async def run(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="고른 도서관의 도서를 도서관마다 통째로 받는다")
    parser.add_argument("--stage", default=DEFAULT_STAGE)
    parser.add_argument("--max-calls", type=int, help="이번 실행의 호출 상한(승인받은 수)")
    parser.add_argument("--page-size", type=int, default=ITEM_PAGE_SIZE)
    parser.add_argument("--dry-run", action="store_true", help="남은 호출 수만 출력")
    parser.add_argument(
        "--skip", action="append", default=[], metavar="도서관 코드", help="건너뛸 도서관(여러 번)"
    )
    args = parser.parse_args(argv)
    skip = frozenset(args.skip)
    plan_path = DATA_DIR / plan_name(args.stage)
    items_dir = DATA_DIR / ITEMS_NAME
    if not plan_path.exists():
        print(
            f"고른 결과가 없습니다: {plan_path}. 먼저 `uv run python -m evals.bench.plan`으로 "
            "고르세요.",
            file=sys.stderr,
        )
        return EXIT_PRECONDITION
    if args.dry_run:
        return dry_run(plan_path, items_dir, args.page_size, skip)
    if args.max_calls is None or args.max_calls < 1:
        print("--max-calls에 승인받은 호출 수를 넣으세요.", file=sys.stderr)
        return EXIT_PRECONDITION
    key = api_key()
    if not key:
        print(f"{KEY_NAME}가 없습니다.", file=sys.stderr)
        return EXIT_PRECONDITION
    async with data4library(key) as client:
        result = await fetch_items(
            lambda code, page: library_items(client, code, page, args.page_size),
            plan_path,
            items_dir,
            max_calls=args.max_calls,
            page_size=args.page_size,
            skip=skip,
        )
    return result.exit_code


if __name__ == "__main__":
    sys.exit(asyncio.run(run(sys.argv[1:])))
