"""벤치용 도서의 벡터를 밖(Colab GPU)에서 만들어 오는 두 걸음: uv run python -m evals.bench.embed

- `export`: 고른 기관(기본은 실린 기관 전부)이 소장한 공식 서지마다 책 id, 글의 해시, 글을 한 줄씩
  `data/embed_texts.jsonl`에 쓴다. 첫 줄은 머리(모델 이름, 텍스트 버전, 종류, 건수)다. 글은 제품의
  텍스트 규칙(`official_embedding_text`, 종류 `full`)으로 만든다. 데이터베이스에는 쓰지 않는다.
- `import`: Colab이 만든 `data/embed_vectors.npy`(벡터)와 `data/embed_ids.npy`(책 id)를 내보낸
  파일과 맞춰 공식 서지 벡터 테이블에 싣는다. 건수·차원·모델 이름·텍스트 버전·종류가 틀리면 한 줄도
  싣지 않는다. 책마다 내보낼 때의 해시가 지금 글의 해시와 같을 때만 싣고, 이미 같은 해시로 실린
  책은 건너뛴다(다시 돌려도 같다). 묶음마다 커밋한다.
- `import --verify N`: 싣고 나서 표본 N건을 로컬 임베딩 서버로 다시 만들어 실린 벡터와 코사인
  유사도를 비교한다. 가장 낮은 값이 기준(0.999)보다 낮으면 실패다.

**벤치용 데이터베이스(`chaekbang_bench`)에만 쓴다**(`load`와 같은 확인). `.npy`는 numpy 없이
읽는다(형식이 단순하고 앱에 numpy가 없다). 외부 호출은 일치 확인 때의 로컬 임베딩 서버뿐이다.
종료 코드: 0 완료, 1 전제 조건(벤치용 DB가 아님, 파일 없음, 건수·차원·모델 불일치, 일치 확인
실패), 2 임베딩 서버 장애(일치 확인 때만).
"""

import argparse
import ast
import asyncio
import json
import math
import mmap
import re
import struct
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import Select, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.central.embedding import (
    Embedder,
    EmbeddingError,
    EmbeddingFailure,
    PendingText,
    upsert_vectors,
)
from app.central.embedding_text import official_embedding_text
from app.central.external.tei import TeiEmbedder
from app.central.models import EMBEDDING_DIM, Book, OfficialBookEmbedding
from app.core import embedding_text as rules
from app.core.config import get_settings
from app.core.embedding_text import TextKind, content_hash
from app.library.models.catalog import Holding, LibraryBook
from app.library.models.library import Library
from app.library.recommendation.search import RECOMMENDABLE_STATUSES
from app.seed.runner import CONNECT_TIMEOUT_SECONDS, SeedPreconditionError, check_migrations
from evals.bench.common import DATA_DIR, EXIT_OK, EXIT_PRECONDITION, EXIT_STOPPED
from evals.bench.load import (
    BENCH_DATABASE,
    DB_HINT,
    WrongDatabaseError,
    bench_url,
    check_database,
)

TEXTS_NAME = "embed_texts.jsonl"
VECTORS_NAME = "embed_vectors.npy"
IDS_NAME = "embed_ids.npy"
KIND = TextKind.FULL  # 제품이 쓰는 종류
IMPORT_BATCH = 1000  # 한 번에 싣는 행 수
VERIFY_SAMPLE = 100
VERIFY_THRESHOLD = 0.999
VERIFY_BATCH = 16  # 일치 확인에서 임베딩 서버에 한 번에 보내는 글 수
_CODE = re.compile(r" \[벤치 (?P<code>[^\]]+)\]$")  # `load.library_name`이 붙인 꼬리


class EmbedPreconditionError(Exception):
    """파일이 없거나 서로 맞지 않는다. 한 줄도 싣지 않았다."""


# --- .npy (numpy 없이) ---

_NPY_MAGIC = b"\x93NUMPY"
# numpy 형식 이름 → memoryview 형식 문자
_NPY_TYPES = {"<f2": "e", "<f4": "f", "<i8": "q", "<i4": "i"}


@dataclass
class NpyArray:
    """읽은 배열. `values`는 평평한 값 목록(파일을 메모리에 올리지 않고 매핑한다)."""

    shape: tuple[int, ...]
    dtype: str
    values: Sequence[Any]

    def row(self, index: int) -> list[float]:
        width = self.shape[1]
        return [float(x) for x in self.values[index * width : (index + 1) * width]]


