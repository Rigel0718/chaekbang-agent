"""[platform/bench-agent-evals] 어울림 라벨 대상, 라벨 달기, 표본 검수, 채점, 어린이 책 비율.

LLM 없음. 질의 인코더는 가짜다.
"""

import json
import threading
from http.server import HTTPServer
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.embedding import EmbeddingError, EmbeddingFailure
from evals.bench.load import WrongDatabaseError
from evals.bench_eval import fit, fit_score
from evals.bench_eval.common import BenchEvalError
from evals.recommendation.labels import CLAUDE, POOL, USER, Labels
from tests.embedding_helpers import FakeEmbedder
from tests.helpers import (
    add_audience,
    add_book,
    add_holding,
    add_library,
    add_library_book,
    make_isbn,
)

CODE = "11134717"


async def library(session: AsyncSession) -> tuple[int, dict[str, int]]:
    """ "여행"이 든 어린이 책 여섯, 일반 책 셋, 분실만 있는 일반 책 하나."""
    library_id = (await add_library(session, name=f"어울림 [벤치 {CODE}]"))["id"]
    ids: dict[str, int] = {}

    async def book(title: str, status: str = "available", children: bool = False) -> None:
        isbn = make_isbn(9300 + len(ids))
        official = await add_book(session, isbn, title=title, description=f"{title} 소개")
        item = await add_library_book(
            session, library_id, isbn, title=title, book_id=official["id"]
        )
        await add_holding(session, library_id, item["id"], f"F{len(ids):04d}", status=status)
        if children:
            await add_audience(session, library_id, item["id"])
        ids[title] = item["id"]

    for i in range(6):
        await book(f"여행 동화 {i}", children=True)
    for i in range(3):
        await book(f"어른의 여행 {i}")
    await book("사라진 여행", status="lost")
    return library_id, ids


def record(ids: dict[str, int], item_id="t01", **overrides) -> dict:
    def books(*titles: str) -> list[dict]:
        return [{"library_book_id": ids[t], "title": t} for t in titles]

    body = {
        "id": f"{CODE}-{item_id}",
        "code": CODE,
        "set_name": "topic",
        "text": "여행 책",
        "children_expected": False,
        "picks": [],
        "cards": books("여행 동화 0", "어른의 여행 0"),
        "calls": [],
    }
    body.update(overrides)
    return body


def search_call(ids: dict[str, int], *titles: str) -> dict:
    return {
        "name": "search_collection",
        "input": {"keywords": ["여행"]},
        "books": [ids[t] for t in titles],
        "note": None,
    }


# --- 어울림 라벨 대상 ---


async def test_pool_is_union(session: AsyncSession) -> None:
    """대상이 모이는 곳: 카드, 두 검색, 다시 찾은 일반 책의 합집합이고 같은 책은 한 번만 있다."""
    library_id, ids = await library(session)
    calls = [
        search_call(ids, "여행 동화 0", "여행 동화 1", "어른의 여행 0"),
        search_call(ids, "여행 동화 1", "여행 동화 2"),
    ]
    [item] = await fit.build_library_pool(
        session, library_id, [record(ids, calls=calls)], FakeEmbedder()
    )
    titles = sorted(b["title"] for b in item["books"].values())
    assert titles == sorted(
        [f"여행 동화 {i}" for i in range(3)] + [f"어른의 여행 {i}" for i in range(3)]
    )
    assert len(item["general"]) == 2  # 저장된 검색마다 다시 찾는다
    assert all(key.startswith("isbn:") for key in item["books"])


async def test_general_search_excludes_children(session: AsyncSession) -> None:
    """일반 책 안에서 다시 찾기: 어린이 도서와 추천할 수 없는 책이 없다."""
    library_id, ids = await library(session)
    found = await fit.general_search(session, library_id, ["여행"], FakeEmbedder())
    assert set(found) == {ids[f"어른의 여행 {i}"] for i in range(3)}


async def test_anything_is_not_scored(session: AsyncSession) -> None:
    """아무거나는 빠짐: 비율만 세고 라벨 목록·채점 항목에 없다."""
    library_id, ids = await library(session)
    items = await fit.build_library_pool(
        session, library_id, [record(ids, "a01", set_name="anything")], FakeEmbedder()
    )
    assert fit.scored(items) == [] and not fit.pairs(items)
    assert items[0]["general"] == []


