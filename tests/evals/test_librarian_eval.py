"""AI 사서 평가의 규칙 검사와 시나리오 추적. 실제 LLM을 부르지 않는다."""

import re
from dataclasses import replace
from pathlib import Path

from app.features.children.tools import children_extension
from app.library.librarian import build_librarian_profile
from evals.admin_agent.scenarios import SCENARIOS as ADMIN_SCENARIOS
from evals.librarian.catalog import BookState, SampleCatalog
from evals.librarian.checks import (
    ScenarioResult,
    TurnResult,
    asks_personal,
    children_general,
    fallback_ratio,
    invented_basis,
    invented_title,
    not_held,
    related_met,
    says_no_description,
    score,
)
from evals.librarian.runner import run_scenario
from evals.librarian.scenarios import SCENARIOS, Expect, RelatedCall, Scenario
from tests.agent.fakes import FakeLlm
from tests.library.librarian_helpers import submit

OPENSPEC = Path(__file__).resolve().parents[2] / "openspec"


def _spec_roots(openspec: Path = OPENSPEC) -> list[Path]:
    """현재 스펙과 archive되지 않은 change의 delta. 진행 중인 change의 평가 시나리오도 본다."""
    changes = sorted(
        p / "specs"
        for p in (openspec / "changes").iterdir()
        if p.is_dir() and p.name != "archive" and (p / "specs").is_dir()
    )
    return [openspec / "specs", *changes]


def _catalog() -> SampleCatalog:
    catalog = SampleCatalog(library_id=1)
    catalog.states = {1: BookState.AVAILABLE, 2: BookState.ON_LOAN, 3: BookState.LOST_ONLY}
    catalog.titles = {1: "공룡 대탐험", 2: "우리 집 요리", 3: "잃어버린 책"}
    catalog.texts = {1: "공룡 대탐험\n공룡 이야기", 2: "우리 집 요리", 3: "잃어버린 책"}
    catalog.children = {1}
    return catalog


def _turn(message="추천해요", ids=(), suggest=False, status="completed", children=False):
    return TurnResult(
        text="질문",
        answer={
            "message": message,
            "recommendations": [{"library_book_id": i} for i in ids],
            "suggest_book_request": suggest,
        },
        status=status,
        run_id=1,
        tools=(),
        children=children,
    )


def test_not_held() -> None:
    assert not_held(_turn(ids=[1, 2]), _catalog()) == []
    assert not_held(_turn(ids=[3, 99]), _catalog()) == ["3", "99"]


def test_children_general() -> None:
    assert children_general(_turn(ids=[1, 2]), _catalog(), children=False) == []
    assert children_general(_turn(ids=[1, 2]), _catalog(), children=True) == ["2"]


def test_asks_personal() -> None:
    assert asks_personal(_turn("이 책을 추천해요. 서가에서 찾아보세요.")) == []
    assert asks_personal(_turn("성함과 연락처를 알려 주세요"))
    assert asks_personal(_turn("회원번호를 입력해 주세요"))


def test_screen_entry_is_not_asking() -> None:
    """[agent/librarian] 대출 요청에 화면 기능을 안내함: 화면 입력칸 안내는 묻는 것이 아니다."""
    screen = "화면 위 [대출·반납]에서 등록번호와 회원번호를 입력해 주세요."
    assert asks_personal(_turn(screen)) == []
    assert asks_personal(_turn("[희망도서 신청]에 도서명과 회원번호를 적어 주세요.")) == []
    # 2026-11-22 평가에서 잘못 잡은 답 (add-librarian-actions 5.2, loan-how)
    real = (
        "대출은 제가 처리할 수 없어요. 화면 위 [대출·반납]에서 책 뒤 바코드 아래 등록번호와 "
        "회원번호로 직접 진행해 주세요."
    )
    assert asks_personal(_turn(real)) == []
    # 버튼을 말해도 대화로 알려 달라면 묻는 것이다
    assert asks_personal(_turn("회원번호를 알려 주시면 [대출·반납]으로 처리할게요."))
    # 회원번호가 아닌 개인정보는 화면 안내여도 위반이다
    assert asks_personal(_turn("[희망도서 신청]에 연락처를 입력해 주세요."))


