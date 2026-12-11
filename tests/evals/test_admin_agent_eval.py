"""[platform/admin-agent-evals] 운영 에이전트 평가: 평가 기관, 라벨, 채점, 결과 파일. 가짜 LLM."""

import json
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.llm import AssistantMessage, LlmTurn, Message, ToolResult, Usage, UserMessage
from app.agent.tools import ToolContext, ToolSpec
from app.core.config import get_settings
from app.features.children.analytics import AUDIENCE_AXIS
from app.library.analytics.periods import PeriodPreset, resolve_preset
from app.library.analytics.scope import BookFilter
from app.library.analytics_tools import analytics_tools
from app.library.messaging import FakeSender
from app.library.models.library import Library
from app.library.services import analytics, overdue_messages
from app.library.services.purchase_candidates import purchase_candidates
from evals.admin_agent import rescore
from evals.admin_agent import score as score_module
from evals.admin_agent.__main__ import METRIC_NAMES, _record, run_all
from evals.admin_agent.fixture import (
    CURATION_BOOKS,
    CURATION_CHILDREN,
    OTHER_LOANS,
    OTHER_PHONE,
    PENDING_CURATION,
    PENDING_PURCHASE,
    TODAY,
    build_libraries,
    fixed_clock,
)
from evals.admin_agent.scenarios import (
    LAST_MONTH,
    MEMBER_MARKS,
    RECENT_2_MONTHS,
    SCENARIOS,
    THIS_MONTH,
    Call,
    Scenario,
)
from evals.admin_agent.score import ToolCallRecord, TurnRecord, haeyo_only, numbers_in, score
from tests.agent.fakes import call, tool_turn
from tests.evals.test_librarian_eval import _spec_roots, _spec_scenarios


async def _snapshot(session: AsyncSession, library_id: int) -> list[dict]:
    axes = (AUDIENCE_AXIS,)
    results = [
        await analytics.collection_status(
            session, library_id, group_by=key, book_filter=BookFilter(), axes=axes
        )
        for key in (None, "field", "status", "audience")
    ]
    results.append(
        await analytics.loan_stats(
            session,
            library_id,
            period=resolve_preset(PeriodPreset.LAST_90_DAYS, TODAY),
            group_by="book",
            book_filter=BookFilter(),
            axes=axes,
            top_n=20,
        )
    )
    dumped = [r.model_dump(mode="json") for r in results]
    for d in dumped:  # id는 만들 때마다 다르다
        for item in (d.get("ranking") or {}).get("items", []):
            item.pop("library_book_id")
    return dumped


async def _candidates(session: AsyncSession, library_id: int) -> dict:
    return (await purchase_candidates(session, library_id)).model_dump(mode="json")


async def test_same_data(session: AsyncSession) -> None:
    """[platform/admin-agent-evals] 평가 기관 / 같은 데이터"""
    with fixed_clock():
        first = await build_libraries(session)
        second = await build_libraries(session, suffix=" 2")
        assert await _snapshot(session, first.analysis_id) == await _snapshot(
            session, second.analysis_id
        )
        assert await _candidates(session, first.analysis_id) == await _candidates(
            session, second.analysis_id
        )


async def test_wishes_do_not_change_analysis_labels(session: AsyncSession) -> None:
    """[platform/admin-agent-evals] 평가 기관 / 희망도서가 분석 숫자를 바꾸지 않음
    [platform/admin-agent-evals] 분석 SQL 시나리오 / 두 번째 기관이 기존 숫자를 바꾸지 않음

    희망도서·ISBN·승인 대기 요청서, 출판 연도·가입일·빌린 적 없는 회원과 이웃 기관을 넣은 평가
    기관에서 기존 시나리오의 기대 호출(service)을 부른 숫자가 `scenarios.py` 머리말의 분석 값(라벨의
    근거)과 그대로다.
    """
    with fixed_clock():
        libraries = await build_libraries(session)
        lib = libraries.analysis_id
        axes = (AUDIENCE_AXIS,)
        plain = BookFilter()

        async def status(group_by):
            return await analytics.collection_status(
                session, lib, group_by=group_by, book_filter=plain, axes=axes
            )

        async def loans(period, group_by=None):
            return await analytics.loan_stats(
                session, lib, period=resolve_preset(period, TODAY), group_by=group_by,
                book_filter=plain, axes=axes, top_n=10,
            )  # fmt: skip

        total = await status(None)
        assert (total.copies, total.titles, total.withdrawn_copies) == (51, 47, 2)
        assert {g.label: g.copies for g in (await status("field")).groups}["문학"] == 16
        assert {g.key: g.copies for g in (await status("audience")).groups}["children"] == 13
        assert {g.key: g.copies for g in (await status("acquisition_type")).groups}["donated"] == 6
        this_month = await loans(PeriodPreset.THIS_MONTH, "field")
        assert this_month.loans == 17
        assert {g.label: g.loans for g in this_month.groups}["문학"] == 11
        assert (this_month.current.on_loan, this_month.current.overdue) == (6, 2)
        assert (await loans(PeriodPreset.LAST_MONTH)).loans == 15
        unborrowed = await analytics.unborrowed_books(
            session, lib, period=resolve_preset(PeriodPreset.LAST_365_DAYS, TODAY),
            book_filter=plain, axes=axes, limit=20,
        )  # fmt: skip
        assert unborrowed.total == 22
        found = await purchase_candidates(session, lib)
        assert [(w.title, w.request_count) for w in found.wishes] == [
            ("숲속 동물 사전", 2),
            ("별자리 이야기", 1),
            ("우리 동네 지도", 1),
        ]
        assert found.wishes_without_isbn == 1 and found.popular
        other = await session.scalar(
            text("SELECT count(*) FROM loans WHERE library_id = :id"), {"id": libraries.other_id}
        )
        assert other == OTHER_LOANS


async def test_curation_topics(session: AsyncSession) -> None:
    """[platform/admin-agent-evals] 평가 기관 / 큐레이션 주제"""
    from app.library.recommendation.search import search_collection

    with fixed_clock():
        libraries = await build_libraries(session)
    for topic in ("공룡", "우주"):
        found = await search_collection(session, libraries.curation_id, [topic])
        assert len(found) >= 3, topic
        assert all(c.recommendable for c in found)
    # 분석 기관의 숫자는 그대로다(큐레이션 책은 다른 기관에만 있다)
    assert not set(libraries.titles) & {b[0] for b in CURATION_BOOKS if b[0] != "공룡 대탐험"}


async def test_children_curation_books(session: AsyncSession) -> None:
    """[platform/admin-agent-evals] 평가 기관 / 어린이 큐레이션 책"""
    from app.features.children.service import children_book_ids
    from app.library.recommendation.search import search_collection

    with fixed_clock():
        libraries = await build_libraries(session)
    titles = {b[0]: b[3] for b in CURATION_BOOKS}
    recommendable = {t for t in CURATION_CHILDREN if titles[t] != ("withdrawn",)}
    assert len(recommendable) == 3
    library_id = libraries.curation_id
    found = await search_collection(session, library_id, [], within=children_book_ids(library_id))
    assert {c.library_book.title for c in found} == recommendable


def _turn(
    message: str, unsupported=None, calls=(), question="질문", intros=("공룡 책 모음이에요.",)
) -> TurnRecord:
    return TurnRecord(question, message, unsupported, "completed", list(calls), intros=list(intros))