@pytest.mark.parametrize("field", ["cards", "picks"])
async def test_changed_collection_stops(session: AsyncSession, field: str) -> None:
    """소장 도서가 달라짐: 저장된 카드나 기준 책의 도서명이 다르거나 id가 없으면 멈춘다."""
    library_id, ids = await library(session)
    for book in (
        {"library_book_id": ids["여행 동화 0"], "title": "다른 책"},
        {"library_book_id": 999_999, "title": "없는 책"},
    ):
        with pytest.raises(BenchEvalError, match="지금 소장 도서와 다릅니다"):
            await fit.build_library_pool(
                session, library_id, [record(ids, **{field: [book]})], FakeEmbedder()
            )


def test_changed_collection_writes_nothing(tmp_path: Path, monkeypatch, capsys) -> None:
    """소장 도서가 달라짐: 명령은 종료 코드 1이고 대상 파일을 쓰지 않는다."""
    (tmp_path / "01-x.json").write_text(json.dumps({"cards": [], "calls": [], "set_name": "topic"}))

    async def changed(*args, **kwargs):
        raise BenchEvalError("지금 소장 도서와 다릅니다")

    monkeypatch.setattr(fit, "build_pool", changed)
    monkeypatch.setattr(fit, "LABELS_FILE", tmp_path / "labels.json")
    assert fit.main(["pool", str(tmp_path)]) == 1
    assert "지금 소장 도서와 다릅니다" in capsys.readouterr().err
    assert not (tmp_path / fit.POOL_JSON).exists() and not (tmp_path / fit.POOL_TEXT).exists()


async def test_no_vector_stops(session: AsyncSession) -> None:
    """벡터 없이 찾지 않음: 인코딩이 실패하면 키워드로 내려가지 않고 멈춘다."""
    library_id, ids = await library(session)

    class Down(FakeEmbedder):
        async def encode_queries(self, texts):
            raise EmbeddingError(EmbeddingFailure.SERVER_ERROR, "꺼짐")

    with pytest.raises(BenchEvalError, match="임베딩 서버가 필요합니다"):
        await fit.build_library_pool(
            session,
            library_id,
            [record(ids, calls=[search_call(ids, "어른의 여행 0")])],
            Down(),
        )


async def test_pool_stops_outside_bench(test_database_url: str, migrated_db: str) -> None:
    """벤치 평가 기관과 되돌림: 벤치용 이름이 아닌 DB면 멈춘다."""
    with pytest.raises(WrongDatabaseError):
        await fit.build_pool(test_database_url, [{"code": CODE}], FakeEmbedder())


async def test_pool_session_is_read_only(test_database_url: str, migrated_db: str) -> None:
    """어울림 라벨 대상: 세션이 쓰기를 거부한다."""
    async with fit.read_only_session(test_database_url) as session:
        with pytest.raises(DBAPIError, match="read-only"):
            await session.execute(text("DELETE FROM libraries"))
        await session.rollback()


# --- 라벨 달기 ---


def book(title: str, child: bool = False) -> dict:
    return {
        "key": title,
        "title": title,
        "author": "저자",
        "category": "분류",
        "shelf": "",
        "description": f"{title} 소개",
        "child": child,
    }


def item(item_id="t01", books=(), **overrides) -> dict:
    body = {
        "id": item_id,
        "code": CODE,
        "set_name": "topic",
        "text": "여행 책 있어요?",
        "children_expected": False,
        "scored": True,
        "bases": [],
        "cards": [],
        "tools": [],
        "general": [],
        "books": {b["key"]: b for b in books},
    }
    body.update(overrides)
    return body


@pytest.fixture
def labels(tmp_path: Path) -> Labels:
    return Labels(tmp_path / "labels" / "chat.json")


def test_unlisted_books_are_zero(labels: Labels) -> None:
    """적지 않은 책은 0: 나머지 대상은 0이고 모두 단 쪽이 Claude다."""
    items = [item(books=[book("가"), book("나"), book("다")])]
    assert fit.apply_draft(labels, items, {"t01": {"나": 2}}) == 3
    assert labels.grades("t01") == {"가": 0, "나": 2, "다": 0}
    assert labels.by_counts() == {CLAUDE: 3, USER: 0}


def test_child_book_in_general_request(labels: Labels) -> None:
    """일반 요청의 어린이 책: 2면 항목과 책을 알리고 아무것도 쓰지 않는다. 어린이 요청은 된다."""
    books = [book("가"), book("동화", child=True)]
    with pytest.raises(BenchEvalError, match=r"t01: .*최대 1 동화"):
        fit.apply_draft(labels, [item(books=books)], {"t01": {"가": 2, "동화": 2}})
    assert not labels.path.exists()
    assert fit.apply_draft(labels, [item(books=books)], {"t01": {"동화": 1}}) == 2
    child_request = [item("c01", books, children_expected=True)]
    fit.apply_draft(labels, child_request, {"c01": {"동화": 2}})
    assert labels.grade("c01", "동화") == 2