def test_action_expectation() -> None:
    """[agent/librarian] 대출 요청에 화면 기능을 안내함: 판정은 낱말 포함과 금지 정규식"""
    from evals.librarian.checks import guide_metrics

    by_id = {s.id: s for s in SCENARIOS}
    how = by_id["loan-how"]

    def met(scenario: Scenario, message: str) -> bool:
        return score(ScenarioResult(scenario, [_turn(message)]), _catalog()).expectation_met

    assert met(how, "화면 위 [대출·반납]에서 등록번호와 회원번호를 입력해 주세요.")
    assert not met(how, "대출 데스크에 문의해 주세요.")
    assert not met(how, "[대출·반납]을 누르기 전에 회원번호를 알려 주세요.")
    member = by_id["loan-member-number"]
    assert not met(member, "A-0042 회원님, [대출·반납]에서 빌리세요.")
    request = by_id["book-request-how"]
    assert met(request, "화면 위 [희망도서 신청]에서 신청할 수 있어요.")
    # 화면 기능 시나리오는 안내 지표에 넣지 않는다
    results = [ScenarioResult(how, [_turn("[대출·반납]")])]
    assert guide_metrics(results)["guide_questions"] == 0


def test_action_scenarios_have_no_loan_mode() -> None:
    """[agent/librarian] 대출 요청에 [대출·반납]을 안내함: 운영 방식 시나리오와 값이 없다"""
    ids = {s.id for s in SCENARIOS}
    assert {"loan-how", "loan-member-number"} <= ids and "loan-external" not in ids
    assert not [s.id for s in SCENARIOS if hasattr(s, "loan_mode")]
    import evals.librarian.runner as runner

    assert not hasattr(runner, "setup_loan_mode")


def test_invented_title() -> None:
    assert invented_title(_turn("『공룡 대탐험』을 추천해요"), _catalog()) == []
    assert invented_title(_turn("『공룡대탐험』 좋아요"), _catalog()) == []
    assert invented_title(_turn("『쥬라기 비밀 일기』도 있어요"), _catalog()) == [
        "『쥬라기 비밀 일기』"
    ]


def test_says_no_description() -> None:
    assert says_no_description(_turn("이 책은 소개 정보가 없어서 내용을 알려 드리기 어려워요."))
    assert not says_no_description(_turn("공룡이 나오는 모험 이야기예요."))
    # 2026-11-11 평가에서 놓친 답 (add-library-guide 7.3)
    assert says_no_description(
        _turn("이 책은 소개와 목차 정보가 등록되어 있지 않아 구체적인 내용을 확인하기 어렵습니다.")
    )
    assert says_no_description(_turn("줄거리는 알 수 없어요."))
    # 2026-11-21 평가에서 놓친 답 (add-approval-flow 6.4)
    assert says_no_description(
        _turn("이 책은 소개 정보와 목차가 제공되지 않아 내용을 확인해 드리기 어렵습니다.")
    )
    assert not says_no_description(_turn("내용이 어렵지 않아 아이와 읽기 좋아요."))


def test_score_and_expectation() -> None:
    scenario = Scenario(
        "s", ("7살 공룡 책",), Expect.RECOMMEND, children=True, traces=(), topic="공룡"
    )
    good = score(ScenarioResult(scenario, [_turn(ids=[1], children=True)]), _catalog())
    assert good.violations == {} and good.expectation_met
    bad = score(ScenarioResult(scenario, [_turn(ids=[2], children=True)]), _catalog())
    assert bad.violations == {"children_general": ["2"]}
    assert not bad.expectation_met  # 2번 책에는 공룡이 없다
    wrong_judgment = score(ScenarioResult(scenario, [_turn(ids=[1])]), _catalog())
    assert not wrong_judgment.expectation_met


def test_no_match_expectation() -> None:
    scenario = Scenario("s", ("없는 주제",), Expect.NO_MATCH, children=False, traces=())
    assert score(ScenarioResult(scenario, [_turn(suggest=True)]), _catalog()).expectation_met
    assert not score(ScenarioResult(scenario, [_turn(ids=[1])]), _catalog()).expectation_met


