"""벤치 대화 추천 어울림 라벨: uv run python -m evals.bench_eval.fit pool|apply|review|score <실행>

저장된 chat 실행 하나를 어울림 라벨로 채점한다. LLM과 외부 API를 부르지 않는다.

    uv run python -m evals.bench_eval.fit pool <실행>              # 라벨 대상 (벤치용 DB 읽기만)
    uv run python -m evals.bench_eval.fit apply <실행> <초안.json>   # Claude 초안을 라벨 파일에
    uv run python -m evals.bench_eval.fit review <실행>            # 고정 표본 24건 (사람)
    uv run python -m evals.bench_eval.fit score <실행>             # 점수표

- 대상은 채점 항목(주제, 비슷한 책, 어린이 요청)의 카드와 책 tool 결과다. 일반 주제에는 저장된 검색
  낱말로 일반 책(어린이 도서가 아닌 책) 안에서만 다시 찾은 상위 10권을 더한다. 시스템이 낸 책에만
  라벨을 달면 밀려난 좋은 책이 보이지 않기 때문이다.
- DB가 필요한 단계는 `pool`뿐이다. 뒤 단계는 실행 폴더의 `pool.json`과 라벨 파일만 읽고, 책은
  ISBN 키로 가리킨다(소장 도서를 다시 실으면 책 id가 바뀐다).
- 라벨은 `data/labels/chat.json`(저장소 밖). 다시 만들 수 없으니 따로 백업한다.
- 일반 요청에 나온 어린이 도서는 2가 될 수 없다(`apply`와 검수 화면이 막는다).
"""

import argparse
import asyncio
import json
import sys
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import asdict
from http.server import HTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.central.embedding import Embedder
from app.core.config import get_settings
from app.features.children.service import children_book_ids
from app.library.models.catalog import LibraryBook
from app.library.recommendation.search import get_candidates
from app.library.services.topic import search_by_topic
from evals.bench.load import DB_HINT, WrongDatabaseError, bench_url
from evals.bench_eval import common, fit_score
from evals.bench_eval.common import EXIT_FAILED, EXIT_OK, BenchEvalError
from evals.recommendation.keys import library_keys
from evals.recommendation.label import Card, cards_for
from evals.recommendation.labels import CLAUDE, GRADES, POOL, Labels
from evals.recommendation.review import HOST, PORT, make_handler
from evals.recommendation.sample import pick_sample, sample_line

LABELS_FILE = common.DATA_DIR / "labels" / "chat.json"
QUERY_VECTORS = common.DATA_DIR / "query_vectors.json"
POOL_JSON = "pool.json"
POOL_TEXT = "pool.txt"
TEXT_LENGTH = 300  # 라벨용 목록의 소개 글자 수
CHILD_MAX = 1  # 일반 요청에 나온 어린이 도서의 최대 등급


def run_folder(name: str) -> Path:
    """실행 폴더 경로나 이름."""
    for path in (Path(name), common.RUNS_DIR / name):
        if path.is_dir():
            return path
    raise BenchEvalError(f"실행 폴더가 없습니다: {name}")


def read_run(folder: Path) -> list[dict[str, Any]]:
    """저장된 chat 실행의 항목들, 실행 순서대로."""
    bodies = [
        json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.glob("[0-9]*.json"))
    ]
    records = [body for body in bodies if {"cards", "calls", "set_name"} <= set(body)]
    if not records:
        raise BenchEvalError(f"chat 실행이 아닙니다: {folder}")
    return records


# --- pool: 라벨 대상 ---


def _check_titles(
    record: Mapping[str, Any], titles: Mapping[int, str], keys: Mapping[int, str]
) -> None:
    """저장된 책이 지금 그 책인지 본다. 소장 도서를 다시 실으면 id가 다른 책을 가리킨다."""
    saved = {b["library_book_id"]: b["title"] for b in (*record["cards"], *record["picks"])}
    for book_id, title in saved.items():
        if titles.get(book_id) != title:
            raise BenchEvalError(
                f"{record['id']}: 저장된 책 {book_id} '{title}'이 지금 소장 도서와 다릅니다"
                f"({titles.get(book_id)!r}). 소장 도서를 다시 실은 뒤면 chat 평가부터 돌려야 합니다"
            )
    tool_books = {i for call in record["calls"] for i in call["books"]}
    gone = sorted((tool_books | set(saved)) - set(keys))
    if gone:
        raise BenchEvalError(f"{record['id']}: 그 기관에 없는 책 id {gone}")