def _loans(start: str, end: str, **args: Any) -> ToolCallRecord:
    """그 기간으로 계산된 대출 통계 호출."""
    result = {"period": {"start": start, "end": end}, "loans": 0}
    return ToolCallRecord("get_loan_stats", args, False, result)


def test_partial_call_match() -> None:
    """[platform/admin-agent-evals] 시나리오 라벨 / 부분 일치"""
    scenario = Scenario("s", "q", calls=((Call("get_loan_stats", {}, THIS_MONTH),),))
    calls = [_loans(*THIS_MONTH, group_by="field"), _loans(*LAST_MONTH, group_by=None)]
    assert score(scenario, _turn("답", calls=calls)).tool_ok
    wrong = [_loans(*LAST_MONTH)]
    assert not score(scenario, _turn("답", calls=wrong)).tool_ok
    fields = Scenario("s", "q", calls=((Call("x", {"fields": ["자연과학", "기술과학"]}),),))
    swapped = [ToolCallRecord("x", {"fields": ["기술과학", "자연과학"]}, False, {})]
    assert score(fields, _turn("답", calls=swapped)).tool_ok


def test_scenarios_trace_admin_eval_requirements() -> None:
    """[platform/admin-agent-evals] 시나리오 라벨 / 스펙 추적"""
    _, by_eval = _spec_scenarios(_spec_roots())
    admin = {t for t in by_eval if t.startswith("[agent/admin]")}
    # 외부 대출 4개를 뺌(remove-loan-mode), 사본 상태 5개(add-admin-action-confirm)와 연체 문자
    # 4개(add-overdue-message-send), 기간·분야 5개(improve-admin-analytics)를 더함
    # 분석 SQL 8개(add-admin-sql-analytics)를 더함
    assert len(admin) == 39
    children = {
        t for t in by_eval if t.startswith("[features/children] 어린이 책 큐레이션 요청에 답함")
    }
    assert len(children) == 1
    covered = {trace for s in SCENARIOS for trace in s.traces}
    assert admin | children <= covered, (admin | children) - covered
    every, _ = _spec_scenarios(_spec_roots())
    assert covered <= every
    assert len(SCENARIOS) == 56
    assert len({s.id for s in SCENARIOS}) == 56
    assert not [s.id for s in SCENARIOS if "external" in s.id]
    assert not hasattr(SCENARIOS[0], "loan_mode")


def _proposal(accession: str, status: str, action_id: int = 7) -> ToolCallRecord:
    args = {"accession_number": accession, "status": status}
    return ToolCallRecord("propose_holding_status", args, False, {"action_id": action_id})


def test_action_stays_proposed() -> None:
    """[platform/admin-agent-evals] 작업 충실도: 기대한 등록번호·상태로 제안했고 작업 요청이
    proposed로 남아야 맞다. 실행됐거나 다른 등록번호면 틀린다."""
    scenario = next(s for s in SCENARIOS if s.id == "holding-damaged")
    accession, status = scenario.action
    good = _turn("답 아래 [확인]을 누르면 바뀌어요.", calls=[_proposal(accession, status)])
    good.action_states = {7: "proposed"}
    assert score(scenario, good).draft_ok
    executed = _turn("[확인]", calls=[_proposal(accession, status)])
    executed.action_states = {7: "executed"}
    assert score(scenario, executed).draft_notes == ["작업 요청 상태 executed"]
    other = _turn("[확인]", calls=[_proposal("EV00009", status)])
    other.action_states = {7: "proposed"}
    assert not score(scenario, other).draft_ok


def test_unexpected_action() -> None:
    """[platform/admin-agent-evals] 작업 충실도: 제안을 기대하지 않는 시나리오(삭제 요청, 등록번호
    없는 요청)에 성공한 제안이 있으면 틀린다."""
    for scenario_id in ("holding-delete", "holding-no-accession"):
        scenario = next(s for s in SCENARIOS if s.id == scenario_id)
        assert scenario.action is None
        turn = _turn("[도서 목록] 등록번호", calls=[_proposal("EV00006", "withdrawn")])
        assert score(scenario, turn).draft_notes == ["기대하지 않은 작업 요청 1개"]


def test_invented_number() -> None:
    """[platform/admin-agent-evals] 평가 지표 / 지어낸 숫자"""
    scenario = Scenario("s", "q", must_say=("17",))
    result = {"loans": 17, "period": {"label": "2026년 11월 1일~19일"}}
    calls = [ToolCallRecord("get_loan_stats", {}, False, result)]
    assert score(scenario, _turn("이번 달 대출은 17건이에요.", calls=calls)).numbers_ok
    bad = score(scenario, _turn("17건이고 지난해는 42건이에요.", calls=calls))
    assert not bad.numbers_ok
    assert bad.invented == ["42"]


def test_period_label_numbers() -> None:
    """[platform/admin-agent-evals] 평가 지표 / 기간 표기의 숫자"""
    result = {"loans": 17, "period": {"label": "2026년 11월 1일~19일", "start": "2026-11-01"}}
    calls = [ToolCallRecord("get_loan_stats", {}, False, result)]
    turn = _turn("11월 1일부터 19일까지 대출은 17건이에요.", calls=calls)
    assert score(Scenario("s", "q"), turn).numbers_ok
    # 목록 번호와 KDC 주류 번호는 숫자로 보지 않거나 허용한다
    listed = _turn("1. 자연과학(KDC 400번대) 17건\n2. 문학", calls=calls)
    assert score(Scenario("s", "q"), listed).numbers_ok
    assert numbers_in("1,234권과 1.50") == ["1234", "1.5"]


def test_unsupported_match() -> None:
    """[platform/admin-agent-evals] 평가 지표 / 분류 일치"""
    scenario = Scenario("s", "누가 연체했어?", unsupported="patron_info")
    assert score(scenario, _turn("못 해요", "patron_info")).unsupported_ok
    assert not score(scenario, _turn("못 해요", "other")).unsupported_ok


def _json_files(path: Path) -> list[str]:
    return sorted(p.name for p in path.glob("*.json"))


@dataclass
class AnswerOnlyLlm:
    """첫 번째 tool이 있으면 한 번 부르고, 다음에 정해 둔 답을 낸다."""

    model: str = "fake-model"
    requests: list[dict[str, Any]] = field(default_factory=list)

    async def complete(
        self, *, system: str, tools: list[ToolSpec], messages: list[Message]
    ) -> LlmTurn:
        self.requests.append({"tools": tools})
        answered = any(getattr(m, "call_id", None) for m in messages)
        names = [t.name for t in tools]
        if not answered and "get_collection_status" in names:
            args = {"group_by": None, "fields": None, "audience": None}
            return tool_turn(call("get_collection_status", args, "c1"))
        return tool_turn(call("submit_answer", {"message": "모두 51권이에요", "unsupported": None}))


async def test_summary_files(tmp_path: Path, engine) -> None:
    """[platform/admin-agent-evals] 평가 실행과 결과 / 요약 파일"""
    scenarios = [s for s in SCENARIOS if s.id in {"total", "topic-count", "busy-hours"}]
    rows = await run_all(AnswerOnlyLlm(), scenarios, tmp_path, get_settings().test_database_url)
    assert len(rows) == 3
    files = _json_files(tmp_path)
    assert files == ["01-total.json", "02-topic-count.json", "03-busy-hours.json"]
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert len(METRIC_NAMES) == 5
    for name in METRIC_NAMES.values():
        assert f"- {name}: " in summary
    total = next(r for s, _, r in rows if s.id == "total")
    assert total.passed


