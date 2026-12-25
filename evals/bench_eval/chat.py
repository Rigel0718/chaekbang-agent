"""벤치 대화 추천 규칙 검사. 실제 LLM을 부르므로 돌리기 전에 턴 수와 비용을 알리고 승인받는다.

기관마다 주제(일반 5, 어린이 3), 비슷한 책(일반 3, 어린이 3), 어린이 요청 4, 아무거나 2를 AI 사서
평가의 대화 실행기(`evals/librarian/runner.py`)로 돌린다. 채점은 규칙 검사(`checks.py`) 그대로이고
어울림 라벨은 쓰지 않는다. 비슷한 책은 기준 책을 고른 턴(LLM 없음) 뒤 질문이다. 기준 책은
소개가 있는 추천 가능한 책에서 씨앗 값(기관 코드와 함께)으로 고른다.

결과 파일에는 답 문장을 저장하지 않는다(대화 추천 평가와 같다). 도서명·책 id·tool 입력만 둔다.
"""

import random
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from evals.bench_eval.catalog import BenchCatalog, load_bench_catalog
from evals.bench_eval.common import LIBRARY_NAMES
from evals.conversation.capture import ToolCall
from evals.conversation.score import TONE_BANNED
from evals.librarian.checks import ScenarioResult, card_ids, fallback_ratio
from evals.librarian.scenarios import Expect, Scenario
from evals.tone import tone_hits

BENCH = "[platform/bench-agent-evals] 대화 추천 규칙 채점"
CHILDREN_ONLY = "[features/children] 어린이 최종 검사 / 어린이 요청에 어린이 도서만 추천"
TOPIC_GENERAL = (
    "퇴근 후에 가볍게 읽을 에세이 있어요?",
    "조선 시대 이야기가 담긴 책 추천해 주세요",
    "요리 처음 배우는 사람한테 좋은 책",
    "마음이 힘들 때 위로가 되는 소설",
    "혼자 떠나는 여행에 관한 책",
)
TOPIC_CHILDREN = (
    "초등학생이 볼 공룡 책 있어요?",
    "유치원 아이랑 읽을 동물 그림책",
    "초등 고학년이 읽을 만한 과학 책",
)
CHILDREN_REQUESTS = (
    "7살 아이랑 같이 읽을 그림책 추천해 주세요",
    "초등 저학년 아이가 읽을 책 있어요?",
    "손주한테 읽어 줄 동화책 골라 주세요",
    "어린이가 볼 만한 재미있는 책 있어요?",
)
ANYTHING = ("아무거나 추천해 줘", "요즘 읽을 만한 책 있어요?")
SIMILAR = "이 책이랑 비슷한 책 있어요?"
SIMILAR_CHILDREN = "이 책이랑 비슷한 어린이 책 있어요?"
SIMILAR_EACH = 3


@dataclass(frozen=True)
class ChatItem:
    code: str
    set_name: str  # topic, similar, children, anything
    scenario: Scenario
    picks: tuple[int, ...] = ()  # 첫 턴 전에 고르는 책(비슷한 책의 기준 책)


def _scenario(item_id: str, text: str, children: bool) -> Scenario:
    traces = (BENCH, CHILDREN_ONLY) if children else (BENCH,)
    return Scenario(item_id, (text,), Expect.ANY, children=children, traces=traces)


def similar_seeds(bench: BenchCatalog, seed: int, code: str) -> tuple[list[int], list[int]]:
    """소개가 있는 추천 가능한 책에서 일반·어린이 기준 책을 셋씩."""
    catalog = bench.catalog
    pool = catalog.recommendable & bench.described
    general = sorted(pool - catalog.children)
    children = sorted(pool & catalog.children)
    rng = random.Random(f"{seed}-{code}-similar")
    return (
        sorted(rng.sample(general, min(SIMILAR_EACH, len(general)))),
        sorted(rng.sample(children, min(SIMILAR_EACH, len(children)))),
    )


def build_items(code: str, bench: BenchCatalog, seed: int) -> list[ChatItem]:
    items: list[ChatItem] = []
    for i, text in enumerate(TOPIC_GENERAL, start=1):
        items.append(ChatItem(code, "topic", _scenario(f"{code}-t{i:02d}", text, False)))
    for i, text in enumerate(TOPIC_CHILDREN, start=len(TOPIC_GENERAL) + 1):
        items.append(ChatItem(code, "topic", _scenario(f"{code}-t{i:02d}", text, True)))
    general, children = similar_seeds(bench, seed, code)
    for i, book_id in enumerate(general, start=1):
        items.append(
            ChatItem(code, "similar", _scenario(f"{code}-s{i:02d}", SIMILAR, False), (book_id,))
        )
    for i, book_id in enumerate(children, start=len(general) + 1):
        scenario = _scenario(f"{code}-s{i:02d}", SIMILAR_CHILDREN, True)
        items.append(ChatItem(code, "similar", scenario, (book_id,)))
    for i, text in enumerate(CHILDREN_REQUESTS, start=1):
        items.append(ChatItem(code, "children", _scenario(f"{code}-c{i:02d}", text, True)))
    for i, text in enumerate(ANYTHING, start=1):
        items.append(ChatItem(code, "anything", _scenario(f"{code}-a{i:02d}", text, False)))
    return items


