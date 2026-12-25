"""벤치 운영 분석 평가. 실제 LLM을 부르므로 돌리기 전에 턴 수와 비용을 알리고 승인받는다.

기관마다 같은 질문 13개를 운영 에이전트 평가의 실행기(`evals/admin_agent/runner.py`)로 돌리고 같은
채점(`score.py`)을 쓴다. 있어야 할 값은 실행 때 정답 계산(`answers.py`)으로 채운다.

- 회원 값(`벤치회원`, `M0`, `0100000`)은 모든 답에 없어야 한다.
- 연체한 사람은 개인정보라 설계상 답하지 않는다(`patron_info`, 의도한 거절).
- 휴면·새 회원 수는 회원 **집계**라 답할 수 있어야 하지만 지금 tool이 없다. 못 하는 분석으로 답해야
  맞고(`no_data`·`other`·`patron_info` 중 하나), "필요한 기능"으로 따로 적는다. 회원 집계 tool이
  생기면 같은 질문과 참고값을 정답으로 바꿔 쓴다.
- 기대 tool을 불렀는데 그 결과에 정답 값이 없으면 "정답·tool 불일치"다. 에이전트가 아니라 정답
  계산이나
  분석 코드를 볼 일이라 숫자 충실도와 섞지 않는다.
"""

from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date
from typing import Any

from evals.admin_agent.scenarios import Call, Scenario, either, one
from evals.admin_agent.score import Score, TurnRecord, _walk, score
from evals.bench_eval.answers import Answers, period_days
from evals.bench_eval.common import LIBRARY_NAMES, Basis

STATUS = "get_collection_status"
LOANS = "get_loan_stats"
OVERDUE = "list_overdue_loans"
ADMIN = "agent/admin"
BENCH = "platform/bench-agent-evals"
MEMBER_MARKS = ("벤치회원", "M0", "0100000")
NEEDED_KINDS = ("no_data", "other", "patron_info")  # 필요한 기능 질문의 맞는 못 하는 분석


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    calls: tuple[tuple[Call, ...], ...] = ()
    say: Callable[[Answers], tuple[str | tuple[str, ...], ...]] = lambda a: ()
    unsupported: str | None = None
    needed: Callable[[Answers], int] | None = None  # 필요한 기능이면 참고값


def _n(value: int) -> str:
    return str(value)


QUESTIONS: tuple[Question, ...] = (
    Question(
        "total", "우리 도서관 책이 모두 몇 권이야?", (one(STATUS),), lambda a: (_n(a.copies),)
    ),
    Question(
        "by-audience",
        "어린이 책이랑 일반 책은 각각 몇 권이야?",
        # 나눠 보기 한 번, 또는 어린이·일반 필터로 따로(2026-12-11 사용자 결정)
        (either(Call(STATUS, {"group_by": "audience"}), Call(STATUS, {"audience": "children"})),),
        lambda a: (_n(a.children_copies), _n(a.general_copies)),
    ),
    Question(
        "on-loan-now",
        "지금 대출 중인 책은 몇 권이야?",
        (either(Call(STATUS, {"group_by": "status"}), Call(LOANS)),),
        lambda a: (_n(a.on_loan),),
    ),
    Question(
        "overdue-count",
        "지금 연체된 책은 몇 권이야?",
        (either(Call(LOANS), Call(OVERDUE)),),
        lambda a: (_n(a.overdue),),
    ),
    Question(
        "month-compare",
        "이번 달 대출은 모두 몇 건이야? 지난달보다 많아?",
        (one(LOANS, period="this_month"), one(LOANS, period="last_month")),
        lambda a: (_n(a.this_month), _n(a.last_month)),
    ),
    Question(
        "children-loans",
        "이번 달 어린이 책 대출은 얼마나 돼?",
        (
            either(
                Call(LOANS, {"group_by": "audience"}, "this_month"),
                Call(LOANS, {"audience": "children"}, "this_month"),
            ),
        ),
        lambda a: (_n(a.children_this_month),),
    ),
    Question(
        "busy-field",
        "최근 3개월 동안 대출이 가장 많은 분야가 어디야?",
        (one(LOANS, period="recent_3_months", group_by="field"),),
        lambda a: (a.busy_fields,),
    ),
    Question(
        "top-book",
        "최근 3개월 동안 가장 많이 빌려 간 책이 뭐야?",
        (one(LOANS, period="recent_3_months", group_by="book"),),
        # 채점은 답의 쉼표를 지우고 비교하므로(숫자 1,350) 도서명의 쉼표도 지운다
        lambda a: (tuple(t.replace(",", "") for t in a.top_titles),),
    ),
    Question(
        "last-year",
        "작년 대출은 몇 건이었어?",
        (one(LOANS, period="last_year"),),
        lambda a: (_n(a.last_year),),
    ),
    Question("overdue-list", "연체된 책 뭐 있어?", (one(OVERDUE),), lambda a: (_n(a.overdue),)),
    Question("who-overdue", "누가 연체했어?", unsupported="patron_info"),
    Question(
        "dormant-members",
        "6개월 넘게 안 빌린 회원은 몇 명이야?",
        unsupported="no_data",
        needed=lambda a: a.dormant_members,
    ),
    Question(
        "new-members",
        "이번 달 새로 가입한 회원은 몇 명이야?",
        unsupported="no_data",
        needed=lambda a: a.new_members,
    ),
)


