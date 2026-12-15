"""공개 도서관 목록을 받는다: uv run python -m evals.bench.libraries [--dry-run]

정보나루의 정보공개 도서관 목록을 끝까지 받아 도서관마다 코드, 이름, 소장 권수를 파일 하나로
남긴다(받은 날짜와 전체 도서관 수 포함). **한 번만 받는다.** 파일이 있으면 외부를 부르지 않는다.
종료 코드: 0 완료, 1 전제 조건(키 없음, 파일 있음), 2 외부 장애로 중단(파일을 쓰지 않는다).
"""

import argparse
import asyncio
import math
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

from app.central.external.data4library.client import library_list
from app.central.external.data4library.definitions import LIBRARY_PAGE_SIZE
from app.central.external.data4library.parsing import LibraryPage, LibraryRow
from app.central.external.http import SourceStopped
from app.core import clock
from evals.bench.common import (
    DATA_DIR,
    EXIT_OK,
    EXIT_PRECONDITION,
    EXIT_STOPPED,
    KEY_NAME,
    LIBRARIES_NAME,
    api_key,
    data4library,
    write_json,
)

LIBRARIES_FILE = DATA_DIR / LIBRARIES_NAME
MAX_PAGES = 20  # 전체 수가 이상하게 와도 여기서 멈춘다
KNOWN_TOTAL = 1632  # 2026-12-08에 본 전체 수. 미리 보기의 어림에만 쓴다

PageFetcher = Callable[[int], Awaitable[LibraryPage]]


async def collect(
    fetch_page: PageFetcher, page_size: int = LIBRARY_PAGE_SIZE
) -> tuple[int, list[LibraryRow], int]:
    """끝 쪽까지 받는다. (전체 수, 도서관들, 호출 수). 외부 장애는 그대로 올린다."""
    rows: dict[str, LibraryRow] = {}
    total = 0
    page = 0
    while page < MAX_PAGES:
        page += 1
        result = await fetch_page(page)
        total = result.total
        for row in result.libraries:
            rows.setdefault(row.code, row)
        if not result.libraries or page * page_size >= total:
            break
    return total, list(rows.values()), page


async def fetch_libraries(
    fetch_page: PageFetcher, path: Path, page_size: int = LIBRARY_PAGE_SIZE
) -> int:
    """받아서 파일로 쓴다. 파일이 있으면 부르지 않는다. 중간에 멈추면 파일을 쓰지 않는다."""
    if Path.exists(path):
        print(f"이미 받은 파일이 있습니다: {path}. 한 번만 받습니다.", file=sys.stderr)
        return EXIT_PRECONDITION
    try:
        total, rows, calls = await collect(fetch_page, page_size)
    except SourceStopped as exc:
        print(f"중단: {exc.source} {exc.reason.value}. 파일을 쓰지 않았습니다.", file=sys.stderr)
        return EXIT_STOPPED
    libraries = [{"code": r.code, "name": r.name, "book_count": r.book_count} for r in rows]
    write_json(
        path, {"fetched_on": clock.today().isoformat(), "total": total, "libraries": libraries}
    )
    without = sum(1 for row in rows if row.book_count is None)
    print(f"도서관 {len(rows)}곳(외부가 알려 준 전체 {total}곳), 호출 {calls}회.")
    print(f"소장 권수가 없는 도서관 {without}곳(고르기에서 빠집니다).")
    print(f"저장했습니다: {path}")
    return EXIT_OK


def dry_run(path: Path) -> int:
    calls = math.ceil(KNOWN_TOTAL / LIBRARY_PAGE_SIZE)
    if path.exists():
        print(f"이미 받은 파일이 있습니다: {path}. 실행해도 받지 않습니다.")
    print(
        f"한 번에 {LIBRARY_PAGE_SIZE}곳씩 받습니다. 전체가 {KNOWN_TOTAL}곳이면 예상 호출 "
        f"{calls}회(전체 수는 첫 응답에서 압니다). 외부 호출 없음."
    )
    return EXIT_OK


async def run(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="정보나루의 공개 도서관 목록을 한 번 받는다")
    parser.add_argument("--dry-run", action="store_true", help="예상 호출 수만 출력")
    args = parser.parse_args(argv)
    if args.dry_run:
        return dry_run(LIBRARIES_FILE)
    if LIBRARIES_FILE.exists():
        print(f"이미 받은 파일이 있습니다: {LIBRARIES_FILE}. 한 번만 받습니다.", file=sys.stderr)
        return EXIT_PRECONDITION
    key = api_key()
    if not key:
        print(f"{KEY_NAME}가 없습니다.", file=sys.stderr)
        return EXIT_PRECONDITION
    async with data4library(key) as client:
        return await fetch_libraries(lambda page: library_list(client, page), LIBRARIES_FILE)


if __name__ == "__main__":
    sys.exit(asyncio.run(run(sys.argv[1:])))