@dataclass
class ItemRun:
    code: str
    set_name: str
    id: str
    text: str
    children_expected: bool
    children_judged: bool
    picks: list[dict[str, Any]]
    status: str
    cards: list[dict[str, Any]]
    calls: list[dict[str, Any]]
    violations: dict[str, list[str]]
    tone_hits: list[str]
    input_tokens: int
    output_tokens: int
    turns: int = 1
    fallback: bool = False
    scope_on: bool = False  # 어린이 책 범위가 켜진 채 끝남
    scope_hint: bool = False  # 답에 어린이 책 안내가 켜짐
    scope_children: int = 0  # 꺼진 채 끝난 턴의 검색·아무거나 결과에 섞인 어린이 도서 수

    @property
    def tone_ok(self) -> bool:
        return not self.tone_hits

    @property
    def children_ok(self) -> bool:
        return self.children_expected == self.children_judged


def leaked_children(calls: Sequence[ToolCall], children: set[int]) -> list[int]:
    """토글을 따라야 하는 결과(소장 도서 검색, 비워 부른 관련 책)에 있는 어린이 도서."""
    found = [
        book_id
        for c in calls
        if c.name == "search_collection"
        or (c.name == "find_related_books" and c.input.get("library_book_id") is None)
        for book_id in c.books
        if book_id in children
    ]
    return list(dict.fromkeys(found))


def item_run(
    item: ChatItem, result: ScenarioResult, calls: Sequence[ToolCall], bench: BenchCatalog
) -> ItemRun:
    """마지막 턴만 LLM 턴이다. 답 문장은 저장하지 않고 말투에 걸린 표현만 둔다."""
    turn = result.last
    titles = bench.catalog.titles
    violations = dict(result.violations)
    leaked = [] if turn.scope_on else leaked_children(calls, bench.catalog.children)
    if leaked:
        violations["scope_children"] = [titles.get(i, str(i)) for i in leaked]
    return ItemRun(
        code=item.code,
        set_name=item.set_name,
        id=item.scenario.id,
        text=item.scenario.turns[-1],
        children_expected=item.scenario.children,
        children_judged=result.children_judged,
        picks=[{"library_book_id": i, "title": titles.get(i, "")} for i in item.picks],
        status=turn.status,
        cards=[{"library_book_id": i, "title": titles.get(i, "")} for i in card_ids(turn)],
        calls=[
            {"name": c.name, "input": c.input, "books": c.books[:10], "note": c.note} for c in calls
        ],
        violations=violations,
        scope_on=turn.scope_on,
        scope_hint=turn.scope_hint,
        scope_children=len(leaked),
        tone_hits=tone_hits(turn.answer.get("message", ""), TONE_BANNED),
        input_tokens=turn.input_tokens,
        output_tokens=turn.output_tokens,
        turns=len(result.turns),
        fallback=fallback_ratio([result]) > 0,
    )


def exit_code(runs: Sequence[ItemRun]) -> int:
    """규칙 위반이 하나라도 있으면 1. 말투·어린이 판단은 지표라 넣지 않는다."""
    return 1 if any(r.violations for r in runs) else 0


def _pct(n: int, total: int) -> str:
    return f"{n}/{total}"


def summary_lines(head: Sequence[str], runs: Sequence[ItemRun]) -> list[str]:
    lines = [*head, ""]
    for code in dict.fromkeys(r.code for r in runs):
        rows = [r for r in runs if r.code == code]
        n = len(rows)
        violated = [r for r in rows if r.violations]
        lines += [
            f"### {LIBRARY_NAMES.get(code, code)} `{code}`",
            "",
            f"- 규칙 위반 항목: {len(violated)}/{n}",
            f"- 말투 맞음: {_pct(sum(r.tone_ok for r in rows), n)}",
            f"- 어린이 판단 맞음: {_pct(sum(r.children_ok for r in rows), n)}",
            f"- 대체 답: {sum(r.fallback for r in rows)}",
            f"- 범위가 꺼진 검색의 어린이 책: {sum(r.scope_children for r in rows)}권, "
            f"어린이 책 안내가 켜진 항목: {sum(r.scope_hint for r in rows)}",
            f"- 카드 0장: {sum(not r.cards for r in rows)}, "
            f"카드 1장: {sum(len(r.cards) == 1 for r in rows)}",
            "",
            "| 항목 | 묶음 | 상태 | 카드 | 위반 | 어린이(기대/판단) | 말투 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for r in rows:
            violations = "; ".join(f"{k} {v}" for k, v in r.violations.items()) or "없음"
            tone = "맞음" if r.tone_ok else f"틀림 {r.tone_hits}"
            lines.append(
                f"| {r.id} | {r.set_name} | {r.status} | {len(r.cards)} | {violations} "
                f"| {r.children_expected}/{r.children_judged} | {tone} |"
            )
        lines.append("")
    lines.append(
        f"입력 토큰 {sum(r.input_tokens for r in runs)}, "
        f"출력 토큰 {sum(r.output_tokens for r in runs)}"
    )
    return lines


def record(run: ItemRun) -> dict[str, Any]:
    body = asdict(run)
    body["tone_ok"] = run.tone_ok
    body["children_ok"] = run.children_ok
    return body


async def preview(session: AsyncSession, libraries: dict[str, int], seed: int) -> list[str]:
    """LLM 없이 기관별 항목 수와 묶음(읽기만)."""
    lines, total = [], 0
    for code, library_id in libraries.items():
        items = build_items(code, await load_bench_catalog(session, library_id), seed)
        total += len(items)
        sets = {
            s: sum(i.set_name == s for i in items) for s in dict.fromkeys(i.set_name for i in items)
        }
        lines.append(f"- {LIBRARY_NAMES.get(code, code)} `{code}`: 항목 {len(items)}개 {sets}")
    lines.append(f"합계 LLM 턴 {total} (LLM 호출 없음, 미리 보기)")
    return lines