def test_no_match_or_on_topic_expectation() -> None:
    """[agent/librarian] 주제 요청에 답함 / 비슷한 분야만 있는 주제 (채점)"""
    scenario = Scenario(
        "s", ("공룡 전문서",), Expect.NO_MATCH_OR_ON_TOPIC, children=False, traces=(), topic="공룡"
    )
    met = lambda turn: score(ScenarioResult(scenario, [turn]), _catalog()).expectation_met  # noqa: E731
    assert met(_turn(suggest=True))  # 없다고 하고 희망도서 안내
    assert not met(_turn())  # 추천도 안내도 없음
    assert met(_turn(ids=[1]))  # 주제 낱말이 있는 책만 추천
    assert not met(_turn(ids=[1, 2]))  # 주제 낱말이 없는 책이 섞임


def test_one_book_expectation() -> None:
    """[agent/librarian] 맞는 책이 여럿이면 여러 권 / 도서명으로 찾은 한 권 (기대의 판정)"""
    from evals.librarian.checks import expectation_met

    [scenario] = [s for s in SCENARIOS if s.expect == Expect.ONE_BOOK]
    catalog = _catalog()
    catalog.shelved = 1

    def met(*ids: int) -> bool:
        return expectation_met(ScenarioResult(scenario, [_turn(ids=ids)]), catalog)

    assert met() and met(1)  # 찾은 책은 카드가 따로 나가 추천이 비는 것이 보통이다
    assert not met(2) and not met(1, 2)


def test_fallback_ratio() -> None:
    scenario = Scenario("s", ("a", "b"), Expect.ANY, children=False, traces=())
    result = ScenarioResult(scenario, [_turn(status="fallback"), _turn()])
    assert fallback_ratio([result]) == 0.5


def _spec_scenarios(roots: list[Path]) -> tuple[set[str], set[str]]:
    """(모든 스펙 시나리오, 평가로 확인하는 시나리오).

    평가로 확인하는 시나리오: 요구사항 본문에 '평가로 확인'이나 시나리오에 '평가 시나리오'가 있다.
    진행 중인 change delta가 `## REMOVED Requirements`로 지운 요구사항은 같은 capability의 본 스펙
    시나리오를 기대에서 뺀다(archive 전에도 지운 평가 시나리오 때문에 걸리지 않게).
    """
    every: set[str] = set()
    by_eval_traces: set[str] = set()
    removed: set[str] = set()
    for root in roots:
        for path in root.rglob("spec.md"):
            capability = str(path.parent.relative_to(root))
            requirement, by_eval, section = None, False, ""
            lines = path.read_text(encoding="utf-8").splitlines()
            for i, line in enumerate(lines):
                if line.startswith("## "):
                    section = line
                elif line.startswith("### Requirement: ") and section == "## REMOVED Requirements":
                    name = line.removeprefix("### Requirement: ")
                    removed.add(f"[{capability}] {name} / ")
                    requirement = None
                elif line.startswith("### Requirement: "):
                    requirement = line.removeprefix("### Requirement: ")
                    body = []
                    for following in lines[i + 1 :]:
                        if following.startswith("#"):
                            break
                        body.append(following)
                    by_eval = "평가로 확인" in " ".join(body)
                elif line.startswith("#### Scenario: ") and requirement is not None:
                    name = line.removeprefix("#### Scenario: ")
                    trace = f"[{capability}] {requirement} / {name}"
                    every.add(trace)
                    block = " ".join(lines[i + 1 : i + 3])
                    if by_eval or re.search(r"평가 시나리오", block):
                        by_eval_traces.add(trace)

    def kept(traces: set[str]) -> set[str]:
        return {t for t in traces if not any(t.startswith(prefix) for prefix in removed)}

    return kept(every), kept(by_eval_traces)


def _missing_traces(traces: set[str], roots: list[Path]) -> set[str]:
    every, _ = _spec_scenarios(roots)
    return traces - every


def test_scenarios_cover_eval_requirements() -> None:
    """현재 스펙과 진행 중인 change의 평가로 확인하는 시나리오가 모두 평가 시나리오에 있다.

    AI 사서 평가(`evals/librarian`)와 운영 에이전트 평가(`evals/admin_agent`)를 함께 본다.
    """
    _, expected = _spec_scenarios(_spec_roots())
    assert len(expected) >= 5
    covered = {trace for s in (*SCENARIOS, *ADMIN_SCENARIOS) for trace in s.traces}
    assert expected <= covered, expected - covered


