"""[platform/bench-agent-evals] 비슷한 책 평가 대상과 채점. LLM과 외부 API를 부르지 않는다."""

import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.library.models.catalog import LibraryBook
from evals.bench.load import WrongDatabaseError
from evals.bench_eval import fit, similar, similar_score
from evals.recommendation.labels import CLAUDE, POOL, USER, Labels
from tests.conftest import Tenant
from tests.helpers import add_audience, add_held_book

CODE, OTHER = "11134717", "148075"
TITLE, VECTOR = similar.SETTINGS


async def collection(
    session: AsyncSession, library_id: int, children: int = 8, general: int = 8
) -> dict[str, int]:
    """같은 세목의 어린이 책과 일반 책."""
    ids = {}
    for n in range(children + general):
        child = n < children
        title = f"{'동화' if child else '소설'} {n:02d}"
        book = await add_held_book(
            session, library_id, title=title, author=f"지은이{n}", kdc="813.8", official={}
        )
        ids[title] = book["id"]
        if child:
            await add_audience(session, library_id, book["id"])
    return ids


# --- 비슷한 책 평가 대상 ---


async def test_same_seed_same_bases(session: AsyncSession, library_a: Tenant) -> None:
    """비슷한 책 평가 대상 / 같은 씨앗 값: 두 번 모두 같은 책이 같은 순서로 나온다."""
    await collection(session, library_a.id, 12, 12)
    first = await similar.pick_bases(session, library_a.id, CODE, seed=7, size=15)
    assert len(first) == 15 and len(set(first)) == 15 and similar.BASES == 60
    assert await similar.pick_bases(session, library_a.id, CODE, seed=7, size=15) == first
    assert await similar.pick_bases(session, library_a.id, CODE, seed=8, size=15) != first


