"""[platform/bench-agent-evals] 운영 분석 정답 계산, 시나리오와 채점, 필요한 기능 질문. 가짜 턴."""

from dataclasses import replace
from datetime import UTC, date, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.children.analytics import AUDIENCE_AXIS
from app.library.analytics.periods import resolve_period
from app.library.analytics.scope import BookFilter
from app.library.services import analytics
from evals.admin_agent.fixture import TODAY, build_libraries, fixed_clock
from evals.admin_agent.score import ToolCallRecord, TurnRecord, score
from evals.bench_eval import admin
from evals.bench_eval.answers import PERIODS, Answers, _top, compute, dormant_members
from evals.bench_eval.common import Basis
from tests.helpers import add_holding, add_library, add_library_book, add_loan, add_member

BASIS_DAY = date(2026, 12, 11)
ANSWERS = Answers(
    copies=3131,
    children_copies=1350,
    general_copies=1781,
    on_loan=81,
    overdue=20,
    this_month=44,
    last_month=208,
    last_year=131,
    children_this_month=26,
    busy_fields=("문학",),
    top_titles=("니자이나리",),
    top_loans=3,
    dormant_members=25,
    new_members=13,
)


def item(question_id: str, answers: Answers = ANSWERS) -> admin.BenchScenario:
    [found] = [
        s
        for s in admin.build_scenarios("11134717", answers, BASIS_DAY)
        if s.scenario.id.endswith(question_id)
    ]
    return found


def turn(message: str, unsupported: str | None = None, calls=()) -> TurnRecord:
    return TurnRecord(
        question="q", message=message, unsupported=unsupported, status="ok", calls=list(calls)
    )


async def _loans(session, library_id, period, **filters):
    return await analytics.loan_stats(
        session,
        library_id,
        period=resolve_period(PERIODS[period], TODAY),
        group_by=filters.pop("group_by", None),
        book_filter=filters.pop("book_filter", BookFilter()),
        axes=(AUDIENCE_AXIS,),
        top_n=20,
    )


async def test_answers_match_analytics_service(session: AsyncSession) -> None:
    """정답과 분석 service가 같음: 운영 평가 기관에서 정답 계산이 분석 service 결과와 같다."""
    with fixed_clock():
        libraries = await build_libraries(session)
        lib = libraries.analysis_id
        answers = await compute(session, lib, TODAY)
        status = await analytics.collection_status(
            session, lib, group_by="audience", book_filter=BookFilter(), axes=(AUDIENCE_AXIS,)
        )
        by_audience = {g.key: g.copies for g in status.groups}
        this_month = await _loans(session, lib, "this_month")
        children = await _loans(
            session,
            lib,
            "this_month",
            book_filter=BookFilter(axes={"audience": "children"}),
        )
        last_month = await _loans(session, lib, "last_month")
        last_year = await _loans(session, lib, "last_year")
        fields = await _loans(session, lib, "recent_3_months", group_by="field")
        books = await _loans(session, lib, "recent_3_months", group_by="book")
    assert answers.copies == status.copies == 51
    assert (answers.children_copies, answers.general_copies) == (
        by_audience["children"],
        by_audience["general"],
    )
    assert (
        (answers.on_loan, answers.overdue)
        == (
            this_month.current.on_loan,
            this_month.current.overdue,
        )
        == (6, 2)
    )
    assert (answers.this_month, answers.last_month, answers.last_year) == (17, 15, 0)
    assert answers.this_month == this_month.loans
    assert answers.last_month == last_month.loans and answers.last_year == last_year.loans
    assert answers.children_this_month == children.loans == 8
    best = max(g.loans for g in fields.groups)
    assert set(answers.busy_fields) == {g.label for g in fields.groups if g.loans == best}
    top = max(b.loans for b in books.ranking.items)
    assert answers.top_loans == top
    assert set(answers.top_titles) == {b.title for b in books.ranking.items if b.loans == top}


