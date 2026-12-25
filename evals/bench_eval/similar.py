"""벤치 비슷한 책 어울림: uv run python -m evals.bench_eval.similar pool|apply|review|score

같은 KDC 세목 안의 순서(도서명 순, 내용 순)를 실제 크기의 도서관에서 어울림 라벨로 비교한다.
LLM, 외부 API, 임베딩 서버를 쓰지 않는다(저장된 벡터만 읽는다).

    uv run python -m evals.bench_eval.similar pool                      # 기준 책과 라벨 대상
    uv run python -m evals.bench_eval.similar apply <실행> <초안.json>    # 초안을 라벨 파일에
    uv run python -m evals.bench_eval.similar review <실행>             # 고정 표본 24건 (사람)
    uv run python -m evals.bench_eval.similar score <실행>              # 점수표

- 기관마다 추천 가능한 책에서 씨앗 값으로 기준 책 60권을 고른다. change `improve-similar-books`의
  시험과 1차 채점에 쓴 책(`used_books`)은 뺀다.
- 설정마다 제품 함수(`similar_for_book`)로 앞 5권을 구한다. 범위(어린이·일반)와 판본 합치기가 제품과
  같다. DB는 `pool`만 읽기 전용으로 쓴다.
- 라벨 대상(`pool.json`, `pool.txt`)에는 설정 이름과 순위가 없다. 어느 설정이 낸 책인지는
  `results.json`에만 있고 채점할 때만 읽는다. **라벨을 달기 전에 열지 않는다.**
- 라벨 목록·초안 넣기·표본 검수는 `fit`의 것을 쓴다. 라벨은 `data/labels/similar.json`(저장소 밖).
"""

import argparse
import asyncio
import json
import random
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.features.children.service import children_book_ids
from app.features.children.service import related_scope as children_related_scope
from app.library.hooks import register_related_scope
from app.library.models.catalog import LibraryBook
from app.library.recommendation.related import SimilarSettings, vector_similarities
from app.library.recommendation.search import recommendable_ids
from app.library.services.related import similar_for_book
from evals.bench.load import DB_HINT, WrongDatabaseError, bench_url
from evals.bench_eval import common, fit, similar_score
from evals.bench_eval.common import EXIT_FAILED, EXIT_OK, BenchEvalError
from evals.recommendation.keys import library_keys
from evals.recommendation.label import cards_for
from evals.recommendation.labels import Labels
from evals.recommendation.review import PORT

LABELS_FILE = common.DATA_DIR / "labels" / "similar.json"
RESULTS_JSON = "results.json"
SUMMARY = "similar-summary.md"
BASES = 60  # 기관마다의 기준 책
SEED = 1218
TEXT = "이 책과 비슷한 책"
TRIED = ((21, 200), (11, 60))  # 제안의 시험에 쓴 기준 책(씨앗 값, 권수)
FIRST_ROUND = (1217, 15)  # 1차 채점의 기준 책(씨앗 값, 권수)

# 비교할 설정. 첫 설정이 기준이다. 제품 기본값이 바뀌어도 이름의 뜻이 같게 순서를 직접 적는다
SETTINGS: Mapping[str, SimilarSettings] = {
    "도서명 순": SimilarSettings(kdc_order="title"),
    "내용 순": SimilarSettings(kdc_order="vector"),
}


def tried_books(ids: Sequence[int]) -> set[int]:
    """시험에 쓴 기준 책. ids는 그 기관의 추천 가능한 기관 도서 id, 오름차순이다."""
    if len(ids) < max(size for _, size in TRIED):
        return set()
    return {i for seed, size in TRIED for i in random.Random(seed).sample(ids, size)}


def _draw(ids: Sequence[int], code: str, seed: int, size: int) -> list[int]:
    return random.Random(f"{seed}-{code}-similar-fit").sample(ids, min(size, len(ids)))


def used_books(ids: Sequence[int], code: str) -> set[int]:
    """시험과 1차 채점에 쓴 기준 책. 새 채점은 이 책들로 하지 않는다."""
    tried = tried_books(ids)
    if not tried:
        return set()
    seed, size = FIRST_ROUND
    return tried | set(_draw([i for i in ids if i not in tried], code, seed, size))


async def pick_bases(
    session: AsyncSession, library_id: int, code: str, seed: int, size: int = BASES
) -> list[int]:
    """그 기관의 추천 가능한 책에서 씨앗 값으로 고른 기준 책."""
    query = select(LibraryBook.id).where(
        LibraryBook.library_id == library_id, LibraryBook.id.in_(recommendable_ids(library_id))
    )
    ids = sorted(await session.scalars(query))
    used = used_books(ids, code)
    return _draw([i for i in ids if i not in used], code, seed, size)


def target_keys(rankings: Mapping[str, Iterable[str]]) -> list[str]:
    """설정들의 책을 합친 라벨 대상. 겹친 책은 한 번, 책 키 순서라 설정과 순위가 드러나지 않는다."""
    return sorted({key for ranking in rankings.values() for key in ranking})