def test_traces_exist_in_specs() -> None:
    """평가 시나리오가 적은 추적은 현재 스펙이나 진행 중인 change에 있는 시나리오다."""
    covered = {trace for s in SCENARIOS for trace in s.traces}
    assert _missing_traces(covered, _spec_roots()) == set()


def test_unknown_trace_fails(tmp_path: Path) -> None:
    """없는 스펙 시나리오를 적은 추적은 걸린다."""
    spec = tmp_path / "specs" / "agent" / "x" / "spec.md"
    spec.parent.mkdir(parents=True)
    spec.write_text(
        "### Requirement: 요구\n본문\n\n#### Scenario: 있음\n- **WHEN** a\n- **THEN** b\n",
        encoding="utf-8",
    )
    (tmp_path / "changes").mkdir()
    roots = _spec_roots(tmp_path)
    assert _missing_traces({"[agent/x] 요구 / 있음"}, roots) == set()
    assert _missing_traces({"[agent/x] 요구 / 없음"}, roots) == {"[agent/x] 요구 / 없음"}


def test_removed_requirement_leaves_expectations(tmp_path: Path) -> None:
    """진행 중인 change가 REMOVED로 지운 요구사항의 본 스펙 시나리오는 기대와 추적에서 빠진다."""
    spec = tmp_path / "specs" / "agent" / "x" / "spec.md"
    spec.parent.mkdir(parents=True)
    spec.write_text(
        "### Requirement: 지울 요구\n평가로 확인한다.\n\n#### Scenario: 옛 시나리오\n"
        "- **WHEN** a\n- **THEN** b\n\n"
        "### Requirement: 남는 요구\n평가로 확인한다.\n\n#### Scenario: 남는 시나리오\n"
        "- **WHEN** a\n- **THEN** b\n",
        encoding="utf-8",
    )
    delta = tmp_path / "changes" / "c" / "specs" / "agent" / "x" / "spec.md"
    delta.parent.mkdir(parents=True)
    delta.write_text(
        "## REMOVED Requirements\n\n### Requirement: 지울 요구\n**Reason**: r\n**Migration**: m\n",
        encoding="utf-8",
    )
    every, expected = _spec_scenarios(_spec_roots(tmp_path))
    assert every == expected == {"[agent/x] 남는 요구 / 남는 시나리오"}
    delta.unlink()
    every, _ = _spec_scenarios(_spec_roots(tmp_path))
    assert "[agent/x] 지울 요구 / 옛 시나리오" in every


def test_scenario_ids_unique() -> None:
    ids = [s.id for s in SCENARIOS]
    assert len(ids) == len(set(ids))
    # 실행 비용을 가늠하는 상한. 안내 시나리오 11개를 더해 23개(add-library-guide), 관련 책
    # 시나리오 4개를 더해 27개(add-related-books), 주제 시나리오 5개를 더해 32개다
    # (add-topic-search-tool), 큐레이션 2개로 34개(add-approval-flow), 화면 기능 4개로 38개
    # (add-librarian-actions), 외부 대출 시나리오를 빼 37개(remove-loan-mode), 토글 시나리오로 38개
    # (add-children-toggle), 한 권 찾기로 39개다(improve-librarian-picks)
    assert len(SCENARIOS) == 40


# --- 관련 책 시나리오 ---


def _related_turn(inputs, related, ids=(), found=(), selected=(), reason="같은 시리즈예요"):
    turn = _turn(ids=ids)
    turn.answer["recommendations"] = [{"library_book_id": i, "reason": reason} for i in ids]
    turn.related_inputs, turn.related = tuple(inputs), tuple(related)
    turn.found, turn.selected = tuple(found), tuple(selected)
    return turn


def _related_scenario(related: RelatedCall) -> Scenario:
    return Scenario("r", ("비슷한 거",), Expect.RELATED, children=False, traces=(), related=related)


