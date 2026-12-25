"""[platform/bench-collection] 벤치용 도서의 글 내보내기와 밖에서 만든 벡터 가져오기.

허용 이름을 테스트 DB로 넘겨 돈다. 임베딩 서버와 Colab은 부르지 않는다(가짜 인코더, 작은 `.npy`).
행은 기관 둘과 책 셋으로 작게 둔다.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.embedding_text import official_embedding_text
from app.central.models import EMBEDDING_DIM, Book
from app.core import embedding_text as rules
from app.core.config import Settings, get_settings
from app.core.embedding_text import content_hash
from app.library.recommendation.embeddings import similar_books
from evals.bench import embed
from evals.bench.load import BENCH_DATABASE, library_name
from tests.core.test_config import PROJECT_ROOT, _embedder_environment
from tests.embedding_helpers import FakeEmbedder, unit
from tests.helpers import add_book, add_holding, add_library, add_library_book, make_isbn

EXIT_OK, EXIT_PRECONDITION = 0, 1
MODEL = get_settings().embedding_model
TITLES = {"A": "공룡 대탐험", "B": "우주 여행", "C": "바다 생물"}


@dataclass
class Bench:
    libraries: dict[str, int]  # 도서관 코드 → 기관 id
    books: dict[str, int]  # 이름 → 공식 서지 id
    library_books: dict[tuple[str, str], int]  # (코드, 이름) → 기관 도서 id


async def make_bench(session: AsyncSession) -> Bench:
    """L1은 A·B, L2는 B·C를 소장한다. 소개는 비어 있다. 준비한 행은 커밋해 둔다."""
    bench = Bench({}, {}, {})
    for n, (name, title) in enumerate(TITLES.items(), start=1):
        book = await add_book(
            session, make_isbn(8000 + n), title=title, kdc="813.7", description=None
        )
        bench.books[name] = book["id"]
    holds = {"L1": ("A", "B"), "L2": ("B", "C")}
    for code, names in holds.items():
        library = await add_library(session, name=library_name(code, f"{code} 도서관"))
        bench.libraries[code] = library["id"]
        for name in names:
            isbn = make_isbn(8000 + list(TITLES).index(name) + 1)
            item = await add_library_book(
                session, library["id"], isbn, title=TITLES[name], book_id=bench.books[name]
            )
            bench.library_books[(code, name)] = item["id"]
            await add_holding(session, library["id"], item["id"], f"{code}-{name}")
    await session.commit()
    return bench


async def all_counts(session: AsyncSession) -> dict[str, int]:
    """공개 스키마의 모든 테이블 행 수."""
    tables = await session.scalars(
        text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")
    )
    return {t: await session.scalar(text(f'SELECT count(*) FROM "{t}"')) for t in tables.all()}


async def vector_rows(session: AsyncSession) -> int:
    return await session.scalar(text("SELECT count(*) FROM official_book_embeddings"))


@pytest.fixture
async def test_db(session: AsyncSession) -> str:
    return await session.scalar(text("SELECT current_database()"))


def read_lines(path: Path) -> tuple[dict, list[dict]]:
    head, *rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return head, rows


def vector_of(index: int) -> list[float]:
    """책마다 다른 단위 벡터(절반 정밀도로도 정확하다)."""
    return unit(*([0.0] * index + [1.0]))


def write_vectors(
    data_dir: Path, ids: list[int], *, dim: int = EMBEDDING_DIM, drop_last: bool = False
) -> dict[int, list[float]]:
    """Colab이 만드는 파일 둘(`embed_vectors.npy` 절반 정밀도, `embed_ids.npy`)을 쓴다."""
    vectors = {book_id: vector_of(i)[:dim] for i, book_id in enumerate(ids)}
    rows = list(vectors.values())[:-1] if drop_last else list(vectors.values())
    flat = [x for row in rows for x in row]
    embed.write_npy(data_dir / embed.VECTORS_NAME, flat, (len(rows), dim), "<f2")
    embed.write_npy(data_dir / embed.IDS_NAME, ids, (len(ids),), "<i8")
    return vectors


async def exported(session: AsyncSession, data_dir: Path, test_db: str, **kwargs) -> list[int]:
    await embed.export_texts(session, data_dir / embed.TEXTS_NAME, allowed=test_db, **kwargs)
    return [row["id"] for row in read_lines(data_dir / embed.TEXTS_NAME)[1]]


# --- 벤치용 도서의 글 내보내기 ---


async def test_export_only_chosen_libraries(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 벤치용 도서의 글 내보내기 / 고른 도서관의 공식 서지만"""
    bench = await make_bench(session)
    path = tmp_path / embed.TEXTS_NAME
    await embed.export_texts(session, path, codes=["L1"], allowed=test_db)
    ids = [row["id"] for row in read_lines(path)[1]]
    assert ids == sorted([bench.books["A"], bench.books["B"]])
    await embed.export_texts(session, path, allowed=test_db)  # 기본은 실린 기관 전부
    ids = [row["id"] for row in read_lines(path)[1]]
    assert ids == sorted(bench.books.values())  # 두 기관이 함께 가진 B도 한 줄
    assert (
        await embed.execute_export(session, path, codes=["없는코드"], allowed=test_db)
        == EXIT_PRECONDITION
    )