async def build_library(
    session: AsyncSession, library_id: int, code: str, bases: Sequence[int]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """한 기관의 (라벨 대상, 설정별 결과). 결과는 항목 id → 설정 → 책(키, 근거, 유사도)이다."""
    keys = {i: key for key, i in (await library_keys(session, library_id)).items()}
    ids = {key: i for i, key in keys.items()}
    children = set(await session.scalars(children_book_ids(library_id)))
    model = get_settings().embedding_model
    items: list[dict[str, Any]] = []
    results: dict[str, Any] = {}
    for base in bases:
        ranked: dict[str, list[dict[str, Any]]] = {}
        for name, settings in SETTINGS.items():
            found = await similar_for_book(session, library_id, base, settings=settings)
            rows = [(r.candidate.library_book.id, r.basis) for r in found]
            cosines = await vector_similarities(
                session, model, library_id, base, [book_id for book_id, _ in rows]
            )
            ranked[name] = [
                {"key": keys[i], "basis": list(basis), "cosine": cosines.get(i)}
                for i, basis in rows
            ]
        targets = target_keys({n: [row["key"] for row in rows] for n, rows in ranked.items()})
        cards = await cards_for(session, library_id, [ids[key] for key in targets], keys, None)
        item_id = f"{code}-{keys[base]}"  # 씨앗 값이 달라도 같은 기준 책이면 라벨을 다시 쓴다
        items.append(
            {
                "id": item_id,
                "code": code,
                "set_name": "similar",
                "text": TEXT,
                "children_expected": base in children,
                "scored": True,
                "bases": [asdict(c) for c in await cards_for(session, library_id, [base], keys)],
                "books": {c.key: {**asdict(c), "child": ids[c.key] in children} for c in cards},
            }
        )
        results[item_id] = ranked
    return items, results


async def build(
    url: str, codes: Sequence[str], seed: int, *, allowed: str = common.BENCH_DATABASE
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """읽기 전용 세션으로 기관들의 라벨 대상과 결과를 만든다."""
    register_related_scope(children_related_scope)  # 서버를 거치지 않는 진입점의 기능 등록
    items: list[dict[str, Any]] = []
    results: dict[str, Any] = {}
    async with fit.read_only_session(url) as session:
        for code, library_id in (
            await common.eval_libraries(session, codes, allowed=allowed)
        ).items():
            bases = await pick_bases(session, library_id, code, seed)
            part, ranked = await build_library(session, library_id, code, bases)
            items += part
            results |= ranked
    return items, results


def run_pool(labels: Labels, seed: int) -> list[str]:
    url = bench_url(get_settings().database_url)
    items, results = asyncio.run(build(url, common.EVAL_CODES, seed))
    folder = common.run_dir("similar")
    folder.mkdir(parents=True)
    fit.write_pool(folder, items, labels)
    (folder / RESULTS_JSON).write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    total = sum(len(i["books"]) for i in items)
    left = sum(labels.grade(i["id"], key) is None for i in items for key in i["books"])
    return [
        f"기준 책 {len(items)}권(씨앗 값 {seed}), 대상 {total}건, 라벨 없는 대상 {left}건",
        f"실행: {folder.name}",
        f"목록: {folder / fit.POOL_TEXT}",
    ]


def run_score(folder: Path, labels: Labels) -> list[str]:
    results = json.loads((folder / RESULTS_JSON).read_text(encoding="utf-8"))
    report = similar_score.build(fit.read_pool(folder), results, labels)
    if report.unlabeled:
        raise BenchEvalError(
            f"라벨 없는 책이 {report.unlabeled}권 있어 채점하지 않습니다. "
            "`similar apply`를 먼저 돌리세요"
        )
    out = similar_score.summary(folder.name, report)
    (folder / SUMMARY).write_text(out, encoding="utf-8")
    (folder / "similar.json").write_text(
        json.dumps(asdict(report), ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return [out, f"결과: {folder / SUMMARY}"]


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m evals.bench_eval.similar")
    commands = parser.add_subparsers(dest="command", required=True)
    pool = commands.add_parser("pool", help="기준 책과 라벨 대상을 만든다(벤치용 DB 읽기만)")
    pool.add_argument("--seed", type=int, default=SEED)
    for name, text in (
        ("apply", "초안을 라벨 파일에 넣는다"),
        ("review", "고정 표본 검수 화면"),
        ("score", "라벨로 채점한다"),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("run", help="similar 실행 폴더 이름이나 경로")
        if name == "apply":
            command.add_argument("file", type=Path, help='{"항목 id": {"책 키": 등급}}')
        if name == "review":
            command.add_argument("--port", type=int, default=PORT)
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    try:
        labels = Labels(LABELS_FILE)
        if args.command == "pool":
            lines = run_pool(labels, args.seed)
        else:
            folder = fit.run_folder(args.run)
            if args.command == "apply":
                picks = json.loads(args.file.read_text(encoding="utf-8"))
                count = fit.apply_draft(labels, fit.read_pool(folder), picks)
                lines = [f"라벨 {count}건을 넣었습니다. {labels.by_counts()}: {labels.path}"]
            elif args.command == "review":
                lines = fit.run_review(folder, labels, args.port)
            else:
                lines = run_score(folder, labels)
    except (BenchEvalError, WrongDatabaseError) as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_FAILED
    except (OSError, TimeoutError, DBAPIError) as exc:
        print(f"{type(exc).__name__}: {exc}. DB 문제면 {DB_HINT}", file=sys.stderr)
        return EXIT_FAILED
    print("\n".join(lines))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