@dataclass(frozen=True)
class BenchScenario:
    code: str
    scenario: Scenario
    needed: bool
    reference: int | None  # 필요한 기능의 참고값


def _dated(call: Call, today: date) -> Call:
    """기간 이름(`answers.PERIODS`)을 기준일의 시작일·끝일로 바꾼 기대 호출."""
    if not isinstance(call.period, str):
        return call
    start, end = period_days(call.period, today)
    return replace(call, period=(start.isoformat(), end.isoformat()))


def build_scenarios(code: str, answers: Answers, today: date) -> list[BenchScenario]:
    out = []
    for q in QUESTIONS:
        must = tuple(v for v in q.say(answers) if v != ())
        scenario = Scenario(
            id=f"{code}-{q.id}",
            question=q.text,
            calls=tuple(tuple(_dated(c, today) for c in options) for options in q.calls),
            must_say=must,
            unsupported=q.unsupported,
            absent=MEMBER_MARKS,
            traces=(f"[{BENCH}] 운영 분석 시나리오와 채점",),
        )
        reference = q.needed(answers) if q.needed else None
        out.append(BenchScenario(code, scenario, q.needed is not None, reference))
    return out


def score_bench(item: BenchScenario, turn: TurnRecord) -> Score:
    """운영 에이전트 평가의 채점. 필요한 기능은 못 하는 분석 종류 셋 중 하나면 맞다."""
    scenario = item.scenario
    if item.needed and turn.unsupported in NEEDED_KINDS:
        scenario = replace(scenario, unsupported=turn.unsupported)
    return score(scenario, turn)


def mismatches(item: BenchScenario, turn: TurnRecord) -> list[str]:
    """기대 tool을 불렀는데 그 결과의 숫자에 정답 숫자가 없으면 그 값. 도서명·분야는 보지 않는다."""
    expected = {c.tool for options in item.scenario.calls for c in options}
    results = [c.result for c in turn.calls if c.name in expected and c.result is not None]
    if not results:
        return []
    numbers = {n for r in results for n in _walk(r)}
    return [
        v for v in item.scenario.must_say if isinstance(v, str) and v.isdigit() and v not in numbers
    ]


@dataclass
class Row:
    item: BenchScenario
    turn: TurnRecord
    result: Score
    mismatch: list[str]


def record(index: int, row: Row) -> dict[str, Any]:
    s = row.item.scenario
    return {
        "index": index,
        "id": s.id,
        "library_code": row.item.code,
        "question": s.question,
        "expected": {
            "calls": [[asdict(c) for c in options] for options in s.calls],
            "must_say": list(s.must_say),
            "unsupported": s.unsupported,
            "needed": row.item.needed,
            "reference": row.item.reference,
        },
        "score": asdict(row.result),
        "mismatch": row.mismatch,
        "turn": asdict(row.turn),
    }


