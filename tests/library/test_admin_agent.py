"""[agent/admin], [library/collection-analytics] 운영 에이전트 tool·프로필과 결과 허용 목록."""

import inspect
from datetime import date
from typing import Any, get_args

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools import Tool, ToolContext, ToolInput
from app.core import clock
from app.features.children.analytics import AUDIENCE_AXIS, admin_extension
from app.features.children.tools import SEARCH_CHILDREN_BOOKS
from app.library import curation_tools, purchase_tools
from app.library.admin_agent import ANSWER_TOOL, AdminAnswer, AdminExtension, build_admin_profiles
from app.library.analytics_tools import (
    GET_COLLECTION_STATUS,
    GET_LOAN_STATS,
    LIST_HOLDINGS_BY_STATUS,
    LIST_UNBORROWED_BOOKS,
    analytics_tools,
)
from app.library.models.library import LoanMode
from app.library.schemas.admin_results import DraftKind
from app.library.schemas.analytics import CollectionStatus, HoldingList, LoanStats, UnborrowedBooks
from tests.library.analytics_helpers import TODAY, book, loan, member

ANALYSIS_TOOLS = {
    GET_COLLECTION_STATUS,
    LIST_HOLDINGS_BY_STATUS,
    GET_LOAN_STATS,
    LIST_UNBORROWED_BOOKS,
}

# 결과 필드 허용 목록. 필드를 더하면 이 목록을 함께 고쳐야 한다(개인정보가 아닌지 본 뒤에).
ALLOWED_RESULT_FIELDS = {
    GET_COLLECTION_STATUS: {
        "group_by",
        "copies",
        "titles",
        "withdrawn_copies",
        "groups[].key",
        "groups[].label",
        "groups[].copies",
        "groups[].titles",
    },
    LIST_HOLDINGS_BY_STATUS: {
        "status",
        "total",
        "shown",
        "truncated",
        "items[].library_book_id",
        "items[].title",
        "items[].author",
        "items[].accession_number",
        "items[].call_number",
        "items[].status",
        "items[].updated_at",
        "items[].last_synced_at",
    },
    GET_LOAN_STATS: {
        "period.start",
        "period.end",
        "period.label",
        "period.in_progress",
        "group_by",
        "loans",
        "groups[].key",
        "groups[].label",
        "groups[].loans",
        "groups[].copies",
        "groups[].loans_per_copy",
        "ranking.total",
        "ranking.shown",
        "ranking.truncated",
        "ranking.items[].library_book_id",
        "ranking.items[].title",
        "ranking.items[].author",
        "ranking.items[].loans",
        "ranking.items[].in_collection",
        "current.on_loan",
        "current.overdue",
    },
    LIST_UNBORROWED_BOOKS: {
        "period.start",
        "period.end",
        "period.label",
        "period.in_progress",
        "total",
        "shown",
        "truncated",
        "items[].library_book_id",
        "items[].title",
        "items[].author",
        "items[].copies",
    },
}
RESULT_MODELS = {
    GET_COLLECTION_STATUS: CollectionStatus,
    LIST_HOLDINGS_BY_STATUS: HoldingList,
    GET_LOAN_STATS: LoanStats,
    LIST_UNBORROWED_BOOKS: UnborrowedBooks,
}


def _paths(schema: dict[str, Any], defs: dict[str, Any], prefix: str = "") -> set[str]:
    """JSON Schema의 객체 필드 경로. 목록은 `[]`, 중첩 객체는 `.`로 잇는다."""
    if "$ref" in schema:
        return _paths(defs[schema["$ref"].split("/")[-1]], defs, prefix)
    for option in schema.get("anyOf", []):
        if option.get("type") != "null":
            return _paths(option, defs, prefix)
    if schema.get("type") == "array":
        return _paths(schema["items"], defs, prefix + "[]")
    if schema.get("type") == "object" and "properties" in schema:
        paths: set[str] = set()
        for name, sub in schema["properties"].items():
            path = f"{prefix}.{name}" if prefix else name
            nested = _paths(sub, defs, path)
            paths |= nested or {path}
        return paths
    return set()