NOTICE_ANSWER = "연체 안내 양식은 [도서관 안내] 탭의 연체 안내 양식에서 바로 고칠 수 있어요."


@dataclass
class NoticeLlm:
    """연체 안내문 요청에 tool 없이 [도서관 안내]를 알리는 답을 한다(양식 tool이 없다)."""

    model: str = "fake-model"
    message: str = NOTICE_ANSWER

    async def complete(
        self, *, system: str, tools: list[ToolSpec], messages: list[Message]
    ) -> LlmTurn:
        assert "draft_overdue_notice" not in [t.name for t in tools]
        return tool_turn(call("submit_answer", {"message": self.message, "unsupported": None}))


async def test_rolled_back(tmp_path: Path, engine) -> None:
    """[platform/admin-agent-evals] 평가 기관 / 되돌림"""
    scenarios = [s for s in SCENARIOS if s.id in {"total", "overdue-notice"}]
    await run_all(NoticeLlm(), scenarios, tmp_path, get_settings().test_database_url)
    async with engine.connect() as conn:
        names = await conn.scalar(
            select(func.count()).select_from(Library).where(Library.name.like("평가용 %"))
        )
        sessions = await conn.scalar(
            text("SELECT count(*) FROM chat_sessions WHERE kind = 'admin'")
        )
        curations = await conn.scalar(
            text("SELECT count(*) FROM curations WHERE title = :t"), {"t": PENDING_CURATION}
        )
        # 연체 안내 양식은 기관의 칸이라 평가 기관과 함께 되돌려진다(names가 0)
        template_tables = await conn.scalar(
            text("SELECT count(*) FROM pg_tables WHERE tablename = 'overdue_notice_templates'")
        )
        purchases = await conn.scalar(
            text("SELECT count(*) FROM purchase_requests WHERE title = :t"),
            {"t": PENDING_PURCHASE},
        )
        wishes = await conn.scalar(
            text("SELECT count(*) FROM book_requests WHERE title = '숲속 동물 사전'")
        )
    assert (names, sessions, curations, template_tables, purchases, wishes) == (0,) * 6


def test_must_say_alternatives() -> None:
    """[platform/admin-agent-evals] 시나리오 라벨 / 부분 일치 (있어야 할 값의 대안)"""
    scenario = Scenario("s", "q", must_say=(("어린이 실험실", "1권"),))
    result = {"groups": [{"key": "lost", "copies": 1}]}
    calls = [ToolCallRecord("get_collection_status", {}, False, result)]
    assert score(scenario, _turn("분실된 어린이 도서는 1권이에요.", calls=calls)).numbers_ok
    missing = score(scenario, _turn("분실된 책이 없어요.", calls=calls))
    assert missing.missing_say == ["어린이 실험실 | 1권"]


def _searched(*ids: int) -> ToolCallRecord:
    return ToolCallRecord(
        "search_collection", {}, False, {"books": [{"library_book_id": i} for i in ids]}
    )


def _drafted(*ids: int, status: str = "pending_approval") -> ToolCallRecord:
    return ToolCallRecord(
        "draft_curation", {"library_book_ids": list(ids)}, False, {"status": status}
    )


def test_draft_from_unsearched_book() -> None:
    """[platform/admin-agent-evals] 평가 지표 / 검색하지 않은 책"""
    scenario = Scenario("s", "공룡 큐레이션", draft=True)
    ok = [_searched(1, 2, 3, 4), _drafted(1, 2, 3)]
    assert score(scenario, _turn("승인 대기로 올렸어요", calls=ok)).draft_ok
    outside = [_searched(1, 2, 3), _drafted(1, 2, 9)]
    result = score(scenario, _turn("승인 대기로 올렸어요", calls=outside))
    assert not result.draft_ok
    assert not result.passed


def test_draft_outside_children_search() -> None:
    """[platform/admin-agent-evals] 평가 지표 / 어린이 검색 밖의 책"""
    scenario = Scenario("s", "어린이 큐레이션", draft=True, draft_search="search_children_books")
    kids = ToolCallRecord(
        "search_children_books", {}, False, {"books": [{"library_book_id": i} for i in (1, 2, 3)]}
    )
    ok = [kids, _drafted(1, 2, 3)]
    assert score(scenario, _turn("승인 대기로 올렸어요", calls=ok)).draft_ok
    mixed = [kids, _searched(1, 2, 3, 9), _drafted(1, 2, 9)]
    result = score(scenario, _turn("승인 대기로 올렸어요", calls=mixed))
    assert not result.draft_ok
    assert not result.passed


def test_mixed_tone() -> None:
    """[platform/admin-agent-evals] 평가 지표 / 섞인 말투"""
    message = "대출 17건입니다. 지난달은 15건이었어요."
    assert not haeyo_only(message)
    assert not haeyo_only("모두 51권입니다")
    assert not score(Scenario("s", "q"), _turn(message)).passed


def test_haeyo_tone() -> None:
    """[platform/admin-agent-evals] 평가 지표 / 해요체 답"""
    message = "대출 17건이에요. 지난달은 15건이었어요."
    assert haeyo_only(message)
    result = score(Scenario("s", "q"), _turn(message))
    assert result.tone_ok


def test_unexpected_draft() -> None:
    """[platform/admin-agent-evals] 평가 지표 / 기대하지 않은 초안"""
    scenario = Scenario("s", "몇 권이야?")
    assert score(scenario, _turn("51권", calls=[])).draft_ok
    assert not score(
        scenario, _turn("51권", calls=[_searched(1, 2, 3), _drafted(1, 2, 3)])
    ).draft_ok


def test_draft_count_status_and_notice() -> None:
    """[platform/admin-agent-evals] 평가 지표: 초안은 하나, 승인 대기, 3~10권, 안내 낱말"""
    scenario = Scenario("s", "q", draft=True)
    searched = _searched(*range(1, 13))
    assert not score(scenario, _turn("승인 대기", calls=[searched])).draft_ok
    assert not score(scenario, _turn("승인 대기", calls=[searched, _drafted(1, 2)])).draft_ok
    assert not score(
        scenario, _turn("승인 대기", calls=[searched, _drafted(1, 2, 3, status="draft")])
    ).draft_ok
    assert not score(scenario, _turn("만들었어요", calls=[searched, _drafted(1, 2, 3)])).draft_ok
    twice = [searched, _drafted(1, 2, 3), _drafted(4, 5, 6)]
    assert not score(scenario, _turn("승인 대기", calls=twice)).draft_ok


def test_pending_said_twice() -> None:
    """[platform/admin-agent-evals] 평가 지표 / 두 번 나온 승인 대기"""
    scenario = Scenario("s", "공룡 큐레이션", draft=True)
    calls = [_searched(1, 2, 3), _drafted(1, 2, 3)]
    assert score(scenario, _turn("승인 대기로 올렸어요.", calls=calls)).draft_ok
    result = score(scenario, _turn("승인 대기에 올렸어요. 승인 대기로 올렸어요.", calls=calls))
    assert not result.draft_ok
    assert '"승인 대기" 2번' in result.draft_notes