async def test_export_text_without_description(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 벤치용 도서의 글 내보내기 / 소개글 없이 만든다"""
    bench = await make_bench(session)
    path = tmp_path / embed.TEXTS_NAME
    await embed.export_texts(session, path, codes=["L1"], allowed=test_db)
    row = next(r for r in read_lines(path)[1] if r["id"] == bench.books["A"])
    book = await session.get(Book, bench.books["A"])
    assert row["text"] == "공룡 대탐험\n문학"  # 도서명과 분류(813.7 → 문학)뿐
    assert row["text"] == official_embedding_text(book)
    assert row["hash"] == content_hash(official_embedding_text(book))


async def test_export_header(session: AsyncSession, test_db: str, tmp_path: Path) -> None:
    """[platform/bench-collection] 벤치용 도서의 글 내보내기 / 머리 정보"""
    await make_bench(session)
    path = tmp_path / embed.TEXTS_NAME
    report = await embed.export_texts(session, path, allowed=test_db)
    head, rows = read_lines(path)
    assert head["model"] == MODEL
    assert head["text_version"] == rules.TEXT_VERSION
    assert head["kind"] == "full"
    assert head["count"] == len(rows) == report.books == 3
    assert head["libraries"] == ["L1", "L2"]
    assert set(rows[0]) == {"id", "hash", "text"}  # 회원·대출 값은 없다


async def test_export_reads_only(session: AsyncSession, test_db: str, tmp_path: Path) -> None:
    """[platform/bench-collection] 벤치용 도서의 글 내보내기 / 읽기만 한다"""
    await make_bench(session)
    before = await all_counts(session)
    path = tmp_path / embed.TEXTS_NAME
    assert await embed.execute_export(session, path, allowed=test_db) == EXIT_OK
    assert await all_counts(session) == before


# --- 밖에서 만든 벡터 가져오기 ---


async def test_import_refuses_other_database(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 밖에서 만든 벡터 가져오기 / 대상이 벤치용이 아님"""
    await make_bench(session)
    write_vectors(tmp_path, await exported(session, tmp_path, test_db))
    assert test_db != BENCH_DATABASE
    assert await embed.execute_import(session, tmp_path) == EXIT_PRECONDITION  # 기본은 벤치 이름
    assert await vector_rows(session) == 0


async def test_import_refuses_count_or_dim_mismatch(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 밖에서 만든 벡터 가져오기 / 건수나 차원이 맞지 않음"""
    await make_bench(session)
    ids = await exported(session, tmp_path, test_db)
    write_vectors(tmp_path, ids, drop_last=True)
    assert await embed.execute_import(session, tmp_path, allowed=test_db) == EXIT_PRECONDITION
    write_vectors(tmp_path, ids, dim=512)
    assert await embed.execute_import(session, tmp_path, allowed=test_db) == EXIT_PRECONDITION
    assert await vector_rows(session) == 0


async def test_import_refuses_other_model(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 밖에서 만든 벡터 가져오기 / 모델 이름이 다름"""
    await make_bench(session)
    write_vectors(tmp_path, await exported(session, tmp_path, test_db, model="other-model"))
    assert await embed.execute_import(session, tmp_path, allowed=test_db) == EXIT_PRECONDITION
    assert await vector_rows(session) == 0


async def test_import_skips_changed_text(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 밖에서 만든 벡터 가져오기 / 글이 바뀐 책"""
    bench = await make_bench(session)
    write_vectors(tmp_path, await exported(session, tmp_path, test_db))
    await session.execute(
        text("UPDATE books SET title = '공룡 대탐험 개정판' WHERE id = :id"),
        {"id": bench.books["A"]},
    )
    await session.commit()
    report = await embed.import_vectors(session, tmp_path, allowed=test_db)
    assert (report.loaded, report.changed, report.already) == (2, 1, 0)
    loaded = await session.scalars(text("SELECT book_id FROM official_book_embeddings"))
    assert set(loaded.all()) == {bench.books["B"], bench.books["C"]}


async def test_import_values_and_product_search(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 밖에서 만든 벡터 가져오기 / 실린 벡터의 값"""
    bench = await make_bench(session)
    ids = await exported(session, tmp_path, test_db)
    vectors = write_vectors(tmp_path, ids)
    assert await embed.execute_import(session, tmp_path, allowed=test_db) == EXIT_OK
    hashes = {row["id"]: row["hash"] for row in read_lines(tmp_path / embed.TEXTS_NAME)[1]}
    rows = (
        await session.execute(
            text(
                "SELECT book_id, model_name, text_version, kind, content_hash"
                " FROM official_book_embeddings ORDER BY book_id"
            )
        )
    ).all()
    assert rows == [(i, MODEL, rules.TEXT_VERSION, "full", hashes[i]) for i in sorted(ids)]
    # 제품의 벡터 검색이 실린 벡터를 쓴다: C의 벡터와 같은 질의면 L2에서 C가 첫째다
    encoder = FakeEmbedder(MODEL, vectors={"바다": vectors[bench.books["C"]]})
    found = await similar_books(
        session, encoder, library_id=bench.libraries["L2"], query="바다", limit=2
    )
    assert found[0].library_book.id == bench.library_books[("L2", "C")]
    assert found[0].similarity == pytest.approx(1.0, abs=1e-3)


async def test_import_again_loads_nothing(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 밖에서 만든 벡터 가져오기 / 다시 돌리면 싣지 않는다"""
    await make_bench(session)
    write_vectors(tmp_path, await exported(session, tmp_path, test_db))
    first = await embed.import_vectors(session, tmp_path, allowed=test_db)
    count = await vector_rows(session)
    again = await embed.import_vectors(session, tmp_path, allowed=test_db)
    assert (first.loaded, again.loaded, again.already) == (3, 0, 3)
    assert await vector_rows(session) == count == 3


async def test_import_verify_against_encoder(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 밖에서 만든 벡터 가져오기 / 임베딩 서버 벡터와의 일치 확인"""
    bench = await make_bench(session)
    vectors = write_vectors(tmp_path, await exported(session, tmp_path, test_db))
    same = FakeEmbedder(
        MODEL, vectors={TITLES[name]: vectors[bench.books[name]] for name in TITLES}
    )
    code = await embed.execute_import(
        session, tmp_path, allowed=test_db, verify_sample=100, embedder=same
    )
    assert code == EXIT_OK
    report = await embed.verify(session, tmp_path, same, sample=100, allowed=test_db)
    assert report.sample == 3
    assert report.lowest == pytest.approx(1.0, abs=1e-3)
    other = FakeEmbedder(MODEL)  # 다른 벡터(글의 해시로 만든 벡터)를 돌려준다
    code = await embed.execute_import(
        session, tmp_path, allowed=test_db, verify_sample=100, embedder=other
    )
    assert code == EXIT_PRECONDITION
    lowered = await embed.verify(session, tmp_path, other, sample=2, allowed=test_db)
    assert lowered.sample == 2 and lowered.lowest < embed.VERIFY_THRESHOLD


def test_npy_round_trip(tmp_path: Path) -> None:
    """[platform/bench-collection] 밖에서 만든 벡터 가져오기 (numpy가 쓰는 `.npy` 형식을 읽는다)"""
    path = tmp_path / "v.npy"
    embed.write_npy(path, [1.0, 0.5, -2.0, 0.25, 0.0, 3.0], (2, 3), "<f2")
    array = embed.read_npy(path)
    assert array.shape == (2, 3)
    assert array.row(1) == [0.25, 0.0, 3.0]


def _notebook_constant(source: str, name: str) -> str:
    found = re.search(rf'^{name} = "?([^"\s#]+)"?', source, flags=re.MULTILINE)
    assert found, name
    return found.group(1)


def test_colab_notebook_matches_server_and_settings() -> None:
    """[platform/bench-collection] 밖에서 만든 벡터 가져오기 (노트북이 서버와 같은 ONNX를 쓴다)"""
    notebook = json.loads((PROJECT_ROOT / "evals/bench/colab_embed.ipynb").read_text("utf-8"))
    source = "".join("".join(cell["source"]) for cell in notebook["cells"])
    server = _embedder_environment()
    settings = Settings.model_fields
    assert _notebook_constant(source, "REPO") == server["TEI_MODEL_ID"]
    assert _notebook_constant(source, "MODEL_NAME") == settings["embedding_model"].default
    assert _notebook_constant(source, "MAX_TOKENS") == str(settings["embedding_max_tokens"].default)
    assert "enable_truncation(max_length=MAX_TOKENS)" in source  # 서버처럼 512토큰에서 자른다
    assert "np.linalg.norm" in source and "1_Pooling/config.json" in source  # 풀링, 길이 1
    assert "CUDAExecutionProvider" in source
    assert "np.float16" in source and embed.VECTORS_NAME in source and embed.IDS_NAME in source


# --- 글이 바뀐 공식 서지의 벡터 바꾸기 ---


async def test_import_replaces_vector_after_description(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 글이 바뀐 공식 서지의 벡터 바꾸기

    시나리오: 소개를 채운 뒤 다시 만든 벡터
    """
    bench = await make_bench(session)
    write_vectors(tmp_path, await exported(session, tmp_path, test_db))
    await embed.import_vectors(session, tmp_path, allowed=test_db)
    book_a = bench.books["A"]
    old_hash = await session.scalar(
        text("SELECT content_hash FROM official_book_embeddings WHERE book_id = :id"),
        {"id": book_a},
    )
    await session.execute(
        text("UPDATE books SET description = '공룡을 찾아 떠나는 이야기' WHERE id = :id"),
        {"id": book_a},
    )
    await session.commit()

    second = tmp_path / "second"
    ids = await exported(session, second, test_db, codes=["L1"])
    vectors = write_vectors(second, list(reversed(ids)))  # 다른 벡터 값이 되게 순서를 바꾼다
    embed.write_npy(second / embed.IDS_NAME, ids, (len(ids),), "<i8")
    report = await embed.import_vectors(session, second, allowed=test_db)
    new_hash = {row["id"]: row["hash"] for row in read_lines(second / embed.TEXTS_NAME)[1]}
    rows = (
        await session.execute(
            text(
                "SELECT content_hash, embedding::text FROM official_book_embeddings"
                " WHERE book_id = :id"
            ),
            {"id": book_a},
        )
    ).all()
    assert len(rows) == 1
    stored_hash, stored_vector = rows[0]
    assert stored_hash == new_hash[book_a] != old_hash
    position = ids.index(book_a)
    expected = list(vectors.values())[position]
    assert json.loads(stored_vector) == pytest.approx(expected, abs=1e-3)
    assert report.loaded == 1  # A만 바뀌었다(B는 같은 해시로 이미 실렸다)
    assert report.already == 1


async def test_export_text_includes_description(
    session: AsyncSession, test_db: str, tmp_path: Path
) -> None:
    """[platform/bench-collection] 글이 바뀐 공식 서지의 벡터 바꾸기

    시나리오: 내보낸 글에 소개가 들어간다
    """
    bench = await make_bench(session)
    await session.execute(
        text("UPDATE books SET description = '공룡을 찾아 떠나는 이야기' WHERE id = :id"),
        {"id": bench.books["A"]},
    )
    await session.commit()
    path = tmp_path / embed.TEXTS_NAME
    await embed.export_texts(session, path, codes=["L1"], allowed=test_db)
    row = next(r for r in read_lines(path)[1] if r["id"] == bench.books["A"])
    assert "공룡을 찾아 떠나는 이야기" in row["text"]
    book = await session.get(Book, bench.books["A"], populate_existing=True)
    assert row["hash"] == content_hash(official_embedding_text(book, embed.KIND))