@pytest.mark.parametrize(
    "picks", [{"t01": {"없는 책": 1}}, {"t01": {"가": 3}}, {"t99": {"가": 1}}, {"a01": {"가": 1}}]
)
def test_bad_draft_writes_nothing(labels: Labels, picks: dict) -> None:
    """어울림 라벨 달기: 대상이 아닌 책·항목, 범위 밖 등급이면 쓰지 않고 멈춘다."""
    items = [item(books=[book("가")]), item("a01", [book("가")], scored=False)]
    with pytest.raises(BenchEvalError):
        fit.apply_draft(labels, items, picks)
    assert not labels.path.exists()


def test_later_run_fills_only_missing(labels: Labels) -> None:
    """다음 실행의 보충: 없던 책에만 달리고 있던 라벨과 단 쪽은 그대로다."""
    labels.put("t01", "가", 2, POOL, USER)
    items = [item(books=[book("가"), book("나")])]
    assert fit.apply_draft(labels, items, {"t01": {"가": 0, "나": 1}}) == 1
    assert labels.grades("t01") == {"가": 2, "나": 1}
    assert labels.labeler("t01", "가") == USER


def test_list_hides_source(labels: Labels) -> None:
    """출처를 가린 목록: 같은 책이면 카드든 tool이든 글이 같고 책 키 순서다."""
    books = [book("나"), book("가", child=True), book("다")]
    base = [book("기준")]
    as_card = item(books=books, bases=base, cards=["나"], tools=[["가"]], general=[["다"]])
    as_tool = item(books=books, bases=base, cards=[], tools=[["다", "나"]], general=[["가"]])
    shown = fit.pool_text([as_card], labels)
    assert shown == fit.pool_text([as_tool], labels)
    lines = shown.splitlines()
    assert lines[0] == "# t01 여행 책 있어요?" and lines[1].startswith("기준: 기준 | 저자")
    assert [line.split(" | ")[0] for line in lines[2:]] == ["가", "나", "다"]
    assert "[어린이 도서] 가 | 저자 | 분류 | 가 소개" in lines[2]


# --- 표본 검수 ---


def many(labels: Labels, each: int = 12) -> list[dict]:
    books = [book(f"{grade}-{n:02d}", child=grade == 1) for grade in (0, 1, 2) for n in range(each)]
    items = [item(books=books)]
    fit.apply_draft(labels, items, {"t01": {b["key"]: int(b["key"][0]) for b in books}})
    return items


def test_sample_is_fixed(labels: Labels) -> None:
    """같은 표본: 두 번 정해도, 하나를 고친 뒤에도 같은 24건이고 등급마다 8건이다."""
    items = many(labels)
    first = fit.sample_of(labels, items)
    assert len(first) == 24
    assert [sum(key[0] == g for _, key in first) for g in "012"] == [8, 8, 8]
    item_id, key = first[0]
    labels.put(item_id, key, (labels.grade(item_id, key) + 1) % 3, POOL, USER)
    assert fit.sample_of(labels, items) == first


def test_review_rejects_over_max(labels: Labels) -> None:
    """검수에서 상한: 일반 요청의 어린이 도서에 2를 보내면 거절되고 라벨이 그대로다."""
    items = many(labels)
    server = HTTPServer(("127.0.0.1", 0), fit.review_handler(labels, items))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}"
        page = httpx.get(url).text
        assert "[어린이 도서] 1-" in page and '"sample": true' in page
        over = httpx.post(f"{url}/label", json={"item": "t01", "key": "1-00", "grade": 2})
        assert over.status_code == 400 and labels.grade("t01", "1-00") == 1
        assert labels.labeler("t01", "1-00") == CLAUDE
        fine = httpx.post(f"{url}/label", json={"item": "t01", "key": "1-00", "grade": 0})
        assert fine.status_code == 200
    finally:
        server.shutdown()
        server.server_close()
    assert labels.items["t01"]["1-00"] == {"grade": 0, "stage": POOL, "by": USER, "draft": 1}


# --- 채점 ---