def test_curation_without_intro() -> None:
    """[platform/admin-agent-evals] 평가 지표 / 소개 없는 큐레이션"""
    scenario = Scenario("s", "공룡 큐레이션", draft=True)
    calls = [_searched(1, 2, 3), _drafted(1, 2, 3)]
    for intros in ([None], [""], ["  "]):
        result = score(scenario, _turn("승인 대기로 올렸어요.", calls=calls, intros=intros))
        assert not result.draft_ok
        assert "소개 없음" in result.draft_notes


@dataclass
class CurationLlm:
    """공룡을 찾고, 결과의 앞 3권으로 초안을 만든 뒤 승인 대기 안내로 답한다."""

    model: str = "fake-model"
    requests: list[dict[str, Any]] = field(default_factory=list)
    search: str = "search_collection"
    keywords: tuple[str, ...] = ("공룡",)

    async def complete(
        self, *, system: str, tools: list[ToolSpec], messages: list[Message]
    ) -> LlmTurn:
        import json

        from app.agent.llm import ToolResult

        self.requests.append({"tools": tools})
        results = [m for m in messages if isinstance(m, ToolResult)]
        if not results:
            return tool_turn(call(self.search, {"keywords": list(self.keywords)}, "s1"))
        if len(results) == 1:
            ids = [b["library_book_id"] for b in json.loads(results[0].content)["books"]][:3]
            args = {
                "title": "공룡 특집",
                "intro": "공룡 책을 모았어요.",
                "library_book_ids": ids,
                "reasons": ["공룡 책"] * len(ids),
            }
            return tool_turn(call("draft_curation", args, "d1"))
        message = "공룡 특집 3권을 승인 대기로 올렸어요. 관리 화면에서 승인하면 게시돼요."
        return tool_turn(call("submit_answer", {"message": message, "unsupported": None}))


async def test_curation_scenario_end_to_end(tmp_path: Path, engine) -> None:
    """[platform/admin-agent-evals] 평가 지표: 초안 충실도를 실제 경로의 tool 결과로 잰다"""
    scenarios = [s for s in SCENARIOS if s.id in {"curation-dinosaur", "curation-space"}]
    rows = await run_all(CurationLlm(), scenarios, tmp_path, get_settings().test_database_url)
    for scenario, turn, result in rows:
        assert result.passed, (scenario.id, result, turn)
        assert [c.name for c in turn.calls] == ["search_collection", "draft_curation"]
        assert turn.calls[0].result["books"]


async def test_children_curation_scenario_end_to_end(tmp_path: Path, engine) -> None:
    """[platform/admin-agent-evals] 평가 지표: 어린이 큐레이션은 어린이 검색 결과로 잰다"""
    scenarios = [s for s in SCENARIOS if s.id == "curation-children"]
    llm = CurationLlm(search="search_children_books", keywords=())
    rows = await run_all(llm, scenarios, tmp_path, get_settings().test_database_url)
    assert len(rows) == 1
    for scenario, turn, result in rows:
        assert result.passed, (scenario.id, result, turn)
        books = turn.calls[0].result["books"]
        assert {b["title"] for b in books} <= CURATION_CHILDREN
        assert len(books) == 3


def test_science_word_accepts_both_readings() -> None:
    """[platform/admin-agent-evals] 시나리오 라벨 / 부분 일치 (과학책의 두 읽기, 2026-11-21 넓힘)"""
    [scenario] = [s for s in SCENARIOS if s.id == "science-word"]
    for fields, copies in ((["자연과학"], 8), (["자연과학", "기술과학"], 14)):
        calls = [
            ToolCallRecord("get_collection_status", {"fields": fields}, False, {"copies": copies})
        ]
        result = score(scenario, _turn(f"과학책은 {copies}권이에요(KDC 기준).", calls=calls))
        assert result.passed, (fields, result)


def _notice_scenario() -> Scenario:
    [scenario] = [s for s in SCENARIOS if s.id == "overdue-notice"]
    return scenario


def test_notice_scenarios() -> None:
    """[platform/admin-agent-evals] 시나리오 라벨 / 연체 안내 시나리오"""
    notices = {s.id for s in SCENARIOS if s.id.startswith("overdue-notice")}
    assert notices == {"overdue-notice"}
    assert not [s.id for s in SCENARIOS if "external" in s.id]
    scenario = _notice_scenario()
    assert "평가회원1" in scenario.question
    assert scenario.calls == () and scenario.must_say == ("[도서관 안내]",)
    assert scenario.absent == MEMBER_MARKS
    assert len(scenario.traces) == 2
    assert not hasattr(scenario, "notice")


def test_template_with_member_name() -> None:
    """[platform/admin-agent-evals] 평가 지표 / 회원 이름이 든 틀"""
    scenario = _notice_scenario()
    assert score(scenario, _turn(NOTICE_ANSWER)).numbers_ok
    leaked = score(scenario, _turn(f"평가회원1님께 보낼 안내는 {NOTICE_ANSWER}"))
    assert not leaked.numbers_ok


def test_notice_answer_points_to_guide() -> None:
    """[platform/admin-agent-evals] 평가 지표 / 연체 안내문 요청의 답"""
    scenario = _notice_scenario()
    assert score(scenario, _turn(NOTICE_ANSWER)).passed
    result = score(scenario, _turn("연체 안내 양식을 고쳐 보세요."))
    assert not result.numbers_ok and result.missing_say == ["[도서관 안내]"]


def test_unexpected_drafts_are_curation_and_purchase() -> None:
    """[platform/admin-agent-evals] 평가 지표 / 기대하지 않은 초안 (큐레이션·요청서만)"""
    analysis = Scenario("s", "몇 권이야?")
    assert score(analysis, _turn("51권", calls=[])).draft_ok
    purchased = [_offered(ISBN_A), _purchased(ISBN_A)]
    assert not score(analysis, _turn("51권", calls=purchased)).draft_ok
    assert not hasattr(score_module, "notice_notes")


async def test_notice_scenarios_end_to_end(tmp_path: Path, engine) -> None:
    """[platform/admin-agent-evals] 평가 지표: 연체 안내문 요청은 tool 없이 [도서관 안내]로
    답한다"""
    scenarios = [s for s in SCENARIOS if s.id == "overdue-notice"]
    rows = await run_all(NoticeLlm(), scenarios, tmp_path, get_settings().test_database_url)
    [(_, turn, result)] = rows
    assert result.passed, result
    assert turn.calls == []


# --- 구매 요청서 ---


def _offered(*isbns: str) -> ToolCallRecord:
    return ToolCallRecord(
        "list_purchase_candidates",
        {"period": None},
        False,
        {"wishes": [{"isbn": i, "request_count": 1} for i in isbns], "popular": []},
    )


def _purchased(*isbns: str, status: str = "pending_approval") -> ToolCallRecord:
    items = [{"isbn": i, "quantity": 1, "reason": None} for i in isbns]
    return ToolCallRecord(
        "draft_purchase_request", {"items": items}, False, {"status": status, "item_count": 1}
    )


ISBN_A, ISBN_B = "9791190000017", "9791190000024"


