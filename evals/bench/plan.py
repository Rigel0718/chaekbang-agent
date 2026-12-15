"""받을 도서관을 고른다: uv run python -m evals.bench.plan [--stage s] [--seed N]

받아 둔 도서관 목록에서 단계마다 정해 둔 소장 권수 묶음대로 고른다. 묶음 안에서는 도서관 코드로
줄 세운 뒤 씨앗 값으로 섞어 앞에서부터 고른다(같은 입력이면 같은 결과). 외부를 부르지 않는다.
고른 결과는 `data/plan_<단계>.json`에 남긴다. 종료 코드: 0 완료, 1 전제 조건(목록 파일 없음).

예상 호출 수는 소장 권수를 쪽 크기로 나눠 올린 값의 합이라 위쪽 어림이다. 실제 쪽 수는 소장 도서
조회가 알려 주는 전체 건수(종)가 정한다.
"""

import argparse
import math
import random
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.central.external.data4library.definitions import ITEM_PAGE_SIZE
from evals.bench.common import (
    DATA_DIR,
    DEFAULT_STAGE,
    EXIT_OK,
    EXIT_PRECONDITION,
    LIBRARIES_NAME,
    plan_name,
    read_json,
    write_json,
)

DEFAULT_SEED = 20261208


@dataclass(frozen=True)
class Bucket:
    """소장 권수 묶음: `low` 이상 `high` 미만인 도서관에서 `count`곳."""

    key: str
    low: int
    high: int
    count: int


# 단계마다의 묶음(design D4). 더 큰 단계(`l`)는 `m`의 결과를 본 뒤 정한다
STAGES: dict[str, tuple[Bucket, ...]] = {
    "s": (
        Bucket("small", 1_000, 5_000, 6),
        Bucket("medium", 5_000, 15_000, 3),
        Bucket("large", 15_000, 30_000, 1),
    ),
    # 가운데 단계(2026-12-08 사용자 결정, "크기 섞기"): `s`에 5,000~15,000권 10곳, 15,000~30,000권
    # 10곳, 30,000~60,000권 5곳을 더한 값이다. 묶음 이름이 같으면 섞은 순서가 같아 `s`에서 고른
    # 도서관이 그대로 앞에 온다(이미 받은 곳은 다시 받지 않는다)
    "m": (
        Bucket("small", 1_000, 5_000, 6),
        Bucket("medium", 5_000, 15_000, 13),
        Bucket("large", 15_000, 30_000, 11),
        Bucket("xlarge", 30_000, 60_000, 5),
    ),
}


def choose(
    libraries: list[dict[str, Any]], buckets: tuple[Bucket, ...], seed: int
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """(고른 도서관, 묶음마다 모자란 수). 소장 권수가 없는 도서관은 대상이 아니다."""
    chosen: list[dict[str, Any]] = []
    taken: set[str] = set()
    shortages: dict[str, int] = {}
    for bucket in buckets:
        pool = sorted(
            (
                row
                for row in libraries
                if isinstance(row.get("book_count"), int)
                and bucket.low <= row["book_count"] < bucket.high
                and row["code"] not in taken
            ),
            key=lambda row: row["code"],
        )
        random.Random(f"{seed}:{bucket.key}").shuffle(pool)
        picked = pool[: bucket.count]
        taken |= {row["code"] for row in picked}
        chosen += [{**row, "bucket": bucket.key} for row in picked]
        if len(picked) < bucket.count:
            shortages[bucket.key] = bucket.count - len(picked)
    return chosen, shortages


def expected_calls(libraries: list[dict[str, Any]], page_size: int) -> int:
    return sum(math.ceil(row["book_count"] / page_size) for row in libraries)


def run_plan(
    stage: str,
    seed: int,
    libraries_path: Path,
    plan_path: Path,
    *,
    buckets: tuple[Bucket, ...] | None = None,
    page_size: int = ITEM_PAGE_SIZE,
) -> int:
    if not libraries_path.exists():
        print(
            f"도서관 목록 파일이 없습니다: {libraries_path}. "
            "먼저 `uv run python -m evals.bench.libraries`로 받으세요.",
            file=sys.stderr,
        )
        return EXIT_PRECONDITION
    buckets = STAGES[stage] if buckets is None else buckets
    document = read_json(libraries_path)
    chosen, shortages = choose(document["libraries"], buckets, seed)
    calls = expected_calls(chosen, page_size)
    for bucket in buckets:
        rows = [row for row in chosen if row["bucket"] == bucket.key]
        line = f"{bucket.key} ({bucket.low:,}~{bucket.high:,}권): {len(rows)}/{bucket.count}곳"
        if bucket.key in shortages:
            line += f" - {shortages[bucket.key]}곳 모자랍니다"
        print(line)
        for row in rows:
            print(f"  {row['code']} {row['name']} ({row['book_count']:,}권)")
    books = sum(row["book_count"] for row in chosen)
    print(
        f"단계 {stage}, 씨앗 값 {seed}: 도서관 {len(chosen)}곳, 소장 권수 합 {books:,}권. "
        f"예상 호출 {calls}회 (쪽 크기 {page_size}, 위쪽 어림). 외부 호출 없음."
    )
    write_json(
        plan_path,
        {
            "stage": stage,
            "seed": seed,
            "libraries_fetched_on": document.get("fetched_on"),
            "page_size": page_size,
            "expected_calls": calls,
            "libraries": chosen,
        },
    )
    print(f"저장했습니다: {plan_path}")
    return EXIT_OK


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="소장 권수 묶음과 씨앗 값으로 받을 도서관 고르기")
    parser.add_argument("--stage", choices=sorted(STAGES), default=DEFAULT_STAGE)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--page-size", type=int, default=ITEM_PAGE_SIZE)
    args = parser.parse_args(argv)
    return run_plan(
        args.stage,
        args.seed,
        DATA_DIR / LIBRARIES_NAME,
        DATA_DIR / plan_name(args.stage),
        page_size=args.page_size,
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