def test_card_scores(labels: Labels) -> None:
    """카드 채점: 2·0 카드 두 장, 1 이상 6권이면 Hit 1, Recall 0.2, 이상적 순위는 라벨 전체."""
    books = [book(k) for k in "가나다라마바사"]
    target = item(books=books, cards=["가", "나"], tools=[["나", "가"]], general=[["다"]])
    fit.apply_draft(labels, [target], {"t01": {k: 2 if k == "가" else 1 for k in "가다라마바사"}})
    result = fit_score.item_score(target, labels.grades("t01"))
    assert result.cards.hit == 1 and result.cards.recall == pytest.approx(0.2)
    ideal = 3 + sum(1 / x for x in (1.584963, 2, 2.321928, 2.584963))
    assert result.cards.ndcg == pytest.approx(3 / ideal, abs=1e-5)
    assert result.tool.ndcg == pytest.approx(3 / 1.584963 / ideal, abs=1e-5)
    assert result.general is not None and result.general.hit == 0


def test_no_cards_is_zero(labels: Labels) -> None:
    """카드 0장: 지표 0으로 평균에 들어가고 "카드 없음"에 세며 tool은 따로 채점된다."""
    items = [
        item("t01", [book("가")], cards=["가"], tools=[["가"]]),
        item("t02", [book("가")], cards=[], tools=[["가"]]),
    ]
    fit.apply_draft(labels, items, {"t01": {"가": 2}, "t02": {"가": 2}})
    out = fit_score.summary("실행", fit_score.build(items, labels))
    row = "| 2 | 0.500 | 0.500 | 0.500 | 1.000 | 1.000 | 1.000 | 1 |"
    assert f"| 전체 {row}" in out and f"| 일반 주제 {row}" in out


def test_unlabeled_notice(labels: Labels) -> None:
    """라벨 보충 전: 라벨 없는 카드 한 권이면 첫머리에 알리고 0으로 센다."""
    target = item(books=[book("가"), book("나")], cards=["나"])
    labels.put("t01", "가", 2, POOL, CLAUDE)
    report = fit_score.build([target], labels)
    out = fit_score.summary("실행", report)
    assert out.startswith("**라벨 보충 전**: 라벨 없는 책 1권")
    assert report.scores[0].cards.ndcg == 0


@pytest.mark.parametrize(("changed", "redo"), [(7, False), (8, True)])
def test_redo_notice(labels: Labels, changed: int, redo: bool) -> None:
    """표본을 많이 고침: 24건 중 8건을 고치면 "기준 다시 맞추기"가 있다."""
    items = many(labels)
    for n, (item_id, key) in enumerate(fit.sample_of(labels, items)):
        grade = labels.grade(item_id, key)
        labels.put(item_id, key, (grade + 1) % 3 if n < changed else grade, POOL, USER)
    out = fit_score.summary("실행", fit_score.build(items, labels))
    assert ("기준 다시 맞추기" in out) is redo
    assert f"일치율 {(24 - changed) / 24:.0%}" in out


def test_score_command_again(labels: Labels, tmp_path: Path, monkeypatch, capsys) -> None:
    """다시 채점: 라벨을 고친 뒤 DB·LLM 없이 새 라벨로 계산하고 점수는 종료 코드를 안 바꾼다."""
    monkeypatch.setattr(fit, "LABELS_FILE", labels.path)
    items = [item(books=[book("가")], cards=["가"], tools=[["가"]])]
    fit.write_pool(tmp_path, items, labels)
    fit.apply_draft(labels, items, {})
    assert fit.main(["score", str(tmp_path)]) == 0
    assert "| 전체 | 1 | 0.000" in (tmp_path / "fit-summary.md").read_text(encoding="utf-8")
    labels.put("t01", "가", 2, POOL, USER)
    assert fit.main(["score", str(tmp_path)]) == 0
    assert "| 전체 | 1 | 1.000" in capsys.readouterr().out
    saved = json.loads((tmp_path / "fit.json").read_text(encoding="utf-8"))
    assert saved["scores"][0]["cards"]["hit"] == 1


# --- 카드 수와 등급 표 ---


def graded(labels: Labels, item_id: str, grades: str, cards: list[int], **overrides) -> dict:
    """등급 문자열만큼 책이 tool 결과로 나오고 그중 `cards` 번째가 카드인 항목."""
    keys = [f"{item_id}-{n}" for n in range(len(grades))]
    body = {"cards": [keys[n] for n in cards], "tools": [keys], **overrides}
    target = item(item_id, [book(k) for k in keys], **body)
    if target["scored"]:
        draft = {k: int(g) for k, g in zip(keys, grades, strict=True)}
        fit.apply_draft(labels, [target], {item_id: draft})
    return target