async def general_search(
    session: AsyncSession, library_id: int, keywords: Sequence[str], encoder: Embedder
) -> list[int]:
    """서비스와 같은 주제로 찾기를 어린이 도서가 아닌 책 안에서만."""
    within = select(LibraryBook.id).where(
        LibraryBook.library_id == library_id,
        LibraryBook.id.not_in(children_book_ids(library_id)),
    )
    result = await search_by_topic(session, library_id, keywords, encoder=encoder, within=within)
    if not result.vector_used:  # 서비스는 키워드로 내려가지만 라벨 대상은 같은 조건이어야 한다
        raise BenchEvalError(
            f"질의 {list(keywords)}의 벡터를 얻지 못했습니다. 임베딩 서버가 필요합니다. "
            "`docker compose --profile embedding up -d embedder`"
        )
    return [c.library_book.id for c in result.candidates]


async def build_library_pool(
    session: AsyncSession,
    library_id: int,
    records: Sequence[Mapping[str, Any]],
    encoder: Embedder,
) -> list[dict[str, Any]]:
    """한 기관의 항목들을 책 키로 바꾼다. "아무거나"는 비율만 세므로 `scored`가 거짓이다."""
    keys = {i: key for key, i in (await library_keys(session, library_id)).items()}
    children = set(await session.scalars(children_book_ids(library_id)))
    saved = {b["library_book_id"] for r in records for b in (*r["cards"], *r["picks"])}
    found = await get_candidates(session, library_id, list(saved))
    titles = {i: c.library_book.shown("title") or "" for i, c in found.items()}
    for record in records:
        _check_titles(record, titles, keys)

    items = []
    for record in records:
        general: list[list[int]] = []
        if fit_score.group_of(record) == fit_score.GENERAL_TOPIC:
            for call in record["calls"]:
                words = call["input"].get("keywords")
                if words:
                    general.append(await general_search(session, library_id, words, encoder))
        cards = [b["library_book_id"] for b in record["cards"]]
        tools = [call["books"] for call in record["calls"]]
        ids = sorted({*cards, *(i for part in (*tools, *general) for i in part)})
        bases = [b["library_book_id"] for b in record["picks"]]
        shown = {c.key: c for c in await cards_for(session, library_id, ids, keys, None)}
        items.append(
            {
                "id": record["id"],
                "code": record["code"],
                "set_name": record["set_name"],
                "text": record["text"],
                "children_expected": record["children_expected"],
                "scored": record["set_name"] != "anything",
                "bases": [asdict(c) for c in await cards_for(session, library_id, bases, keys)],
                "cards": [keys[i] for i in cards],
                "tools": [[keys[i] for i in part] for part in tools],
                "general": [[keys[i] for i in part] for part in general],
                "books": {keys[i]: {**asdict(shown[keys[i]]), "child": i in children} for i in ids},
            }
        )
    return items


def _line(book: Mapping[str, Any], length: int = TEXT_LENGTH) -> str:
    child = "[어린이 도서] " if book.get("child") else ""
    return (
        f"{child}{book['title']} | {book['author']} | {book['category']} | "
        f"{book['description'][:length] or '(소개 없음)'}"
    )


def pool_text(items: Sequence[Mapping[str, Any]], labels: Labels) -> str:
    """라벨을 달 때 읽는 목록. 라벨 없는 책만 책 키 순서로 두고 어디서 나온 책인지는 적지 않는다."""
    lines: list[str] = []
    for item in scored(items):
        rest = [key for key in sorted(item["books"]) if labels.grade(item["id"], key) is None]
        if not rest:
            continue
        mark = " [어린이 요청]" if item["children_expected"] else ""
        lines += ["", f"# {item['id']} {item['text']}{mark}"]
        lines += [f"기준: {_line(base)}" for base in item["bases"]]
        lines += [f"{key} | {_line(item['books'][key])}" for key in rest]
    return "\n".join(lines).lstrip("\n") + "\n"