async def test_bases_are_own_recommendable_books(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """비슷한 책 평가 대상: 기준 책은 그 기관의 추천 가능한 책이다."""
    ids = await collection(session, library_a.id, 2, 2)
    await collection(session, library_b.id, 2, 2)
    await add_held_book(session, library_a.id, "lost", title="분실")
    assert set(await similar.pick_bases(session, library_a.id, CODE, seed=7)) == set(ids.values())


def test_used_books() -> None:
    """비슷한 책 평가 대상 / 이미 쓴 기준 책: 시험과 1차 채점에 쓴 책."""
    import random

    ids = list(range(1, 1001))
    tried = similar.tried_books(ids)
    assert tried == {*random.Random(21).sample(ids, 200), *random.Random(11).sample(ids, 60)}
    used = similar.used_books(ids, CODE)
    assert tried < used and len(used) == len(tried) + 15  # 1차 채점의 기준 책
    assert similar.used_books(ids[:30], CODE) == set()  # 벤치보다 작은 기관은 시험에 쓰지 않았다


async def test_used_books_are_left_out(
    session: AsyncSession, library_a: Tenant, monkeypatch
) -> None:
    """비슷한 책 평가 대상 / 이미 쓴 기준 책: 쓴 책은 고르지 않는다."""
    ids = list((await collection(session, library_a.id, 3, 3)).values())
    monkeypatch.setattr(similar, "used_books", lambda found, code: set(ids[:4]))
    assert set(await similar.pick_bases(session, library_a.id, CODE, seed=7)) == set(ids[4:])


def test_targets_hide_settings(tmp_path: Path) -> None:
    """비슷한 책 평가 대상 / 설정을 가린 라벨 대상: 겹친 3권은 한 번만, 설정과 순위가 없다."""
    rankings = {TITLE: ["마", "나", "다", "라", "가"], VECTOR: ["사", "다", "나", "바", "마"]}
    keys = similar.target_keys(rankings)
    assert keys == ["가", "나", "다", "라", "마", "바", "사"]
    items = [item("n1", keys)]
    fit.write_pool(tmp_path, items, Labels(tmp_path / "labels.json"))
    for name in (fit.POOL_JSON, fit.POOL_TEXT):
        shown = (tmp_path / name).read_text(encoding="utf-8")
        assert not any(word in shown for word in (*similar.SETTINGS, "rank", "basis", "cosine"))
    listed = (tmp_path / fit.POOL_TEXT).read_text(encoding="utf-8").splitlines()[2:]
    assert [line.split(" | ")[0] for line in listed] == keys


async def test_targets_follow_base_scope(
    session: AsyncSession, library_a: Tenant, library_b: Tenant
) -> None:
    """비슷한 책 평가 대상 / 기준 책의 범위: 어린이 기준 책의 대상은 그 기관의 어린이 도서뿐이다."""
    ids = await collection(session, library_a.id)
    await collection(session, library_b.id)
    bases = [ids["동화 03"], ids["소설 12"]]
    items, results = await similar.build_library(session, library_a.id, CODE, bases)
    child, general = items
    assert child["children_expected"] and not general["children_expected"]
    assert all(b["child"] for b in child["books"].values()) and len(child["books"]) >= 5
    assert not any(b["child"] for b in general["books"].values())
    assert {b["title"] for b in child["books"].values()} <= set(ids)
    own = set(await session.scalars(select(LibraryBook.isbn).filter_by(library_id=library_a.id)))
    for target in items:
        assert {key.removeprefix("isbn:") for key in target["books"]} <= own
        rows = results[target["id"]]
        assert set(rows) == set(similar.SETTINGS)
        assert all(len(part) <= 5 for part in rows.values())
        assert set(target["books"]) == {row["key"] for part in rows.values() for row in part}


async def test_stops_outside_bench(test_database_url: str, migrated_db: str) -> None:
    """비슷한 책 평가 대상: 벤치용 이름이 아닌 DB면 멈춘다."""
    with pytest.raises(WrongDatabaseError):
        await similar.build(test_database_url, (CODE,), seed=7)


# --- 비슷한 책 채점 ---


def item(item_id: str, keys: list[str], code: str = CODE) -> dict:
    def book(key: str) -> dict:
        return {
            "key": key,
            "title": f"책 {key}",
            "author": "저자",
            "category": "분류",
            "shelf": "",
            "description": "소개",
            "child": False,
        }

    return {
        "id": item_id,
        "code": code,
        "set_name": "similar",
        "text": similar.TEXT,
        "children_expected": False,
        "scored": True,
        "bases": [book("기준")],
        "books": {key: book(key) for key in keys},
    }


def rows(keys: str) -> list[dict]:
    return [{"key": key, "basis": ["kdc"], "cosine": 0.5} for key in keys]


@pytest.fixture
def labels(tmp_path: Path) -> Labels:
    return Labels(tmp_path / "labels" / "similar.json")


def graded(labels: Labels) -> tuple[list[dict], dict]:
    """일원1동은 새 설정이 이김 하나·비김 하나, 글혜윰은 짐 하나."""
    items = [item("a1", list("가나다")), item("a2", list("가나")), item("b1", list("가나"), OTHER)]
    results = {
        "a1": {TITLE: rows("가나"), VECTOR: rows("다나")},
        "a2": {TITLE: rows("가나"), VECTOR: rows("가나")},
        "b1": {TITLE: rows("가나"), VECTOR: rows("나가")},
    }
    labels.put_many("a1", {"가": 0, "나": 1, "다": 2}, POOL, CLAUDE)
    labels.put_many("a2", {"가": 2, "나": 0}, POOL, CLAUDE)
    labels.put_many("b1", {"가": 2, "나": 1}, POOL, CLAUDE)
    return items, results


def test_two_settings_compared(labels: Labels) -> None:
    """비슷한 책 채점 / 두 설정 비교: 기관마다 nDCG@5, 등급별 권수, 이김·비김·짐이 나온다."""
    items, results = graded(labels)
    report = similar_score.build(items, results, labels)
    assert report.unlabeled == 0
    first, other = report.libraries
    assert (first.code, other.code) == (CODE, OTHER)
    assert first.grades == {TITLE: {2: 1, 1: 1, 0: 2}, VECTOR: {2: 2, 1: 1, 0: 1}}
    ideal = 3 + 1 / 1.584963
    assert first.ndcg[VECTOR] == pytest.approx(1.0)
    assert first.ndcg[TITLE] == pytest.approx((1 / 1.584963 / ideal + 1) / 2, abs=1e-5)
    win = first.versus[VECTOR]
    assert (win.wins, win.ties, win.losses) == (1, 1, 0) and win.mean_diff > 0
    loss = other.versus[VECTOR]
    assert (loss.wins, loss.ties, loss.losses) == (0, 0, 1) and loss.high < 0
    total = report.total.versus[VECTOR]
    assert (total.wins, total.ties, total.losses) == (1, 1, 1) and total.low <= total.high
    out = similar_score.summary("실행", report)
    assert "일원1동" in out and "글혜윰" in out and "1·1·1" in out


def test_unlabeled_books_stop_scoring(labels: Labels, tmp_path: Path, monkeypatch, capsys) -> None:
    """비슷한 책 채점 / 라벨 없는 책: 점수 없이 2권이라고 알린다."""
    items, results = graded(labels)
    del labels.items["a1"]["가"], labels.items["b1"]["나"]
    labels.put("a2", "가", 2, POOL, CLAUDE)  # 파일에 쓴다
    fit.write_pool(tmp_path, items, labels)
    (tmp_path / similar.RESULTS_JSON).write_text(json.dumps(results), encoding="utf-8")
    monkeypatch.setattr(similar, "LABELS_FILE", labels.path)
    assert similar.main(["score", str(tmp_path)]) == 1
    printed = capsys.readouterr()
    assert "라벨 없는 책이 2권" in printed.err and "nDCG" not in printed.out
    assert not (tmp_path / similar.SUMMARY).exists()


@pytest.mark.parametrize(("changed", "redo"), [(7, False), (8, True)])
def test_redo_notice(labels: Labels, changed: int, redo: bool) -> None:
    """비슷한 책 채점: 사람이 표본 24건의 30% 이상을 고치면 점수를 쓰지 않는다고 알린다."""
    keys = [f"{g}-{n:02d}" for g in range(3) for n in range(10)]
    items = [item("a1", keys)]
    labels.put_many("a1", {key: int(key[0]) for key in keys}, POOL, CLAUDE)
    for n, (item_id, key) in enumerate(fit.sample_of(labels, items)):
        grade = int(key[0])
        labels.put(item_id, key, (grade + 1) % 3 if n < changed else grade, POOL, USER)
    part = [{"key": key, "basis": ["kdc"], "cosine": 0.5} for key in keys[:5]]
    report = similar_score.build(items, {"a1": dict.fromkeys(similar.SETTINGS, part)}, labels)
    assert report.redo is redo
    assert ("점수를 쓰지 않는다" in similar_score.summary("실행", report)) is redo