def read_npy(path: Path) -> NpyArray:
    """C 순서, 리틀 엔디언의 `.npy`(버전 1~3)를 읽는다. 다른 형식이면 전제 조건 오류다."""
    if not path.exists():
        raise EmbedPreconditionError(f"파일이 없습니다: {path}")
    with path.open("rb") as file:
        data = mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ)
    if data[:6] != _NPY_MAGIC:
        raise EmbedPreconditionError(f".npy 파일이 아닙니다: {path}")
    major = data[6]
    if major == 1:
        (length,) = struct.unpack("<H", data[8:10])
        start = 10
    else:
        (length,) = struct.unpack("<I", data[8:12])
        start = 12
    header = ast.literal_eval(data[start : start + length].decode("latin1"))
    dtype = header["descr"]
    if dtype not in _NPY_TYPES or header["fortran_order"]:
        raise EmbedPreconditionError(f"읽을 수 없는 배열 형식입니다({dtype}): {path}")
    shape = tuple(header["shape"])
    values = memoryview(data)[start + length :].cast("B").cast(_NPY_TYPES[dtype])
    if len(values) != math.prod(shape):
        raise EmbedPreconditionError(f"배열 크기가 머리와 다릅니다: {path}")
    return NpyArray(shape, dtype, values)


def write_npy(
    path: Path, values: Sequence[float | int], shape: tuple[int, ...], dtype: str
) -> None:
    """`.npy` 버전 1을 쓴다. 테스트가 Colab이 만드는 파일과 같은 모양을 만들 때 쓴다."""
    header = repr({"descr": dtype, "fortran_order": False, "shape": shape})
    padding = 64 - (10 + len(header) + 1) % 64
    text = (header + " " * padding + "\n").encode("latin1")
    body = struct.pack(f"<{len(values)}{_NPY_TYPES[dtype]}", *values)
    path.write_bytes(_NPY_MAGIC + b"\x01\x00" + struct.pack("<H", len(text)) + text + body)


# --- 내보내기 ---


@dataclass
class ExportReport:
    libraries: list[str]  # 고른 기관의 도서관 코드
    books: int = 0  # 쓴 줄 수(공식 서지)
    blank: int = 0  # 글이 비어 쓰지 않은 공식 서지
    bytes: int = 0
    seconds: float = 0.0


def library_code(name: str) -> str | None:
    found = _CODE.search(name)
    return found["code"] if found else None


async def bench_libraries(session: AsyncSession) -> dict[str, int]:
    """도서관 코드 → 기관 id. 벤치 이름 꼬리가 없는 기관은 빠진다."""
    rows = await session.execute(select(Library.id, Library.name).order_by(Library.name))
    found = {library_code(name): library_id for library_id, name in rows}
    return {code: library_id for code, library_id in sorted(found.items()) if code}


def held_books(library_ids: Sequence[int]) -> Select:
    """고른 기관의 추천 가능한 기관 도서가 가리키는 공식 서지 id(겹치지 않게)."""
    return (
        select(LibraryBook.book_id)
        .where(
            LibraryBook.library_id.in_(list(library_ids)),
            LibraryBook.book_id.is_not(None),
            LibraryBook.id.in_(
                select(Holding.library_book_id).where(Holding.status.in_(RECOMMENDABLE_STATUSES))
            ),
        )
        .distinct()
    )


def header_line(model: str, count: int, libraries: list[str]) -> dict[str, Any]:
    return {
        "model": model,
        "text_version": rules.TEXT_VERSION,
        "kind": KIND.value,
        "count": count,
        "libraries": libraries,
    }


async def export_texts(
    session: AsyncSession,
    path: Path,
    *,
    codes: Sequence[str] | None = None,
    allowed: str = BENCH_DATABASE,
    model: str | None = None,
) -> ExportReport:
    """고른 기관의 공식 서지 글을 파일에 쓴다. 읽기만 한다. 끝에 세션을 롤백한다."""
    await check_database(session, allowed)
    started = time.perf_counter()
    known = await bench_libraries(session)
    chosen = list(codes) if codes else list(known)
    unknown = [code for code in chosen if code not in known]
    if unknown:
        raise EmbedPreconditionError(f"벤치용 DB에 없는 도서관 코드입니다: {', '.join(unknown)}")
    if not chosen:
        raise EmbedPreconditionError("벤치용 DB에 실린 기관이 없습니다.")
    report = ExportReport(libraries=chosen)
    lines: list[str] = []
    books = await session.stream_scalars(
        select(Book)
        .where(Book.id.in_(held_books([known[code] for code in chosen])))
        .order_by(Book.id)
        .execution_options(yield_per=2000)
    )
    async for book in books:
        text_value = official_embedding_text(book, KIND)
        if not text_value:
            report.blank += 1
            continue
        row = {"id": book.id, "hash": content_hash(text_value), "text": text_value}
        lines.append(json.dumps(row, ensure_ascii=False))
    await session.rollback()
    report.books = len(lines)
    head = header_line(model or get_settings().embedding_model, len(lines), chosen)
    report.bytes = _write_lines(path, [json.dumps(head, ensure_ascii=False), *lines])
    report.seconds = time.perf_counter() - started
    return report