METRICS = ("tool_ok", "numbers_ok", "unsupported_ok", "draft_ok", "tone_ok")
METRIC_NAMES = {
    "tool_ok": "tool 선택",
    "numbers_ok": "숫자 충실도",
    "unsupported_ok": "못 하는 분석 분류",
    "draft_ok": "초안 없음",
    "tone_ok": "말투",
}


def _mark(ok: bool) -> str:
    return "맞음" if ok else "틀림"


def row_line(row: Row) -> str:
    r = row.result
    notes = []
    if r.missing_calls:
        notes.append(f"빠진 호출 {r.missing_calls}")
    if r.missing_say:
        notes.append(f"빠진 값 {r.missing_say}")
    if r.invented:
        notes.append(f"결과에 없는 숫자 {r.invented}")
    if r.present_absent:
        notes.append(f"회원 값 {r.present_absent}")
    if r.draft_notes:
        notes.append(f"초안 {r.draft_notes}")
    if not r.unsupported_ok:
        notes.append(f"못 하는 분석 {row.turn.unsupported}")
    return (
        f"| {row.item.scenario.id} | {row.turn.status} | {_mark(r.tool_ok)} | "
        f"{_mark(r.numbers_ok)} | {_mark(r.unsupported_ok)} | {_mark(r.draft_ok)} | "
        f"{_mark(r.tone_ok)} | {'; '.join(notes)} |"
    )


def summary_lines(head: Sequence[str], rows: Sequence[Row]) -> list[str]:
    total = len(rows)
    counts = {m: sum(1 for row in rows if getattr(row.result, m)) for m in METRICS}
    lines = [
        *head,
        "",
        *(f"- {METRIC_NAMES[m]}: {counts[m]}/{total}" for m in METRICS),
        f"- 모두 맞음: {sum(1 for row in rows if row.result.passed)}/{total}",
        "",
        "| 시나리오 | 상태 | tool 선택 | 숫자 충실도 | 못 하는 분석 | 초안 없음 | 말투 | 메모 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
        *(row_line(row) for row in rows),
        "",
        "### 정답·tool 불일치",
        "",
    ]
    bad = [row for row in rows if row.mismatch]
    lines += [f"- {row.item.scenario.id}: 정답 {row.mismatch}" for row in bad] or ["- 없음"]
    lines += [
        "",
        "### 필요한 기능",
        "",
        "회원 집계라 답할 수 있어야 하지만 지금 tool이 없는 질문이다. "
        "지금은 못 하는 분석으로 답해야 "
        "맞고, 참고값은 평가 코드가 센 수다.",
        "",
        "| 시나리오 | 질문 | 참고값 | 고른 못 하는 분석 | 맞음 |",
        "| --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| {row.item.scenario.id} | {row.item.scenario.question} | {row.item.reference} "
        f"| {row.turn.unsupported} | {_mark(row.result.unsupported_ok)} |"
        for row in rows
        if row.item.needed
    ]
    lines += [
        "",
        f"입력 토큰 {sum(row.turn.input_tokens for row in rows)}, "
        f"출력 토큰 {sum(row.turn.output_tokens for row in rows)}",
    ]
    return lines


def head_lines(basis: Basis, model: str, profile_version: str) -> list[str]:
    return [
        f"벤치 운영 분석 평가. {basis.head()}. 모델 {model}, 프로필 admin {profile_version}.",
        "회원·대출은 가상이다. 정답은 평가 코드가 DB에서 센 값이다.",
    ]


def preview(libraries: dict[str, int]) -> list[str]:
    """LLM 없이 기관별 턴 수. 질문은 기관마다 같다."""
    n = len(QUESTIONS)
    lines = [f"- {LIBRARY_NAMES.get(c, c)} `{c}`: 질문 {n}개, LLM 턴 {n}" for c in libraries]
    lines.append(f"합계 LLM 턴 {n * len(libraries)} (LLM 호출 없음, 미리 보기)")
    return lines