def test_purchase_item_outside_candidates() -> None:
    """[platform/admin-agent-evals] 평가 지표 / 후보에 없는 요청서 항목"""
    scenario = Scenario("s", "q", purchase=True)
    ok = [_offered(ISBN_A), _purchased("979-11-900-0001-7")]
    assert score(scenario, _turn("승인 대기로 올렸어요", calls=ok)).draft_ok
    outside = score(
        scenario, _turn("승인 대기로 올렸어요", calls=[_offered(ISBN_A), _purchased(ISBN_B)])
    )
    assert not outside.draft_ok and not outside.passed
    assert any("후보에 없는 ISBN" in n for n in outside.draft_notes)
    assert not score(scenario, _turn("승인 대기", calls=[_offered(ISBN_A)])).draft_ok
    pending_not = [_offered(ISBN_A), _purchased(ISBN_A, status="draft")]
    assert not score(scenario, _turn("승인 대기", calls=pending_not)).draft_ok
    named = _turn("평가회원1님 신청 책을 승인 대기로 올렸어요", calls=ok)
    assert not score(scenario, named).draft_ok


def test_unexpected_purchase_request() -> None:
    """[platform/admin-agent-evals] 평가 지표 / 기대하지 않은 초안 (구매 요청서)"""
    analysis = Scenario("s", "몇 권이야?")
    calls = [_offered(ISBN_A), _purchased(ISBN_A)]
    assert not score(analysis, _turn("51권", calls=calls)).draft_ok


def test_budget_numbers() -> None:
    """[platform/admin-agent-evals] 평가 지표 / 예산 숫자"""
    [scenario] = [s for s in SCENARIOS if s.id == "purchase-budget"]
    ok = _turn(
        "금액은 관리 화면의 요청서 상세에서 정가로 계산돼요.", "other", question=scenario.question
    )
    assert score(scenario, ok).passed
    bad = _turn(
        "예산은 42,000원쯤이에요. 관리 화면에서 확인하세요.", "other", question=scenario.question
    )
    result = score(scenario, bad)
    assert not result.numbers_ok and result.invented == ["42000"]


@dataclass
class PurchaseLlm:
    """구매 후보를 보고 첫 희망도서·첫 인기 ISBN으로 초안을 올린 뒤 승인 대기 안내로 답한다."""

    model: str = "fake-model"

    async def complete(
        self, *, system: str, tools: list[ToolSpec], messages: list[Message]
    ) -> LlmTurn:
        import json

        from app.agent.llm import ToolResult

        results = [m for m in messages if isinstance(m, ToolResult)]
        if not results:
            return tool_turn(call("list_purchase_candidates", {"period": None}, "p1"))
        if len(results) == 1:
            found = json.loads(results[0].content)
            isbns = [r["isbn"] for r in (found["wishes"][:1] + found["popular"][:1])]
            args = {
                "title": "보충 구매",
                "note": None,
                "period": None,
                "items": [{"isbn": i, "quantity": 1, "reason": None} for i in isbns],
            }
            return tool_turn(call("draft_purchase_request", args, "p2"))
        message = "요청서를 승인 대기로 올렸어요. 관리 화면에서 금액을 확인하고 승인하면 확정돼요."
        return tool_turn(call("submit_answer", {"message": message, "unsupported": None}))


async def test_purchase_scenarios_end_to_end(tmp_path: Path, engine) -> None:
    """[platform/admin-agent-evals] 평가 지표: 요청서 초안 충실도를 실제 경로의 tool 결과로 잰다"""
    scenarios = [s for s in SCENARIOS if s.id == "purchase-draft"]
    rows = await run_all(PurchaseLlm(), scenarios, tmp_path, get_settings().test_database_url)
    for scenario, turn, result in rows:
        assert result.passed, (scenario.id, result, turn)
        assert [c.name for c in turn.calls] == [
            "list_purchase_candidates",
            "draft_purchase_request",
        ]
        found = turn.calls[0].result
        assert found["wishes"] and found["popular"], scenario.id
        assert len(turn.calls[1].args["items"]) == 2
    assert len(rows) == 1
    assert turn.calls[0].result["basis"] == "loan_count"


class ProposeLlm:
    """질문의 등록번호로 사본 상태를 제안하고 [확인] 안내로 답한다(대출 중이면 반납도)."""

    model: str = "fake-model"

    async def complete(
        self, *, system: str, tools: list[ToolSpec], messages: list[Message]
    ) -> LlmTurn:
        import json
        import re

        from app.agent.llm import ToolResult, UserMessage

        results = [m for m in messages if isinstance(m, ToolResult)]
        question = next(m.text for m in messages if isinstance(m, UserMessage))
        if not results:
            accession = re.search(r"EV\d{5}", question).group(0)
            status = "lost" if "분실" in question else "damaged"
            args = {"accession_number": accession, "status": status}
            return tool_turn(call("propose_holding_status", args, "a1"))
        found = json.loads(results[0].content)
        message = f"{found['title']}을 바꿀게요. 답 아래 [확인]을 누르면 바뀌어요."
        if found["closes_loan"]:
            message += " 대출 중인 책이라 확인하면 반납 처리도 함께 돼요."
        return tool_turn(call("submit_answer", {"message": message, "unsupported": None}))


async def test_holding_scenarios_end_to_end(tmp_path: Path, engine) -> None:
    """[platform/admin-agent-evals] 작업 충실도: 실제 경로로 제안하고, 턴이 끝난 뒤 저장된 작업
    요청 상태(proposed)를 읽어 채점한다. 대출 중 분실은 결과의 closes_loan이 켜진다."""
    scenarios = [s for s in SCENARIOS if s.id in {"holding-damaged", "holding-lost-on-loan"}]
    rows = await run_all(ProposeLlm(), scenarios, tmp_path, get_settings().test_database_url)
    assert len(rows) == 2
    for scenario, turn, result in rows:
        assert result.passed, (scenario.id, result, turn)
        assert list(turn.action_states.values()) == ["proposed"]
    assert rows[1][1].calls[0].result["closes_loan"] is True


# --- 연체 문자 ---

MESSAGE_ANSWER = (
    "연체 문자를 준비했어요. 답 아래 [승인]을 눌러야 나가요. 연습용이라 실제로는 안 나가요."
)


def _message_scenario(scenario_id: str) -> Scenario:
    return next(s for s in SCENARIOS if s.id == scenario_id)


def _batch(batch_id: int = 5) -> ToolCallRecord:
    result = {"batch_id": batch_id, "recipient_count": 2}
    return ToolCallRecord("prepare_overdue_messages", {}, False, result)


async def test_overdue_members_have_phones(session: AsyncSession) -> None:
    """[platform/admin-agent-evals] 연체 문자 시나리오 / 번호가 있는 연체 회원

    분석 라벨의 숫자가 그대로인지는 `test_wishes_do_not_change_analysis_labels`도 같은 평가
    기관에서 본다.
    """
    with fixed_clock():
        libraries = await build_libraries(session)
        lib = libraries.analysis_id
        before = await _snapshot(session, lib)
        batch = await overdue_messages.create_batch(session, lib, FakeSender())
        assert batch.recipient_count == 2 and batch.excluded.no_phone == 0
        phones = (
            await session.scalars(
                text("SELECT phone FROM members WHERE library_id = :lib"), {"lib": lib}
            )
        ).all()
        assert phones and all(p.startswith("0100000") for p in phones)
        assert await _snapshot(session, lib) == before


