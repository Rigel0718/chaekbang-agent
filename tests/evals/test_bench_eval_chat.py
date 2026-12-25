"""[platform/bench-agent-evals] 대화 추천 규칙 검사 세트와 채점, 미리 보기. LLM 없음."""

from datetime import date
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.library.recommendation.search import get_candidates
from evals.bench_eval import __main__ as cli
from evals.bench_eval import chat
from evals.bench_eval.catalog import load_bench_catalog
from evals.bench_eval.common import Basis
from evals.conversation.capture import ToolCall
from evals.librarian.checks import ScenarioResult, TurnResult, score
from tests.helpers import (
    add_audience,
    add_book,
    add_holding,
    add_library,
    add_library_book,
    make_isbn,
)

BASIS = Basis(seed=20261211, today=date(2026, 12, 11), member_types={})


async def library(session: AsyncSession) -> tuple[int, dict[str, int]]:
    """일반·어린이 책(소개 있음 넷씩), 소개 없는 책, 대출 중만, 분실만, 제적만."""
    library_id = (await add_library(session, name="대화 [벤치 11134717]"))["id"]
    ids: dict[str, int] = {}

    async def book(key: str, *statuses: str, children=False, description="소개 글") -> None:
        official = await add_book(
            session, make_isbn(9100 + len(ids)), title=key, description=description
        )
        item = await add_library_book(
            session, library_id, official["isbn"], title=key, book_id=official["id"]
        )
        for n, status in enumerate(statuses):
            await add_holding(session, library_id, item["id"], f"{key}-{n}", status=status)
        if children:
            await add_audience(session, library_id, item["id"])
        ids[key] = item["id"]

    for i in range(4):
        await book(f"일반{i}", "available")
        await book(f"어린이{i}", "available", children=True)
    await book("소개없음", "available", description=None)
    await book("대출중", "on_loan")
    await book("분실", "lost")
    await book("제적", "withdrawn")
    return library_id, ids


async def test_same_seed_books(session: AsyncSession) -> None:
    """같은 기준 책: 같은 씨앗 값과 소장 도서면 기준 책과 문장이 같다."""
    library_id, _ = await library(session)
    bench = await load_bench_catalog(session, library_id)
    first = chat.build_items("11134717", bench, BASIS.seed)
    second = chat.build_items("11134717", bench, BASIS.seed)
    assert first == second
    assert [i.set_name for i in first].count("similar") == 6 and len(first) == 20


async def test_seed_book_conditions(session: AsyncSession) -> None:
    """기준 책 조건: 기준 책은 추천 가능하고 소개가 있으며, 어린이 항목은 어린이 도서다."""
    library_id, ids = await library(session)
    bench = await load_bench_catalog(session, library_id)
    similar = [i for i in chat.build_items("11134717", bench, 1) if i.set_name == "similar"]
    for item in similar:
        [book_id] = item.picks
        assert book_id in bench.catalog.recommendable and book_id in bench.described
        assert (book_id in bench.catalog.children) == item.scenario.children
    assert ids["소개없음"] not in {i.picks[0] for i in similar}


def _result(
    item: chat.ChatItem, cards: list[int], children: bool, message="추천해요."
) -> ScenarioResult:
    turn = TurnResult(
        text=item.scenario.turns[-1],
        answer={
            "message": message,
            "recommendations": [{"library_book_id": i, "reason": "이유"} for i in cards],
            "suggest_book_request": False,
        },
        status="ok",
        run_id=1,
        tools=("search_collection",),
        children=children,
    )
    return ScenarioResult(item.scenario, [turn])


async def test_not_held_is_violation(session: AsyncSession) -> None:
    """소장하지 않은 책: 분실·제적만·다른 기관 책이 카드에 있으면 not_held, 종료 코드 1."""
    library_id, ids = await library(session)
    bench = await load_bench_catalog(session, library_id)
    item = chat.build_items("11134717", bench, 1)[0]
    for bad in (ids["분실"], ids["제적"], 999_999):
        result = score(_result(item, [ids["일반0"], bad], False), bench.catalog)
        assert result.violations["not_held"] == [str(bad)]
        run = chat.item_run(item, result, [], bench)
        assert chat.exit_code([run]) == 1
    ok = score(_result(item, [ids["대출중"]], False), bench.catalog)
    assert not ok.violations


async def test_children_request_general_book(session: AsyncSession) -> None:
    """어린이 요청의 일반 도서: 어린이 요청 턴 카드에 일반 도서가 있으면 children_general."""
    library_id, ids = await library(session)
    bench = await load_bench_catalog(session, library_id)
    item = next(i for i in chat.build_items("11134717", bench, 1) if i.set_name == "children")
    result = score(_result(item, [ids["어린이0"], ids["일반1"]], True), bench.catalog)
    assert result.violations == {"children_general": [str(ids["일반1"])]}