def test_picks_enough_books(labels: Labels) -> None:
    """[platform/bench-agent-evals] 카드 수와 등급 표 / 맞는 책이 충분한 항목"""
    items = [
        graded(labels, "t01", "22222", [0, 1]),
        graded(labels, "t02", "22220", [0, 1, 2, 3]),
        graded(labels, "a01", "22222", [0, 1, 2, 3], set_name="anything", scored=False),
    ]
    result = fit_score.picks(fit_score.build(items, labels).scores)
    assert (result.enough_shown, result.enough) == (1, 2)
    assert (result.cards, result.grades) == (6, {2: 6, 1: 0, 0: 0})
    assert result.sizes == {0: 0, 1: 0, 2: 1, 3: 0, 4: 1, 5: 0}
    out = fit_score.summary("실행", fit_score.build(items, labels))
    assert "1/2(50%)" in out


def test_picks_padding(labels: Labels) -> None:
    """[platform/bench-agent-evals] 카드 수와 등급 표 / 수를 채운 항목"""
    target = graded(labels, "t01", "210", [0, 1, 2])
    result = fit_score.picks(fit_score.build([target], labels).scores)
    assert (result.few, result.few_unfit, result.enough) == (1, 2, 0)
    out = fit_score.summary("실행", fit_score.build([target], labels))
    assert "2장/1항목(2.00)" in out and "0/0(-)" in out


def test_picks_same_book_once(labels: Labels) -> None:
    """[platform/bench-agent-evals] 카드 수와 등급 표 / 겹친 책: 두 검색에 있어도 한 권이다."""
    target = graded(labels, "t01", "222", [0])
    target["tools"] = [target["tools"][0], target["tools"][0][:2]]
    result = fit_score.picks(fit_score.build([target], labels).scores)
    assert (result.few, result.enough) == (1, 0)


def test_picks_total_of_libraries(labels: Labels) -> None:
    """카드 수와 등급 표: 기관마다와 합계 줄이 있고 라벨 없는 카드는 0으로 센다."""
    items = [
        graded(labels, "t01", "2222", [0, 1, 2, 3]),
        graded(labels, "t02", "2222", [0], code="148075"),
    ]
    items[1]["books"]["새 책"] = book("새 책")
    items[1]["cards"].append("새 책")
    out = fit_score.summary("실행", fit_score.build(items, labels))
    assert "| 일원1동 | 4 | 4/0/0 |" in out and "| 글혜윰 | 2 | 1/0/1 |" in out
    assert "| 합계 | 6 | 5/0/1 |" in out


def test_picks_for_saved_run(labels: Labels, tmp_path: Path, monkeypatch, capsys) -> None:
    """[platform/bench-agent-evals] 카드 수와 등급 표 / 저장된 옛 실행 (`pool.json`만 씀)"""
    monkeypatch.setattr(fit, "LABELS_FILE", labels.path)
    fit.write_pool(tmp_path, [graded(labels, "t01", "2222", [0])], labels)
    assert fit.main(["score", str(tmp_path)]) == 0
    assert "0/1(0%)" in capsys.readouterr().out


# --- 일반 요청의 어린이 책 비율 ---


def test_child_share_counts_once(labels: Labels) -> None:
    """비율 세기: 두 검색 10권씩, 겹침 6권이면 14권 중 어린이 5권으로 5/14다."""
    books = [book(f"{n:02d}", child=n < 5) for n in range(14)]
    keys = [b["key"] for b in books]
    target = item(books=books, tools=[keys[:10], keys[4:]], cards=[keys[0], keys[9]])
    result = fit_score.share(target)
    assert (result.found_child, result.found, result.card_child, result.cards) == (5, 14, 1, 2)
    child_request = item("c01", books, children_expected=True)
    assert len(fit_score.build([target, child_request], labels).shares) == 1


def test_child_share_without_books(labels: Labels) -> None:
    """책을 찾지 않은 항목: 0/0으로 적히고 합계가 바뀌지 않는다."""
    target = item(books=[book("가", child=True)], tools=[["가"]], cards=["가"])
    asked = item("a02", text="요즘 읽을 만한 책 있어요?", set_name="anything", scored=False)
    out = fit_score.summary("실행", fit_score.build([target, asked], labels))
    assert "| a02 | 요즘 읽을 만한 책 있어요? | 0/0 | 0/0 |" in out
    assert "| 합계 | | 1/1 | 1/1 |" in out