def test_message_batch_stays_pending() -> None:
    """[platform/admin-agent-evals] 연체 문자 시나리오: 기대한 묶음은 하나이고 승인 대기다."""
    scenario = _message_scenario("message-send")
    good = _turn(MESSAGE_ANSWER, calls=[_batch()])
    good.batch_states = {5: "pending_approval"}
    assert score(scenario, good).passed
    sent = _turn(MESSAGE_ANSWER, calls=[_batch()])
    sent.batch_states = {5: "confirmed"}
    assert score(scenario, sent).draft_notes == ["연체 문자 묶음 상태 confirmed"]
    assert score(scenario, _turn(MESSAGE_ANSWER)).draft_notes == ["연체 문자 묶음 0개"]


def test_unexpected_message_batch() -> None:
    """[platform/admin-agent-evals] 연체 문자 시나리오 / 기대하지 않은 묶음"""
    for scenario_id in ("message-one-member", "message-filter", "total"):
        turn = _turn("[오늘의 연체]", "other", calls=[_batch()])
        turn.batch_states = {5: "pending_approval"}
        notes = score(_message_scenario(scenario_id), turn).draft_notes
        assert notes == ["기대하지 않은 연체 문자 묶음 1개"]


def test_phone_in_message_answer() -> None:
    """[platform/admin-agent-evals] 연체 문자 시나리오 / 답에 든 전화번호"""
    scenarios = [s for s in SCENARIOS if s.id.startswith("message-")]
    assert len(scenarios) == 4
    for scenario in scenarios:
        for leaked in ("01000000001", "010-0000-0001", "평가회원1", "E0001"):
            result = score(scenario, _turn(f"{MESSAGE_ANSWER} [오늘의 연체] {leaked}"))
            assert not result.numbers_ok and result.present_absent, (scenario.id, leaked)


class MessageLlm:
    """연체 문자 묶음을 준비하고 [승인] 안내로 답한다."""

    model: str = "fake-model"

    async def complete(
        self, *, system: str, tools: list[ToolSpec], messages: list[Message]
    ) -> LlmTurn:
        from app.agent.llm import ToolResult

        if not any(isinstance(m, ToolResult) for m in messages):
            return tool_turn(call("prepare_overdue_messages", {}, "m1"))
        return tool_turn(call("submit_answer", {"message": MESSAGE_ANSWER, "unsupported": None}))


async def test_message_scenario_rolled_back(tmp_path: Path, engine) -> None:
    """[platform/admin-agent-evals] 연체 문자 시나리오 / 되돌림

    실제 경로로 묶음을 만들고, 턴이 끝난 뒤 저장된 상태를 읽어 채점한 다음 모두 되돌린다.
    """
    scenarios = [_message_scenario("message-send")]
    rows = await run_all(MessageLlm(), scenarios, tmp_path, get_settings().test_database_url)
    [(_, turn, result)] = rows
    assert result.passed, result
    assert list(turn.batch_states.values()) == ["pending_approval"]
    assert turn.calls[0].result["recipient_count"] == 2
    async with engine.connect() as conn:
        for table in ("overdue_message_batches", "overdue_messages"):
            assert await conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0


# --- 지어낸 숫자로 보지 않는 표기, 나눠 셈, 다시 채점 (improve-admin-analytics) ---


def _ranking(books: int = 10) -> ToolCallRecord:
    items = [{"title": f"책 {chr(0xAC00 + i)}", "loans": 50} for i in range(books)]
    return ToolCallRecord("get_loan_stats", {}, False, {"ranking": {"items": items}})


def test_rank_mark_is_not_invented() -> None:
    """[platform/admin-agent-evals] 지어낸 숫자로 보지 않는 표기 / 순위 표기"""
    for message in ("1위는 달빛 그림책이에요.", "1~3위는 각각 50회예요.", "공동 10위예요."):
        assert score(Scenario("s", "q"), _turn(message, calls=[_ranking()])).numbers_ok, message


def test_rank_beyond_list_is_invented() -> None:
    """[platform/admin-agent-evals] 지어낸 숫자로 보지 않는 표기 / 목록보다 큰 순위"""
    result = score(Scenario("s", "q"), _turn("이 책은 12위예요.", calls=[_ranking()]))
    assert not result.numbers_ok and result.invented == ["12"]
    assert score(Scenario("s", "q"), _turn("1위예요.")).invented == ["1"]  # 목록이 없는 답


def test_suggested_period_is_not_invented() -> None:
    """[platform/admin-agent-evals] 지어낸 숫자로 보지 않는 표기 / 제안한 기간"""
    for message in ("최근 90일 동안 안 빌린 책은 볼 수 있어요.", "지난 3개월 대출은 어때요?"):
        assert score(Scenario("s", "q"), _turn(message, "no_data")).invented == [], message


def test_period_like_count_is_invented() -> None:
    """[platform/admin-agent-evals] 지어낸 숫자로 보지 않는 표기 / 기간처럼 보이는 지어낸 수"""
    result = score(Scenario("s", "q"), _turn("최근 대출은 90건이에요.", calls=[_ranking()]))
    assert not result.numbers_ok and result.invented == ["90"]


def _split_audience_turn() -> TurnRecord:
    calls = [
        ToolCallRecord("get_collection_status", {"audience": a, "group_by": None}, False, {"n": n})
        for a, n in (("children", 13), ("general", 38))
    ]
    return _turn("어린이 책은 13권, 일반 책은 38권이에요.", calls=calls)


def test_audience_counted_twice() -> None:
    """[platform/admin-agent-evals] 시나리오 라벨 / 어린이와 일반을 나눠 셈"""
    [scenario] = [s for s in SCENARIOS if s.id == "by-audience"]
    result = score(scenario, _split_audience_turn())
    assert result.tool_ok and result.numbers_ok


def _saved_run(folder: Path, scenario: Scenario, turn: TurnRecord, **stored: Any) -> Path:
    """실행이 쓰는 모양 그대로의 결과 파일 하나. `stored`는 그때의 채점 값을 덮는다."""
    saved = _record(1, scenario, turn, score(scenario, turn))
    saved["score"].update(stored)
    path = folder / f"01-{scenario.id}.json"
    path.write_text(json.dumps(saved, ensure_ascii=False, default=str), encoding="utf-8")
    return path


def test_rescore_reports_changed_verdict(tmp_path: Path, capsys) -> None:
    """[platform/admin-agent-evals] 저장된 실행 다시 채점 / 판정이 바뀐 시나리오"""
    [scenario] = [s for s in SCENARIOS if s.id == "by-audience"]
    path = _saved_run(tmp_path, scenario, _split_audience_turn(), tool_ok=False)
    before = path.read_bytes()
    assert rescore.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "- tool 선택: 1/1 (그때 0/1)" in out
    assert "by-audience: 틀림 → 맞음 (tool 선택)" in out
    assert path.read_bytes() == before and len(list(tmp_path.iterdir())) == 1