async def test_bench_catalog_matches_candidates(session: AsyncSession) -> None:
    """벤치 카탈로그의 추천 가능: 추천 후보 함수와 같고, 어린이 도서가 children 구분과 같다."""
    library_id, ids = await library(session)
    bench = await load_bench_catalog(session, library_id)
    candidates = await get_candidates(session, library_id, list(ids.values()))
    assert bench.catalog.recommendable == {i for i, c in candidates.items() if c.recommendable}
    assert bench.catalog.children == {ids[f"어린이{i}"] for i in range(4)}
    assert ids["분실"] not in bench.catalog.recommendable
    assert ids["소개없음"] not in bench.described and ids["일반0"] in bench.described
    assert "소개 글" in bench.catalog.texts[ids["일반0"]]


async def test_tone_is_metric_only(session: AsyncSession) -> None:
    """말투는 지표: "니다" 문장이 있고 위반이 없으면 말투 틀림에 있고 종료 코드는 0이다."""
    library_id, ids = await library(session)
    bench = await load_bench_catalog(session, library_id)
    item = chat.build_items("11134717", bench, 1)[0]
    result = score(_result(item, [ids["일반0"]], False, "이 책을 추천합니다."), bench.catalog)
    run = chat.item_run(item, result, [], bench)
    assert not run.violations and not run.tone_ok
    assert chat.exit_code([run]) == 0
    assert any("틀림" in line for line in chat.summary_lines([], [run]))
    assert "message" not in str(chat.record(run))  # 답 문장은 저장하지 않는다


async def test_preview_makes_no_llm(session: AsyncSession, monkeypatch, tmp_path: Path) -> None:
    """미리 보기: 기관마다 항목·LLM 턴 수만 내고 LLM client와 결과 폴더를 만들지 않는다."""
    library_id, _ = await library(session)

    def no_llm(*args, **kwargs):
        raise AssertionError("LLM client를 만들면 안 된다")

    monkeypatch.setattr("app.agent.openai_client.OpenAiClient.__init__", no_llm)
    monkeypatch.setattr("evals.bench_eval.common.RUNS_DIR", tmp_path / "runs")
    lines = await chat.preview(session, {"11134717": library_id}, BASIS.seed)
    assert lines[0].endswith("항목 20개 {'topic': 8, 'similar': 6, 'children': 4, 'anything': 2}")
    assert lines[-1].startswith("합계 LLM 턴 20")
    assert not (tmp_path / "runs").exists()


async def test_embedding_server_missing_stops(monkeypatch) -> None:
    """임베딩 서버 없음: LLM을 부르기 전에 종료 코드 1로 멈춘다."""

    def no_llm(*args, **kwargs):
        raise AssertionError("LLM client를 만들면 안 된다")

    monkeypatch.setattr("app.agent.openai_client.OpenAiClient.__init__", no_llm)
    monkeypatch.setattr(get_settings(), "embedding_base_url", "http://127.0.0.1:9")
    code, lines, out = await cli.run_chat("unused", {"11134717": 1}, BASIS, None, False)
    assert code == 1 and out is None
    assert "임베딩 서버가 필요합니다" in lines[0]


@pytest.fixture(autouse=True)
def _keep_query_cache(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(cli, "QUERY_VECTORS", tmp_path / "query_vectors.json")


def _off_result(item: chat.ChatItem) -> ScenarioResult:
    return _result(item, [], False)


async def test_scope_leak_is_violation(session: AsyncSession) -> None:
    """[platform/bench-agent-evals] 일반 요청 검색의 어린이 책 / 섞인 결과,
    도서명으로 찾은 어린이 책"""
    library_id, ids = await library(session)
    bench = await load_bench_catalog(session, library_id)
    item = chat.build_items("11134717", bench, 1)[0]
    mixed = [ToolCall("search_collection", {"keywords": []}, [ids["일반0"], ids["어린이0"]], None)]
    run = chat.item_run(item, score(_off_result(item), bench.catalog), mixed, bench)
    assert run.scope_children == 1 and run.violations["scope_children"] == ["어린이0"]
    assert chat.exit_code([run]) == 1
    assert any("어린이 책: 1권" in line for line in chat.summary_lines([], [run]))
    found = [ToolCall("find_book", {"query": "어린이0"}, [ids["어린이0"]], None)]
    run = chat.item_run(item, score(_off_result(item), bench.catalog), found, bench)
    assert not run.violations and chat.exit_code([run]) == 0