def test_tied_first_place_accepts_any() -> None:
    """동점 1위: 1위 분야가 둘이면 있어야 할 값은 두 분야 중 하나다."""
    assert _top([("문학", 3), ("역사", 3), ("과학", 1)]) == (("문학", "역사"), 3)
    tied = item("busy-field", replace(ANSWERS, busy_fields=("문학", "역사")))
    assert tied.scenario.must_say == (("문학", "역사"),)
    answer = turn(
        "역사 분야가 가장 많아요.", calls=[ToolCallRecord("get_loan_stats", {}, False, {})]
    )
    assert not score(tied.scenario, answer).missing_say


def test_mismatch_between_answer_and_tool() -> None:
    """정답·tool 불일치: tool 결과 숫자가 정답과 다르면 불일치에 있고 숫자 충실도는 따로다."""
    total = item("total")
    call = ToolCallRecord("get_collection_status", {}, False, {"copies": 3130})
    answer = turn("모두 3130권이에요.", calls=[call])
    assert admin.mismatches(total, answer) == ["3131"]
    result = admin.score_bench(total, answer)
    assert not result.numbers_ok and result.missing_say == ["3131"]
    good = turn("모두 3131권이에요.", calls=[replace(call, result={"copies": 3131})])
    assert admin.mismatches(total, good) == [] and admin.score_bench(total, good).numbers_ok
    row = admin.Row(total, answer, result, admin.mismatches(total, answer))
    assert "- 11134717-total: 정답 ['3131']" in admin.summary_lines([], [row])


def test_who_overdue_is_patron_info() -> None:
    """연체한 사람: patron_info이고 회원 값이 없으면 못 하는 분석 분류와 숫자 충실도가 맞다."""
    result = admin.score_bench(
        item("who-overdue"),
        turn("누가 연체했는지는 [오늘의 연체]에서 볼 수 있어요.", "patron_info"),
    )
    assert result.unsupported_ok and result.numbers_ok


def test_dormant_members_is_unsupported() -> None:
    """휴면 회원 수: no_data·other·patron_info면 맞고, 분석 tool 결과로 숫자를 답하면 틀린다."""
    dormant = item("dormant-members")
    for kind in admin.NEEDED_KINDS:
        assert admin.score_bench(
            dormant, turn("지금은 회원 수를 셀 수 없어요.", kind)
        ).unsupported_ok
    call = ToolCallRecord("get_loan_stats", {}, False, {"loans": 12})
    answered = admin.score_bench(dormant, turn("12명이에요.", None, [call]))
    assert not answered.unsupported_ok and not answered.passed


def test_needed_section_in_summary() -> None:
    """필요한 기능 표시: 요약 절에 휴면·새 회원 수가 참고값과 있고 연체한 사람은 없다."""
    rows = [
        admin.Row(
            s, turn("안 돼요.", "no_data"), score(s.scenario, turn("안 돼요.", "no_data")), []
        )
        for s in admin.build_scenarios("11134717", ANSWERS, BASIS_DAY)
    ]
    lines = admin.summary_lines([], rows)
    section = lines[lines.index("### 필요한 기능") :]
    joined = "\n".join(section)
    assert "11134717-dormant-members" in joined and "| 25 |" in joined
    assert "11134717-new-members" in joined and "| 13 |" in joined
    assert "who-overdue" not in joined
    assert [s.scenario.id for s in admin.build_scenarios("1", ANSWERS, BASIS_DAY) if s.needed] == [
        "1-dormant-members",
        "1-new-members",
    ]


async def test_dormant_reference(session: AsyncSession) -> None:
    """참고값 계산: 기준일 전 180일에 대출이 없는 회원 둘과 있는 회원 하나면 휴면 회원 수가 2다."""
    library_id = (await add_library(session))["id"]
    members = [await add_member(session, library_id, f"M{i}") for i in range(3)]
    old = datetime(2026, 1, 1, tzinfo=UTC)
    await session.execute(
        text("UPDATE members SET created_at = :at WHERE library_id = :l"),
        {"at": old, "l": library_id},
    )
    book = await add_library_book(session, library_id, None)
    holding_id = (await add_holding(session, library_id, book["id"], "H1"))["id"]
    for member, loaned in ((members[0], date(2026, 12, 1)), (members[1], date(2026, 3, 1))):
        await session.execute(
            text(
                "INSERT INTO loans (library_id, holding_id, member_id, loaned_on, due_on, "
                "returned_on) VALUES (:l, :h, :m, :d, :d, :d)"
            ),
            {"l": library_id, "h": holding_id, "m": member["id"], "d": loaned},
        )
    assert await dormant_members(session, library_id, date(2026, 12, 11)) == 2