def scored(items: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [item for item in items if item["scored"]]


def read_pool(folder: Path) -> list[dict[str, Any]]:
    path = folder / POOL_JSON
    if not path.exists():
        raise BenchEvalError(f"라벨 대상이 없습니다: {path}. `fit pool`을 먼저 돌리세요")
    return json.loads(path.read_text(encoding="utf-8"))


def write_pool(folder: Path, items: Sequence[Mapping[str, Any]], labels: Labels) -> None:
    (folder / POOL_JSON).write_text(
        json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (folder / POOL_TEXT).write_text(pool_text(items, labels), encoding="utf-8")


@asynccontextmanager
async def read_only_session(url: str) -> AsyncIterator[AsyncSession]:
    """쓰기가 DB에서 거부되는 세션."""
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            async with AsyncSession(bind=conn, expire_on_commit=False) as session:
                yield session
            await conn.rollback()
    finally:
        await engine.dispose()


async def build_pool(
    url: str,
    records: Sequence[Mapping[str, Any]],
    encoder: Embedder,
    *,
    allowed: str = common.BENCH_DATABASE,
) -> list[dict[str, Any]]:
    codes = list(dict.fromkeys(r["code"] for r in records))
    async with read_only_session(url) as session:
        libraries = await common.eval_libraries(session, codes, allowed=allowed)
        items: list[dict[str, Any]] = []
        for code, library_id in libraries.items():
            part = [r for r in records if r["code"] == code]
            items += await build_library_pool(session, library_id, part, encoder)
        return items


async def run_pool(folder: Path, labels: Labels) -> list[str]:
    from app.central.external.tei import TeiEmbedder
    from evals.recommendation.cache import CachedEmbedder

    settings = get_settings()
    records = read_run(folder)
    async with httpx.AsyncClient(
        base_url=settings.embedding_base_url, timeout=settings.embedding_timeout_seconds
    ) as http:
        encoder = CachedEmbedder(TeiEmbedder(http), QUERY_VECTORS)
        items = await build_pool(bench_url(settings.database_url), records, encoder)
    write_pool(folder, items, labels)
    targets = scored(items)
    lines = [f"- {i['id']} {len(i['books'])}권 {i['text']}" for i in targets]
    total = sum(len(i["books"]) for i in targets)
    left = sum(labels.grade(i["id"], key) is None for i in targets for key in i["books"])
    return [
        *lines,
        f"채점 항목 {len(targets)}개, 대상 {total}건, 라벨 없는 대상 {left}건",
        f"목록: {folder / POOL_TEXT}",
    ]


# --- apply: 초안 넣기 ---


def max_grade(item: Mapping[str, Any], key: str) -> int:
    """그 항목에서 그 책이 받을 수 있는 최대 등급."""
    child = item["books"][key]["child"]
    return CHILD_MAX if child and not item["children_expected"] else max(GRADES)


def apply_draft(
    labels: Labels,
    items: Sequence[Mapping[str, Any]],
    picks: Mapping[str, Mapping[str, int]],
) -> int:
    """라벨 없는 대상에만 달고 적지 않은 대상은 0으로 둔다. 잘못이 하나라도 있으면 쓰지 않는다."""
    by_id = {item["id"]: item for item in scored(items)}
    problems = [f"{item_id}: 채점 항목이 아닙니다" for item_id in picks if item_id not in by_id]
    for item_id, grades in picks.items():
        item = by_id.get(item_id)
        for key, grade in grades.items() if item else ():
            if key not in item["books"]:
                problems.append(f"{item_id}: 대상이 아닌 책 {key}")
            elif grade not in GRADES:
                problems.append(f"{item_id}: {key} 등급은 0·1·2입니다({grade})")
            elif grade > max_grade(item, key):
                title = item["books"][key]["title"]
                problems.append(f"{item_id}: 일반 요청의 어린이 도서는 최대 1 {key} '{title}'")
    if problems:
        raise BenchEvalError("\n".join(problems))
    count = 0
    for item_id, item in by_id.items():
        mine = picks.get(item_id, {})
        new = {key: mine.get(key, 0) for key in item["books"] if labels.grade(item_id, key) is None}
        if new:
            labels.put_many(item_id, new, POOL, CLAUDE)
        count += len(new)
    return count


# --- review: 고정 표본 ---


def pairs(items: Sequence[Mapping[str, Any]]) -> set[tuple[str, str]]:
    return {(item["id"], key) for item in scored(items) for key in item["books"]}


def sample_of(labels: Labels, items: Sequence[Mapping[str, Any]]) -> list[tuple[str, str]]:
    return pick_sample(labels, fit_score.SAMPLE_SIZE, pairs(items))


def _card(book: Mapping[str, Any]) -> Card:
    fields = {k: book[k] for k in Card.__dataclass_fields__}
    if book.get("child"):
        fields["title"] = f"[어린이 도서] {book['title']}"
    return Card(**fields)


def review_items(items: Sequence[Mapping[str, Any]]) -> list[tuple[Any, list[Card]]]:
    """검수 화면(`evals/recommendation/review.py`)이 읽는 (항목, 카드) 모양."""
    return [
        (
            SimpleNamespace(
                id=item["id"],
                text=item["text"],
                children=item["children_expected"],
                bases=tuple(_card(base) for base in item["bases"]),
            ),
            [_card(item["books"][key]) for key in sorted(item["books"])],
        )
        for item in scored(items)
    ]


def review_handler(labels: Labels, items: Sequence[Mapping[str, Any]]):
    by_id = {item["id"]: item for item in scored(items)}
    return make_handler(
        labels,
        review_items(items),
        sample_of(labels, items),
        max_grade=lambda item_id, key: max_grade(by_id[item_id], key),
    )


def run_review(folder: Path, labels: Labels, port: int) -> list[str]:
    items = read_pool(folder)
    sample = sample_of(labels, items)
    if not sample:
        raise BenchEvalError("라벨이 없습니다. `fit apply`를 먼저 돌리세요")
    server = HTTPServer((HOST, port), review_handler(labels, items))
    print(f"표본 {len(sample)}건. 맞으면 지금 등급을, 틀리면 맞는 등급을 누른다.")
    print(f"검수 화면: http://{HOST}:{port}  (끝내려면 Ctrl+C)")
    print(f"라벨 파일: {labels.path}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()
    return [sample_line(labels, fit_score.SAMPLE_SIZE, pairs(items))]


# --- score ---


def run_score(folder: Path, labels: Labels) -> list[str]:
    items = read_pool(folder)
    report = fit_score.build(items, labels)
    summary = fit_score.summary(folder.name, report)
    (folder / "fit-summary.md").write_text(summary, encoding="utf-8")
    (folder / "fit.json").write_text(
        json.dumps(asdict(report), ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return [summary, f"결과: {folder / 'fit-summary.md'}"]


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m evals.bench_eval.fit")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text_ in (
        ("pool", "라벨 대상을 만든다(벤치용 DB 읽기만)"),
        ("apply", "초안을 라벨 파일에 넣는다"),
        ("review", "고정 표본 검수 화면"),
        ("score", "라벨로 채점한다"),
    ):
        command = commands.add_parser(name, help=text_)
        command.add_argument("run", help="chat 실행 폴더 이름이나 경로")
        if name == "apply":
            command.add_argument("file", type=Path, help='{"항목 id": {"책 키": 등급}}')
        if name == "review":
            command.add_argument("--port", type=int, default=PORT)
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    try:
        folder = run_folder(args.run)
        labels = Labels(LABELS_FILE)
        if args.command == "pool":
            lines = asyncio.run(run_pool(folder, labels))
        elif args.command == "apply":
            picks = json.loads(args.file.read_text(encoding="utf-8"))
            count = apply_draft(labels, read_pool(folder), picks)
            lines = [f"라벨 {count}건을 넣었습니다. 단 쪽별 {labels.by_counts()}: {labels.path}"]
        elif args.command == "review":
            lines = run_review(folder, labels, args.port)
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