def _strict_ok(schema: dict[str, Any]) -> None:
    """strict 스키마 조건: 객체마다 추가 필드 금지, 모든 필드가 필수."""
    nodes = [schema, *schema.get("$defs", {}).values()]
    while nodes:
        node = nodes.pop()
        if not isinstance(node, dict):
            continue
        if node.get("type") == "object":
            assert node.get("additionalProperties") is False
            assert set(node.get("required", [])) == set(node.get("properties", {}))
        for value in node.values():
            if isinstance(value, dict):
                nodes.append(value)
            elif isinstance(value, list):
                nodes.extend(v for v in value if isinstance(v, dict))


def _tools(axes=(AUDIENCE_AXIS,)) -> dict[str, Any]:
    return {t.name: t for t in analytics_tools(axes)}


def test_result_fields_allowlist() -> None:
    """[library/collection-analytics] 분석 결과의 개인정보 / 결과 필드 목록"""
    for name, model in RESULT_MODELS.items():
        schema = model.model_json_schema()
        assert _paths(schema, schema.get("$defs", {})) == ALLOWED_RESULT_FIELDS[name], name


def test_tool_schemas_are_strict() -> None:
    """[library/collection-analytics] 분석 축 / 축 없는 조립 (축 있음·없음 모두 strict 스키마)"""
    for axes in ((), (AUDIENCE_AXIS,)):
        for tool in analytics_tools(axes):
            _strict_ok(tool.spec.parameters)


def test_no_axis_assembly() -> None:
    """[library/collection-analytics] 분석 축 / 축 없는 조립"""
    for tool in analytics_tools(()):
        assert "audience" not in str(tool.spec.parameters), tool.name
    with_axis = _tools()[GET_COLLECTION_STATUS].spec.parameters
    assert "audience" in with_axis["properties"]


def test_input_rejects_library_id() -> None:
    """[library/collection-analytics] 분석의 기관 범위 / 입력의 기관 값"""
    model = _tools()[GET_COLLECTION_STATUS].input_model
    with pytest.raises(ValidationError):
        model.model_validate({"group_by": None, "fields": None, "audience": None, "library_id": 2})


def test_input_rejects_unknown_field_and_withdrawn() -> None:
    """[library/collection-analytics] 공통 필터 / 없는 분야 값"""
    tools = _tools()
    with pytest.raises(ValidationError):
        tools[GET_COLLECTION_STATUS].input_model.model_validate(
            {"group_by": None, "fields": ["과학"], "audience": None}
        )
    with pytest.raises(ValidationError):
        tools[LIST_HOLDINGS_BY_STATUS].input_model.model_validate(
            {"status": "withdrawn", "fields": None, "audience": None, "limit": 20}
        )
    with pytest.raises(ValidationError):
        tools[GET_LOAN_STATS].input_model.model_validate(
            {
                "period": "this_month",
                "month": None,
                "group_by": "book",
                "fields": None,
                "audience": None,
                "top_n": 21,
            }
        )


def test_inputs_are_all_recorded() -> None:
    """[library/collection-analytics] 분석 결과의 개인정보 / 입력 기록"""
    stats = _tools()[GET_LOAN_STATS]
    assert set(stats.record_fields) == {
        "period",
        "month",
        "group_by",
        "fields",
        "audience",
        "top_n",
    }
    for tool in analytics_tools((AUDIENCE_AXIS,)):
        assert set(tool.record_fields) == set(tool.input_model.model_fields), tool.name


async def test_tool_handler_runs_service(
    session: AsyncSession, library_a, monkeypatch: pytest.MonkeyPatch
) -> None:
    """[library/collection-analytics] 분야별 권당 대출 / 권당 대출 (tool로 부름)"""
    monkeypatch.setattr(clock, "today", lambda: TODAY)
    _, holdings = await book(session, library_a.id, "available", "available", kdc="400")
    who = await member(session, library_a.id)
    for day in (2, 3, 4):
        await loan(session, holdings[0], who, date(2026, 11, day), date(2026, 11, day))
    tool = _tools()[GET_LOAN_STATS]
    data = tool.input_model.model_validate(
        {
            "period": "this_month",
            "month": None,
            "group_by": "field",
            "fields": ["자연과학"],
            "audience": None,
            "top_n": 10,
        }
    )
    result = await tool.handler(ToolContext(library_a.id, session), data)
    science = next(g for g in result["groups"] if g["key"] == "자연과학")
    assert (science["loans"], science["copies"], science["loans_per_copy"]) == (3, 2, 1.5)
    assert result["period"]["label"] == "2026년 11월 1일~19일"