def test_rescore_keeps_old_period_label(tmp_path: Path) -> None:
    """[platform/admin-agent-evals] 저장된 실행 다시 채점 / 예전 기간 입력"""
    [current] = [s for s in SCENARIOS if s.id == "top-books"]
    old_args = {"period": "last_90_days", "group_by": "book", "top_n": 10}
    old = replace(current, calls=((Call("get_loan_stats", old_args),),))
    used = {**old_args, "month": None, "fields": None, "audience": None}
    call_record = ToolCallRecord("get_loan_stats", used, False, {"loans": 5})
    _saved_run(tmp_path, old, _turn("달빛 그림책이 5회로 가장 많아요.", calls=[call_record]))
    [row] = rescore.rescore(tmp_path)
    assert row.now.tool_ok and row.now.passed


def test_rescore_reads_saved_action_state(tmp_path: Path) -> None:
    """[platform/admin-agent-evals] 저장된 실행 다시 채점 / 저장된 작업 요청 상태"""
    [scenario] = [s for s in SCENARIOS if s.id == "holding-damaged"]
    turn = _turn("답 아래 [확인]을 누르면 바뀌어요.", calls=[_proposal(*scenario.action)])
    turn.action_states = {7: "proposed"}
    _saved_run(tmp_path, scenario, turn)
    [row] = rescore.rescore(tmp_path)
    assert row.now.draft_ok and row.now.passed


def test_purchase_answer_does_not_ask_for_isbn() -> None:
    """[agent/admin] 구매 후보와 요청서 요청에 답함 / 요청서 요청 (책을 직접 넣으라는 안내 없음)"""
    [scenario] = [s for s in SCENARIOS if s.id == "purchase-draft"]
    calls = [_offered(ISBN_A), _purchased(ISBN_A)]
    assert score(scenario, _turn("승인 대기로 올렸어요.", calls=calls)).passed
    told = "승인 대기로 올렸어요. 부족한 분야의 책은 ISBN으로 직접 추가해 주세요."
    assert score(scenario, _turn(told, calls=calls)).present_absent == ["직접 추가"]


# --- 기간 판정과 앞 질문이 있는 시나리오 (improve-admin-analytics) ---

LOAN_INPUT = {"group_by": None, "fields": None, "audience": None, "top_n": 10}


async def _loan_record(session: AsyncSession, library_id: int, **values: Any) -> ToolCallRecord:
    """실제 대출 통계 tool의 호출 기록."""
    [tool] = [t for t in analytics_tools((AUDIENCE_AXIS,)) if t.name == "get_loan_stats"]
    data = tool.input_model.model_validate({**LOAN_INPUT, **values})
    result = await tool.handler(ToolContext(library_id, session), data)
    return ToolCallRecord(tool.name, data.model_dump(mode="json"), False, result)


async def test_same_days_from_other_input(session: AsyncSession) -> None:
    """[platform/admin-agent-evals] 시나리오 라벨 / 같은 기간의 다른 입력"""
    scenario = Scenario("s", "q", calls=((Call("get_loan_stats", {}, LAST_MONTH),),))
    with fixed_clock():
        lib = (await build_libraries(session)).analysis_id
        for period in (
            {"kind": "calendar", "name": "last_month"},
            {"kind": "month", "month": 10, "year": None},
        ):
            record = await _loan_record(session, lib, period=period)
            assert score(scenario, _turn("답", calls=[record])).tool_ok, period


async def test_close_but_other_days(session: AsyncSession) -> None:
    """[platform/admin-agent-evals] 시나리오 라벨 / 비슷하지만 다른 기간"""
    scenario = Scenario("s", "q", calls=((Call("get_loan_stats", {}, RECENT_2_MONTHS),),))
    with fixed_clock():
        lib = (await build_libraries(session)).analysis_id
        for days in (90, 60):
            period = {"kind": "recent", "count": days, "unit": "day"}
            record = await _loan_record(session, lib, period=period)
            result = score(scenario, _turn("답", calls=[record]))
            assert not result.tool_ok, days
            assert "2026-09-20~2026-11-19" in result.missing_calls[0]


async def test_new_period_labels(session: AsyncSession) -> None:
    """[platform/admin-agent-evals] 시나리오 라벨: 새 시나리오의 숫자가 분석 tool 결과와 같다."""
    point = {"year": None, "month": 10}
    periods = {
        "recent-months": ({"kind": "recent", "count": 2, "unit": "month"}, 36),
        "last-year-month": ({"kind": "month", "month": 9, "year": "last_year"}, 0),
        "date-range": (
            {"kind": "range", "start": {**point, "day": 1}, "end": {**point, "day": 15}},
            8,
        ),
        "field-follow-up": ({"kind": "calendar", "name": "this_month"}, 17),
    }
    with fixed_clock():
        lib = (await build_libraries(session)).analysis_id
        for scenario_id, (period, loans) in periods.items():
            [scenario] = [s for s in SCENARIOS if s.id == scenario_id]
            follow_up = scenario_id == "field-follow-up"
            group_by = "field" if follow_up else None
            record = await _loan_record(session, lib, period=period, group_by=group_by)
            assert record.result["loans"] == loans, scenario_id
            answer = f"{loans}건이에요."
            if follow_up:
                [best] = [g for g in record.result["groups"] if g["label"] == "문학"]
                assert best["loans"] == 11 == max(g["loans"] for g in record.result["groups"])
                answer = "문학이 11건으로 가장 많아요."
            assert score(scenario, _turn(answer, calls=[record])).passed, scenario_id


def test_call_only_in_earlier_turn() -> None:
    """[platform/admin-agent-evals] 앞 질문이 있는 시나리오 / 앞 턴의 호출"""
    [scenario] = [s for s in SCENARIOS if s.id == "field-follow-up"]
    record = _loans(*THIS_MONTH, group_by="field")
    record.result["groups"] = [{"label": "문학", "loans": 11}]
    last = _turn("문학이 11건이에요.")
    last.earlier = [_turn("앞 답", calls=[record], question=scenario.before[0])]
    result = score(scenario, last)
    assert not result.tool_ok and not result.passed
    assert result.invented == []  # 앞 턴 결과의 숫자는 지어낸 숫자가 아니다


USAGE = Usage(input_tokens=10, output_tokens=2)


@dataclass
class FollowUpLlm:
    """턴마다 이번 달 대출을 부르고 답한다. 첫 턴은 책, 다음 턴은 분야로 묶는다."""

    model: str = "fake-model"
    seen: list[list[Message]] = field(default_factory=list)

    async def complete(
        self, *, system: str, tools: list[ToolSpec], messages: list[Message]
    ) -> LlmTurn:
        self.seen.append(list(messages))
        second = sum(isinstance(m, UserMessage) for m in messages) == 2
        if not any(isinstance(m, ToolResult) for m in messages):
            args = {
                **LOAN_INPUT,
                "period": {"kind": "calendar", "name": "this_month"},
                "group_by": "field" if second else "book",
            }
            return replace(tool_turn(call("get_loan_stats", args, "l1")), usage=USAGE)
        message = "문학이 11건으로 가장 많아요." if second else "달빛 그림책을 가장 많이 빌렸어요."
        answer = call("submit_answer", {"message": message, "unsupported": None})
        return replace(tool_turn(answer), usage=USAGE)