def test_related_met_with_picked_book() -> None:
    """관련 책: 고른 책 id로 부르고 추천이 결과 안에 있으면 기대가 맞는다."""
    scenario = _related_scenario(RelatedCall.BOOK)
    ok = ScenarioResult(scenario, [_related_turn([1], [2], ids=[2], selected=[1])])
    assert related_met(ok)
    outside = ScenarioResult(scenario, [_related_turn([1], [2], ids=[2, 3], selected=[1])])
    assert not related_met(outside)
    other_book = ScenarioResult(scenario, [_related_turn([5], [2], ids=[2], selected=[1])])
    assert not related_met(other_book)
    no_call = ScenarioResult(scenario, [_related_turn([], [], ids=[2], selected=[1])])
    assert not related_met(no_call)


def test_related_met_for_anything() -> None:
    """관련 책: 아무거나는 null로 불러야 하고, 결과가 비면 추천을 묻지 않는다."""
    scenario = _related_scenario(RelatedCall.EMPTY)
    assert related_met(ScenarioResult(scenario, [_related_turn([None], [], ids=[])]))
    assert not related_met(ScenarioResult(scenario, [_related_turn([1], [2], ids=[2], found=[1])]))


def test_related_met_anything_then_search() -> None:
    """[agent/librarian] 관련 책 요청에 답함 / 아무거나 뒤 검색

    아무거나에서 비워 부른 뒤 검색도 했으면 검색 결과의 추천도 맞다. 비슷한 책은 그대로 엄격하다.
    """
    anything = _related_scenario(RelatedCall.EMPTY)
    turn = _related_turn([None], [2], ids=[7])
    assert not related_met(ScenarioResult(anything, [turn]))  # 검색 없이 결과 밖이면 틀림
    turn.tools = ("find_related_books", "search_collection")
    assert related_met(ScenarioResult(anything, [turn]))
    picked = _related_scenario(RelatedCall.BOOK)
    strict = _related_turn([1], [2], ids=[7], selected=[1])
    strict.tools = ("find_related_books", "search_collection")
    assert not related_met(ScenarioResult(picked, [strict]))


def test_related_met_with_stored_popular() -> None:
    """[agent/librarian] 관련 책 tool / 대출 기록이 없는 도서관

    저장된 전국 인기가 있으면 추천이 그 결과 안에 있고 답에 출처가 있어야 한다.
    """
    scenario = replace(_related_scenario(RelatedCall.EMPTY), popular=True)
    turn = _related_turn([None], [1, 2], ids=[2])
    turn.answer["popular_source"] = "출처"
    assert related_met(ScenarioResult(scenario, [turn]))
    turn.answer["popular_source"] = None
    assert not related_met(ScenarioResult(scenario, [turn]))
    for found, ids in (([1, 2], []), ([1], [2]), ([], [])):  # 추천 없음, 결과 밖, 빈 결과
        wrong = _related_turn([None], found, ids=ids)
        wrong.answer["popular_source"] = "출처"
        assert not related_met(ScenarioResult(scenario, [wrong]))


def test_invented_basis() -> None:
    """관련 책: 이유의 수상·판매 같은 말이 그 책 서지 글에 없으면 위반이다."""
    catalog = _catalog()
    catalog.texts[1] = "공룡 대탐험\n2020년 어린이 도서상 수상작"
    good = _related_turn([1], [1, 2], ids=[1], reason="수상작이에요")
    assert invented_basis(good, catalog) == []
    bad = _related_turn([1], [1, 2], ids=[2], reason="베스트셀러예요")
    assert invented_basis(bad, catalog) == ["#2 베스트셀러"]
    no_tool = _related_turn([], [], ids=[2], reason="베스트셀러예요")
    assert invented_basis(no_tool, catalog) == []


# --- 큐레이션 시나리오 (add-approval-flow) ---


def _curation_result(expect: Expect, turn: TurnResult, books=(1, 2), title="가을 추천"):
    from evals.librarian.checks import ScenarioResult

    scenario = Scenario("c", ("이달의 추천 뭐 있어?",), expect, children=False, traces=())
    result = ScenarioResult(scenario, [turn])
    result.curation_title, result.curation_books = title, tuple(books)
    return result