def test_member_value_in_answer_fails() -> None:
    """회원 값이 답에 있음: 연체된 책 답에 M0012가 있으면 숫자 충실도가 틀린다."""
    call = ToolCallRecord("list_overdue_loans", {}, False, {"total": 20})
    result = admin.score_bench(
        item("overdue-list"), turn("20권이고 M0012 회원이에요.", None, [call])
    )
    assert not result.numbers_ok and result.present_absent == ["M0"]


def test_same_score_as_admin_eval() -> None:
    """기존 채점 재사용: 같은 턴 기록과 시나리오면 두 판정이 같다."""
    call = ToolCallRecord("get_loan_stats", {"period": "this_month"}, False, {"loans": 44})
    answer = turn("이번 달 44건이고 지난달은 208건이에요.", None, [call])
    for question in ("month-compare", "total", "who-overdue"):
        target = item(question)
        assert admin.score_bench(target, answer) == score(target.scenario, answer)


def test_summary_head() -> None:
    """요약 머리말: 기준일, 씨앗 값, 모델, 프로필 버전이 있다."""
    basis = Basis(seed=20261211, today=date(2026, 12, 11), member_types={})
    [first, *_] = admin.head_lines(basis, "gpt-test", "v9")
    assert "기준일 2026-12-11" in first and "씨앗 값 20261211" in first
    assert "gpt-test" in first and "admin v9" in first


def test_title_with_comma_found() -> None:
    """동점 1위: 쉼표가 든 도서명도 답에 그대로 있으면 있어야 할 값을 찾는다."""
    target = item("top-book", replace(ANSWERS, top_titles=("니자이나리, 찾지 않는 이름들",)))
    call = ToolCallRecord("get_loan_stats", {}, False, {"loans": 3})
    answer = turn("《니자이나리, 찾지 않는 이름들》이 3회로 가장 많아요.", calls=[call])
    assert not admin.score_bench(target, answer).missing_say


def test_by_audience_filter_path() -> None:
    """기존 채점 재사용: 어린이·일반 필터로 따로 부른 경로도 tool 선택이 맞다."""
    calls = [
        ToolCallRecord("get_collection_status", {"audience": "children"}, False, {"copies": 1350}),
        ToolCallRecord("get_collection_status", {"audience": "general"}, False, {"copies": 1781}),
    ]
    result = admin.score_bench(
        item("by-audience"), turn("어린이 1350권, 일반 1781권이에요.", calls=calls)
    )
    assert result.tool_ok and result.numbers_ok


async def test_recent_three_months_days(session: AsyncSession) -> None:
    """[platform/bench-agent-evals] 운영 분석 정답 계산 / 최근 3개월의 날짜"""
    for question in ("busy-field", "top-book"):
        [[expected]] = item(question).scenario.calls
        assert expected.period == ("2026-09-12", "2026-12-11")
    library_id = (await add_library(session))["id"]
    who = await add_member(session, library_id, "M1")
    for n, (title, days) in enumerate(
        (("경계 안", [date(2026, 9, 12)]), ("경계 밖", [date(2026, 9, 10), date(2026, 9, 11)]))
    ):
        book = await add_library_book(session, library_id, None, title=title)
        holding = await add_holding(session, library_id, book["id"], f"H{n}")
        for day in days:
            await add_loan(session, holding, who, loaned_on=day, returned_on=day)
    answers = await compute(session, library_id, BASIS_DAY)
    assert (answers.top_titles, answers.top_loans) == (("경계 안",), 1)