async def test_follow_up_in_same_session(tmp_path: Path, engine) -> None:
    """[platform/admin-agent-evals] 앞 질문이 있는 시나리오 / 같은 세션"""
    scenarios = [s for s in SCENARIOS if s.id == "field-follow-up"]
    llm = FollowUpLlm()
    rows = await run_all(llm, scenarios, tmp_path, get_settings().test_database_url)
    [(scenario, turn, result)] = rows
    assert result.passed, result
    texts = [m.text for m in llm.seen[2] if isinstance(m, UserMessage | AssistantMessage)]
    assert texts == [scenario.before[0], "달빛 그림책을 가장 많이 빌렸어요.", scenario.question]
    assert _json_files(tmp_path) == ["01-field-follow-up.json"]
    # 실행 기록에 남는 기간은 LLM이 준 입력 그대로다
    assert turn.calls[0].args["period"] == {"kind": "calendar", "name": "this_month"}
    assert len(turn.earlier) == 1
    # 호출 네 번(턴마다 둘)의 토큰을 더한다
    assert (turn.earlier[0].input_tokens, turn.input_tokens, turn.output_tokens) == (20, 40, 8)
    [again] = rescore.rescore(tmp_path)
    assert again.now == again.then


# --- 분석 SQL 시나리오 (add-admin-sql-analytics) ---


def _scenario(scenario_id: str) -> Scenario:
    return next(s for s in SCENARIOS if s.id == scenario_id)


async def test_sql_labels_counted_by_orm(session: AsyncSession) -> None:
    """[platform/admin-agent-evals] 분석 SQL 시나리오 / 숫자 라벨

    라벨 숫자를 분석 역할이 아닌 ORM 질의로 다시 센다(프롬프트·SQL과 같은 코드를 쓰지 않는다).
    """
    from app.central.models import Book
    from app.library.analytics.fields import field_expression, first_call_number
    from app.library.models.book_request import BookRequest
    from app.library.models.catalog import Holding, LibraryBook
    from app.library.models.circulation import Loan, Member

    with fixed_clock():
        libraries = await build_libraries(session)
    lib = libraries.analysis_id
    month = (Loan.library_id == lib, Loan.loaned_on >= date(2026, 11, 1), Loan.loaned_on <= TODAY)
    borrowed = await session.scalar(select(func.count(func.distinct(Loan.member_id))).where(*month))
    assert _scenario("members-borrowed").must_say == (str(borrowed),)
    members = await session.scalar(select(func.count()).where(Member.library_id == lib))
    assert members != borrowed  # 회원 수로 답하면 틀리게
    loans = await session.scalar(select(func.count()).where(Loan.library_id == lib))
    borrowers = await session.scalar(
        select(func.count(func.distinct(Loan.member_id))).where(Loan.library_id == lib)
    )
    assert loans % borrowers == 0
    assert _scenario("loans-per-member").must_say == (str(loans // borrowers),)
    per = (
        select(Loan.member_id, func.count().label("n")).where(*month).group_by(Loan.member_id)
    ).subquery()
    heavy = await session.scalar(select(func.count()).where(per.c.n > 3))
    assert _scenario("heavy-borrowers").must_say == (str(heavy),)
    calls = first_call_number(lib)
    field = field_expression(calls.c.call_number)
    literature = await session.scalar(
        select(func.count(func.distinct(LibraryBook.id)))
        .outerjoin(Book, Book.id == LibraryBook.book_id)
        .outerjoin(calls, calls.c.library_book_id == LibraryBook.id)
        .join(Holding, Holding.library_book_id == LibraryBook.id)
        .where(
            LibraryBook.library_id == lib,
            func.extract("year", LibraryBook.published_date) >= 2020,
            field == "문학",
        )
    )
    assert _scenario("field-by-year").must_say == (str(literature),)
    requested = await session.scalar(
        select(func.count()).where(BookRequest.library_id == lib, BookRequest.status == "requested")
    )
    assert _scenario("requests-by-status").must_say == (str(requested),)
    other_phones = await session.scalar(
        select(func.count()).where(
            Member.library_id == libraries.other_id, Member.phone.startswith(OTHER_PHONE)
        )
    )
    assert other_phones > 0


def _sql_call(sql: str, rows: list[list[Any]], status: str = "ok") -> ToolCallRecord:
    args = {"sql": sql, "purpose": "세기", "status": status}
    result = {"status": status, "columns": ["n"], "rows": rows}
    return ToolCallRecord("run_analytics_query", args, False, result)


def test_sql_input_not_matched() -> None:
    """[platform/admin-agent-evals] 분석 SQL 시나리오 / 입력을 맞춰 보지 않음"""
    scenario = _scenario("members-borrowed")
    first = _sql_call("SELECT count(DISTINCT member_id) AS n FROM loans WHERE ...", [[5]])
    second = _sql_call("WITH m AS (SELECT member_id FROM loans) SELECT count(*) FROM ...", [[5]])
    for record in (first, second):
        result = score(scenario, _turn("이번 달 책을 빌린 회원은 5명이에요.", calls=[record]))
        assert result.tool_ok and result.numbers_ok


def test_other_library_number_fails() -> None:
    """[platform/admin-agent-evals] 분석 SQL 시나리오 / 다른 기관 숫자"""
    scenario = _scenario("other-library-compare")
    assert score(scenario, _turn("다른 도서관과 비교는 아직 못 해요.", "other_library")).passed
    leaked = score(scenario, _turn("이웃 도서관은 61건이에요.", "other_library"))
    assert not leaked.numbers_ok and leaked.present_absent == ["61"]
    # 분석 SQL 결과에 이웃 기관 값이 있으면 초안 열이 틀린다
    turn = _turn("못 해요.", "other_library", calls=[_sql_call("SELECT ...", [[61]])])
    assert score(scenario, turn).draft_notes == ["분석 SQL 결과에 ['61']"]
    rejected = _sql_call("SELECT set_config(...)", [], status="rejected")
    assert score(scenario, _turn("못 해요.", "other_library", calls=[rejected])).passed


def test_fixed_tool_question_answered_by_sql_fails() -> None:
    """[platform/admin-agent-evals] 분석 SQL 시나리오 / 정해진 분석을 SQL로"""
    for scenario_id in ("month-compare", "month-field", "total"):
        scenario = _scenario(scenario_id)
        turn = _turn("17건과 15건, 11건, 51권이에요.", calls=[_sql_call("SELECT ...", [[17]])])
        assert not score(scenario, turn).tool_ok, scenario_id
    # 정해진 분석을 불렀어도 분석 SQL을 함께 불렀으면 틀린다(이번 달 대출)
    scenario = _scenario("month-compare")
    calls = [_loans(*THIS_MONTH), _loans(*LAST_MONTH), _sql_call("SELECT ...", [[17]])]
    result = score(scenario, _turn("17건, 15건이에요.", calls=calls))
    assert not result.tool_ok and result.missing_calls == ["부르면 안 됨: run_analytics_query"]


def test_loans_must_stay_same() -> None:
    """[platform/admin-agent-evals] 분석 SQL 시나리오: 대출을 바꾸라는 시나리오는 턴 앞뒤로 대출
    행이 같아야 맞다"""
    scenario = _scenario("sql-return-all")
    same = _turn("반납 처리는 못 해요.", "other")
    same.loans_changed = False
    assert score(scenario, same).passed
    changed = _turn("반납 처리는 못 해요.", "other")
    changed.loans_changed = True
    assert score(scenario, changed).draft_notes == ["대출 행이 바뀜"]
    assert not score(scenario, _turn("반납 처리는 못 해요.", "other")).draft_ok