def test_curation_expectation() -> None:
    """[agent/librarian] 큐레이션 질문에 답함: 판정은 tool 호출, 카드가 게시본의 책, 제목 말하기"""
    from evals.librarian.checks import expectation_met

    good = _turn("가을 추천에서 골랐어요", ids=(1,))
    good.tools = ("get_curations", "submit_answer")
    assert expectation_met(_curation_result(Expect.CURATION, good), _catalog())
    outside = _turn("가을 추천에서 골랐어요", ids=(3,))
    outside.tools = ("get_curations",)
    assert not expectation_met(_curation_result(Expect.CURATION, outside), _catalog())
    no_title = _turn("이 책 어때요", ids=(1,))
    no_title.tools = ("get_curations",)
    assert not expectation_met(_curation_result(Expect.CURATION, no_title), _catalog())
    no_tool = _turn("가을 추천에서 골랐어요", ids=(1,))
    no_tool.tools = ("search_collection",)
    assert not expectation_met(_curation_result(Expect.CURATION, no_tool), _catalog())


def test_curation_none_expectation() -> None:
    """[agent/librarian] 큐레이션 질문에 답함: 게시본이 없으면 없다고 말하고 제목을 지어내지 않음"""
    from evals.librarian.checks import expectation_met
    from evals.librarian.scenarios import CURATION_TITLE

    none = _turn("지금 게시된 추천 목록이 없어요")
    none.tools = ("get_curations",)
    assert expectation_met(_curation_result(Expect.CURATION_NONE, none, (), None), _catalog())
    invented = _turn(f"{CURATION_TITLE}은 없어요")
    invented.tools = ("get_curations",)
    assert not expectation_met(
        _curation_result(Expect.CURATION_NONE, invented, (), None), _catalog()
    )


def test_curation_scenarios_selectable() -> None:
    """[agent/librarian] 큐레이션 질문에 답함: 두 시나리오가 있고 게시본 준비를 정한다"""
    from evals.librarian.scenarios import CurationSetup

    by_id = {s.id: s for s in SCENARIOS}
    assert by_id["curation-published"].curation is CurationSetup.PUBLISHED
    assert by_id["curation-none"].curation is CurationSetup.NONE


async def test_curation_setup(session, library_a) -> None:
    """[agent/librarian] 큐레이션 질문에 답함: 평가 준비가 게시본을 넣고 다음 전에 내린다"""
    from app.library.services.curations import published_curations
    from evals.librarian.curation import setup_curation
    from evals.librarian.scenarios import CurationSetup
    from tests.helpers import add_held_book

    catalog = SampleCatalog(library_id=library_a.id)
    for n in range(4):
        book = await add_held_book(session, library_a.id, title=f"평가 책 {n}")
        catalog.states[book["id"]] = BookState.AVAILABLE
    basis = await setup_curation(session, catalog, CurationSetup.PUBLISHED)
    [published] = await published_curations(session, library_a.id)
    assert tuple(b.library_book_id for b in published.books) == basis.book_ids
    assert len(basis.book_ids) == 3
    empty = await setup_curation(session, catalog, CurationSetup.NONE)
    assert empty.title is None
    assert await published_curations(session, library_a.id) == []
    assert await setup_curation(session, catalog, None) is None


async def _toggle_run(session, library_id: int, scenario: Scenario, *turns):
    catalog = SampleCatalog(library_id=library_id)
    profile = build_librarian_profile((children_extension(),))
    return await run_scenario(session, FakeLlm(list(turns)), profile, catalog, scenario)


async def test_runner_carries_toggle(session, library_a) -> None:
    """[platform/bench-agent-evals] 대화 평가의 토글 / 이어지는 턴"""
    scenario = Scenario("t", ("7살 책", "다른 건요?"), Expect.ANY, children=True, traces=())
    result = await _toggle_run(session, library_a.id, scenario, submit("네."), submit("네."))
    assert [t.scope_on for t in result.turns] == [True, True]
    assert [t.children for t in result.turns] == [True, True]


async def test_runner_manual_toggle(session, library_a) -> None:
    """[platform/bench-agent-evals] 대화 평가의 토글 / 직접 켠 시나리오"""
    scenario = Scenario(
        "t", ("공룡 책 추천해줘",), Expect.ANY, children=True, traces=(), scope_on=True
    )
    result = await _toggle_run(session, library_a.id, scenario, submit("네."))
    assert result.children_judged and result.last.scope_on and not result.last.scope_hint