# 운영 에이전트 프로필


def test_profile_tools_by_loan_mode() -> None:
    """[agent/admin] 운영 방식별 tool / 자체 대출 기관"""
    profiles = build_admin_profiles([admin_extension()])
    internal = {t.name for t in profiles[LoanMode.INTERNAL].tools}
    assert internal == ANALYSIS_TOOLS | {
        "search_collection",
        "search_children_books",
        "draft_curation",
        "list_overdue_loans",
        "list_purchase_candidates",
        "draft_purchase_request",
    }
    assert profiles[LoanMode.INTERNAL].answer_tool is ANSWER_TOOL


def test_profile_external_has_no_loan_tools() -> None:
    """[agent/admin] 운영 방식별 tool / 외부 대출 기관"""
    external = {t.name for t in build_admin_profiles([admin_extension()])[LoanMode.EXTERNAL].tools}
    assert external == {
        GET_COLLECTION_STATUS,
        LIST_HOLDINGS_BY_STATUS,
        "search_collection",
        "search_children_books",
        "draft_curation",
        "list_purchase_candidates",
        "draft_purchase_request",
    }


def test_profile_has_no_approval_tools() -> None:
    """[agent/admin] 운영 방식별 tool / 승인 tool 없음"""
    for profile in build_admin_profiles([admin_extension()]).values():
        names = {t.name for t in profile.tools}
        words = ("approve", "reject", "publish", "confirm")
        assert not {n for n in names if any(w in n for w in words)}
        reads = {
            "search_collection",
            "search_children_books",
            "list_overdue_loans",
            "list_purchase_candidates",
        }
        writes = names - ANALYSIS_TOOLS - reads
        assert writes <= {"draft_curation", "draft_purchase_request"}


def test_answer_length_limit() -> None:
    """[agent/admin] 운영 에이전트 최종 답 / 길이 초과"""
    with pytest.raises(ValidationError):
        AdminAnswer.model_validate({"message": "가" * 601, "unsupported": None})
    with pytest.raises(ValidationError):
        AdminAnswer.model_validate({"message": "답", "unsupported": "unknown"})
    assert ANSWER_TOOL.record_fields == ("unsupported",)


def test_prompt_without_children_feature() -> None:
    """[features/children] 운영 에이전트 어린이 문구 / 기능 없는 프롬프트"""
    plain = build_admin_profiles()
    with_children = build_admin_profiles([admin_extension()])
    for mode in LoanMode:
        assert "audience" not in plain[mode].system_prompt
        assert "audience=children" in with_children[mode].system_prompt
        assert "search_children_books" not in plain[mode].system_prompt
        assert "search_children_books" not in {t.name for t in plain[mode].tools}
        for tool in plain[mode].tools:
            assert "audience" not in str(tool.spec.parameters)


class _NoInput(ToolInput):
    pass


async def _noop(ctx: ToolContext, data: _NoInput) -> dict[str, Any]:
    return {}


FEATURE_TOOL = Tool("feature_probe", "기능 tool 확인용", _NoInput, _noop, "확인하고 있어요")


def test_profile_includes_feature_tools() -> None:
    """[agent/admin] 운영 방식별 tool / 기능이 등록한 tool"""
    with_feature = build_admin_profiles([AdminExtension(tools=(FEATURE_TOOL,))])
    plain = build_admin_profiles()
    for mode in LoanMode:
        assert FEATURE_TOOL in with_feature[mode].tools
        assert "feature_probe" not in {t.name for t in plain[mode].tools}


def test_prompt_asks_for_haeyo_style() -> None:
    """[agent/admin] 운영 에이전트 답 말투 / 프롬프트의 말투 규칙"""
    for profile in build_admin_profiles().values():
        prompt = profile.system_prompt
        assert "답은 해요체로 쓴다" in prompt
        assert '"장서"는 "책", "안내문 틀"·"틀"은 "연체 안내 양식"' in prompt
        assert "[승인 목록]" in prompt
        assert "[도서관 안내]" in prompt