def _write_lines(path: Path, lines: list[str]) -> int:
    """임시 파일에 쓴 뒤 바꿔 넣는다. 파일 크기(바이트)를 돌려준다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8") as file:
        for line in lines:
            file.write(line + "\n")
    temporary.replace(path)
    return path.stat().st_size


@dataclass(frozen=True)
class ExportedText:
    book_id: int
    hash: str
    text: str


def read_texts(path: Path) -> tuple[dict[str, Any], list[ExportedText]]:
    """(머리, 줄들). 머리의 건수가 줄 수와 다르면 전제 조건 오류다."""
    if not path.exists():
        raise EmbedPreconditionError(
            f"내보낸 파일이 없습니다: {path}. 먼저 `uv run python -m evals.bench.embed export`를 "
            "돌리세요."
        )
    with path.open(encoding="utf-8") as file:
        head = json.loads(file.readline())
        rows = [ExportedText(r["id"], r["hash"], r["text"]) for r in map(json.loads, file)]
    if head.get("count") != len(rows):
        raise EmbedPreconditionError(
            f"내보낸 파일의 머리 건수 {head.get('count')}와 줄 수 {len(rows)}가 다릅니다."
        )
    return head, rows


# --- 가져오기 ---


@dataclass
class ImportReport:
    total: int = 0  # 벡터 파일의 건수
    loaded: int = 0  # 이번에 실은 수
    already: int = 0  # 같은 해시로 이미 실려 있어 건너뛴 수
    changed: int = 0  # 내보낸 뒤 글이 바뀌었거나 공식 서지가 없어 싣지 않은 수
    seconds: float = 0.0


def check_files(
    head: dict[str, Any], rows: list[ExportedText], vectors: NpyArray, ids: NpyArray, model: str
) -> None:
    """건수·차원·모델·텍스트 버전·종류. 하나라도 틀리면 전제 조건 오류다."""
    if head.get("model") != model:
        raise EmbedPreconditionError(
            f"내보낸 파일의 모델 이름 '{head.get('model')}'이 설정의 임베딩 모델 '{model}'과 "
            "다릅니다."
        )
    if head.get("text_version") != rules.TEXT_VERSION or head.get("kind") != KIND.value:
        raise EmbedPreconditionError(
            f"내보낸 파일의 텍스트 버전·종류({head.get('text_version')}, {head.get('kind')})가 "
            f"지금 규칙({rules.TEXT_VERSION}, {KIND.value})과 다릅니다. 다시 내보내세요."
        )
    if len(vectors.shape) != 2 or vectors.shape[1] != EMBEDDING_DIM:
        raise EmbedPreconditionError(
            f"벡터 차원 {vectors.shape[1:]}이 벡터 열의 차원 {EMBEDDING_DIM}과 다릅니다."
        )
    if len(ids.shape) != 1 or not (ids.shape[0] == vectors.shape[0] == len(rows)):
        raise EmbedPreconditionError(
            f"건수가 맞지 않습니다: 벡터 {vectors.shape[0]}, 책 id {ids.shape[0]}, "
            f"내보낸 줄 {len(rows)}."
        )
    if any(int(a) != row.book_id for a, row in zip(ids.values, rows, strict=True)):
        raise EmbedPreconditionError("책 id의 순서가 내보낸 파일과 다릅니다.")


async def _current_hashes(session: AsyncSession, book_ids: list[int]) -> dict[int, str]:
    books = await session.scalars(
        select(Book).where(Book.id.in_(book_ids)).execution_options(populate_existing=True)
    )
    return {book.id: content_hash(official_embedding_text(book, KIND)) for book in books}


async def _stored_hashes(session: AsyncSession, model: str, book_ids: list[int]) -> dict[int, str]:
    rows = await session.execute(
        select(OfficialBookEmbedding.book_id, OfficialBookEmbedding.content_hash).where(
            OfficialBookEmbedding.book_id.in_(book_ids),
            OfficialBookEmbedding.model_name == model,
            OfficialBookEmbedding.text_version == rules.TEXT_VERSION,
            OfficialBookEmbedding.kind == KIND.value,
        )
    )
    return {book_id: stored for book_id, stored in rows}


async def import_vectors(
    session: AsyncSession,
    data_dir: Path,
    *,
    allowed: str = BENCH_DATABASE,
    model: str | None = None,
    batch: int = IMPORT_BATCH,
) -> ImportReport:
    """세 파일을 맞춰 보고 싣는다. 확인이 틀리면 한 줄도 싣지 않고 오류를 낸다."""
    await check_database(session, allowed)
    model = model or get_settings().embedding_model
    started = time.perf_counter()
    head, rows = read_texts(data_dir / TEXTS_NAME)
    vectors = read_npy(data_dir / VECTORS_NAME)
    ids = read_npy(data_dir / IDS_NAME)
    check_files(head, rows, vectors, ids, model)
    report = ImportReport(total=len(rows))
    values = {"model_name": model, "text_version": rules.TEXT_VERSION, "kind": KIND.value}
    for start in range(0, len(rows), batch):
        part = rows[start : start + batch]
        book_ids = [row.book_id for row in part]
        current = await _current_hashes(session, book_ids)
        stored = await _stored_hashes(session, model, book_ids)
        pending: list[PendingText] = []
        loaded: list[list[float]] = []
        for offset, row in enumerate(part):
            if current.get(row.book_id) != row.hash:
                report.changed += 1
            elif stored.get(row.book_id) == row.hash:
                report.already += 1
            else:
                pending.append(PendingText(row.book_id, "", row.hash, {"book_id": row.book_id}))
                loaded.append(vectors.row(start + offset))
        if pending:
            await upsert_vectors(
                session,
                OfficialBookEmbedding,
                constraint="uq_official_book_embeddings_book_model_version_kind",
                values=values,
                pending=pending,
                vectors=loaded,
            )
            report.loaded += len(pending)
        await session.commit()
    report.seconds = time.perf_counter() - started
    return report


# --- 일치 확인 ---


@dataclass
class VerifyReport:
    sample: int = 0  # 비교한 수
    lowest: float = 1.0
    mean: float = 1.0
    lowest_book: int | None = None
    similarities: list[float] = field(default_factory=list)

    def passed(self, threshold: float) -> bool:
        return self.sample > 0 and self.lowest >= threshold


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def sample_rows(rows: list[ExportedText], size: int) -> list[ExportedText]:
    """고르게 떨어진 표본. 같은 파일이면 같은 표본이다."""
    if size >= len(rows):
        return list(rows)
    step = len(rows) / size
    return [rows[int(i * step)] for i in range(size)]


async def verify(
    session: AsyncSession,
    data_dir: Path,
    embedder: Embedder,
    *,
    sample: int = VERIFY_SAMPLE,
    allowed: str = BENCH_DATABASE,
) -> VerifyReport:
    """표본 글을 인코더로 다시 만들어 실린 벡터와 비교한다. 읽기만 한다."""
    await check_database(session, allowed)
    _, rows = read_texts(data_dir / TEXTS_NAME)
    chosen = sample_rows(rows, sample)
    stored = await session.execute(
        select(OfficialBookEmbedding.book_id, OfficialBookEmbedding.embedding).where(
            OfficialBookEmbedding.book_id.in_([row.book_id for row in chosen]),
            OfficialBookEmbedding.model_name == embedder.name,
            OfficialBookEmbedding.text_version == rules.TEXT_VERSION,
            OfficialBookEmbedding.kind == KIND.value,
        )
    )
    loaded = {book_id: [float(x) for x in vector] for book_id, vector in stored}
    await session.rollback()
    chosen = [row for row in chosen if row.book_id in loaded]
    report = VerifyReport()
    for start in range(0, len(chosen), VERIFY_BATCH):
        part = chosen[start : start + VERIFY_BATCH]
        encoded = await embedder.encode_documents([row.text for row in part])
        for row, vector in zip(part, encoded, strict=True):
            similarity = _cosine(vector, loaded[row.book_id])
            report.similarities.append(similarity)
            if similarity < report.lowest:
                report.lowest, report.lowest_book = similarity, row.book_id
    report.sample = len(report.similarities)
    if report.sample:
        report.mean = sum(report.similarities) / report.sample
    return report


# --- 실행 ---


def _size(count: int) -> str:
    return f"{count / 1024 / 1024:.1f}MB"


async def execute_export(
    session: AsyncSession,
    path: Path,
    *,
    codes: Sequence[str] | None = None,
    allowed: str = BENCH_DATABASE,
) -> int:
    try:
        report = await export_texts(session, path, codes=codes, allowed=allowed)
    except (WrongDatabaseError, EmbedPreconditionError) as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_PRECONDITION
    print(
        f"기관 {len(report.libraries)}곳의 공식 서지 {report.books:,}건을 썼습니다"
        + (f"(빈 글 {report.blank:,}건 뺌)" if report.blank else "")
        + f": {path} ({_size(report.bytes)}, {report.seconds:.1f}초)."
    )
    return EXIT_OK


def report_embedding_failure(error: EmbeddingError) -> int:
    if error.failure is EmbeddingFailure.MODEL_MISMATCH:
        print(f"임베딩 서버가 설정과 다릅니다 ({error.detail}).", file=sys.stderr)
        return EXIT_PRECONDITION
    print(
        f"중단: 임베딩 서버 오류 ({error}). `docker compose --profile embedding up -d embedder`로 "
        "켰는지 확인하세요.",
        file=sys.stderr,
    )
    return EXIT_STOPPED


async def execute_import(
    session: AsyncSession,
    data_dir: Path,
    *,
    allowed: str = BENCH_DATABASE,
    verify_sample: int | None = None,
    threshold: float = VERIFY_THRESHOLD,
    embedder: Embedder | None = None,
) -> int:
    """싣고(이미 실렸으면 건너뛰고) 일치 확인을 고르면 확인한다. 종료 코드를 돌려준다."""
    try:
        report = await import_vectors(session, data_dir, allowed=allowed)
    except (WrongDatabaseError, EmbedPreconditionError) as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_PRECONDITION
    print(
        f"벡터 {report.total:,}건: 실음 {report.loaded:,}, 이미 실림 {report.already:,}, "
        f"글이 바뀌어 건너뜀 {report.changed:,} ({report.seconds:.1f}초)."
    )
    if verify_sample is None:
        return EXIT_OK
    if embedder is None:
        raise ValueError("일치 확인에는 인코더가 필요하다")
    try:
        await embedder.check()
        checked = await verify(session, data_dir, embedder, sample=verify_sample, allowed=allowed)
    except EmbeddingError as exc:
        return report_embedding_failure(exc)
    if not checked.sample:
        print("일치 확인: 비교할 실린 벡터가 없습니다.", file=sys.stderr)
        return EXIT_PRECONDITION
    print(
        f"일치 확인 {checked.sample}건: 코사인 유사도 가장 낮은 값 {checked.lowest:.6f}"
        f"(책 id {checked.lowest_book}), 평균 {checked.mean:.6f}, 기준 {threshold}."
    )
    if not checked.passed(threshold):
        print("일치 확인 실패: 가장 낮은 값이 기준보다 낮습니다.", file=sys.stderr)
        return EXIT_PRECONDITION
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
            if args.step == "export":
                return await execute_export(session, args.data_dir / TEXTS_NAME, codes=args.codes)
            if args.verify is None:
                return await execute_import(session, args.data_dir)
            async with httpx.AsyncClient(
                base_url=settings.embedding_base_url, timeout=settings.embedding_timeout_seconds
            ) as http:
                return await execute_import(
                    session,
                    args.data_dir,
                    verify_sample=args.verify,
                    threshold=args.threshold,
                    embedder=TeiEmbedder(http, settings),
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
    parser = argparse.ArgumentParser(description="벤치용 도서의 벡터를 밖에서 만들어 가져온다")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="파일 폴더")
    steps = parser.add_subparsers(dest="step", required=True)
    export = steps.add_parser("export", help="공식 서지의 글을 파일로 내보낸다(읽기만)")
    export.add_argument(
        "--library-code",
        dest="codes",
        action="append",
        help="이 도서관 코드만(여러 번 쓸 수 있다. 기본은 실린 기관 전부)",
    )
    imported = steps.add_parser("import", help="Colab이 만든 벡터를 싣는다")
    imported.add_argument(
        "--verify",
        type=int,
        metavar="N",
        help="싣고 나서 표본 N건을 로컬 임베딩 서버로 다시 만들어 비교한다",
    )
    imported.add_argument(
        "--threshold", type=float, default=VERIFY_THRESHOLD, help="일치 확인 기준(기본 0.999)"
    )
    args = parser.parse_args(argv)
    if getattr(args, "verify", None) is not None and args.verify < 1:
        parser.error("--verify는 1 이상이어야 합니다")
    return args


def main(argv: list[str]) -> int:
    return asyncio.run(run(parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