def test_profile_version() -> None:
    """[agent/admin] 운영 에이전트 답 말투 / 프로필 버전"""
    assert {p.version for p in build_admin_profiles().values()} == {"v7"}


def test_prompt_points_to_guide_tab_for_notice() -> None:
    """[agent/admin] 운영 에이전트 답 말투 / 프롬프트의 연체 안내 양식 안내"""
    profiles = build_admin_profiles([admin_extension()])
    internal = profiles[LoanMode.INTERNAL].system_prompt
    notice = internal[internal.index("연체 안내\n") :]
    assert "[도서관 안내] 탭" in notice
    assert "tool을 부르지 않" in notice
    for profile in profiles.values():
        assert "draft_overdue_notice" not in profile.system_prompt
        assert "연체 안내 양식을 승인" not in profile.system_prompt
        assert "연체 안내 양식, 구매 요청서를" not in profile.system_prompt


def test_draft_kinds() -> None:
    """[agent/admin] 초안 결과 사건 / 안내문 틀 초안"""
    assert set(get_args(DraftKind)) == {"curation", "purchase"}


def test_prompt_table_answer_rule() -> None:
    """[agent/admin] 결과 표가 있는 답 / 프롬프트의 표 규칙"""
    for profile in build_admin_profiles().values():
        prompt = profile.system_prompt
        assert "질문이 묻는 값(합계, 가장 높거나 낮은 줄과 그" in prompt
        assert "그 밖의 줄은 숫자를 줄마다 되풀이하지 않고 표를 보라고" in prompt
        assert '사본 수(copies)는 "권", 서명 수(titles)는 "종"이다' in prompt
        assert '"부"를 단위로 쓰지 않는다' in prompt


def test_prompt_curation_rules() -> None:
    """[agent/admin] 초안 안내와 큐레이션의 프롬프트 규칙 / 프롬프트의 큐레이션 규칙"""
    for profile in build_admin_profiles().values():
        prompt = profile.system_prompt
        assert "같은 시리즈의 책은 2권까지만 넣는다" in prompt
        assert "소개(intro)는 꼭 쓴다. 큐레이션 주제를 한 문장으로 쓴다" in prompt
        assert "승인 대기로 올렸다는 안내는 답에 한 번만 쓴다" in prompt


def test_draft_notes_do_not_ask_to_say() -> None:
    """[agent/admin] 초안 안내와 큐레이션의 프롬프트 규칙 / 초안 안내는 프롬프트에만"""
    for module in (curation_tools, purchase_tools):
        source = inspect.getsource(module._draft)
        note = source[source.index('"note"') :]
        assert "알린다" not in note, module.__name__
        assert "말한다" not in note, module.__name__


def test_admin_profiles_have_children_search_tool() -> None:
    """[features/children] 어린이 도서 검색 tool / 운영 에이전트에도 있음"""
    for profile in build_admin_profiles([admin_extension()]).values():
        assert SEARCH_CHILDREN_BOOKS in profile.tools
        assert "find_related_children_books" not in {t.name for t in profile.tools}


def test_children_curation_prompt_note() -> None:
    """[features/children] 운영 에이전트 어린이 문구 / 어린이 큐레이션 문구"""
    for profile in build_admin_profiles([admin_extension()]).values():
        assert (
            "draft_curation에는 search_children_books 결과에 나온 책만 넣는다"
            in profile.system_prompt
        )


def test_external_prompt_has_no_overdue_notice_rules() -> None:
    """[agent/admin] 운영 방식별 tool / 외부 대출 기관 (연체 안내 규칙은 자체 대출 기관 문구에만)"""
    profiles = build_admin_profiles([admin_extension()])
    external = profiles[LoanMode.EXTERNAL].system_prompt
    internal = profiles[LoanMode.INTERNAL].system_prompt
    for word in ("list_overdue_loans", "[도서관 안내] 탭의 연체 안내 양식"):
        assert word not in external, word
        assert word in internal, word
    assert (
        "unsupported=no_data로 답하고, [승인 목록]·승인·[오늘의 연체]를 안내하지 않는다" in external
    )
