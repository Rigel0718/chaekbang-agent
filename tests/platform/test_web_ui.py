"""[platform/web-ui] 화면 서빙과 화면 코드의 계약. 화면 동작은 design의 브라우저 확인이 본다."""

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import get_args

import pytest
from fastapi.routing import APIRoute
from httpx import AsyncClient

from app.central.external.http import StopReason
from app.central.models import ExternalSource
from app.core.config import get_settings
from app.core.schemas import Page
from app.features.children.models import Audience
from app.features.children.schemas import AudienceRead, RefreshResult
from app.library.api.catalog import MAX_QUERY_LENGTH
from app.library.importing import rows as import_rows
from app.library.importing.columns import LABELS
from app.library.models.catalog import AcquisitionType, HoldingSource, HoldingStatus
from app.library.models.overdue_message import ExclusionReason, MessageStatus
from app.library.overdue_template import BODY_LIMIT
from app.library.schemas.admin_action import AdminActionRead
from app.library.schemas.admin_results import ActionLink, DraftKind, DraftLink, TableResult
from app.library.schemas.book_request import BookRequestAdminRead
from app.library.schemas.catalog import (
    BookSummary,
    FoundBook,
    HoldingCreate,
    HoldingRead,
    LibraryBookCreate,
    LibraryBookRead,
    RelatedBook,
)
from app.library.schemas.circulation import (
    MemberActivity,
    MemberActivityLoan,
    MemberActivityRequest,
    MemberCreate,
    MemberListRead,
    MemberUpdate,
)
from app.library.schemas.guide import (
    MAX_ENTRIES,
    MAX_SPANS_PER_DAY,
    ClosureCreate,
    ClosureRead,
    DayHours,
    DaySchedule,
    EntryIn,
    EntryRead,
    GuideRead,
    GuideUpdate,
    Span,
    SpanIn,
    Today,
)
from app.library.schemas.holding_imports import HoldingImportRead, HoldingImportRow
from app.library.schemas.librarian import BookCard
from app.library.schemas.library import LibraryRead, LibraryUpdate
from app.library.schemas.overdue_message import (
    ExcludedCounts,
    MessageCounts,
    OverdueMessageBatchRead,
)
from app.library.schemas.overdue_notice import TemplateRead
from app.library.schemas.registration import (
    CandidateCounts,
    CandidateCreate,
    CandidateFileResult,
    CandidatePage,
    CandidateRead,
    CandidateUpdate,
    FoundBookRead,
    LookupResult,
    RegisterResult,
)
from app.library.services.members import MemberSort
from app.library.services.registration import CandidateGroup, Reason
from app.main import app

WEB = Path(__file__).resolve().parents[2] / "app" / "web"
PUBLIC = WEB / "public"
INDEX = PUBLIC / "librarian" / "index.html"
LOGIN_INDEX = PUBLIC / "login" / "index.html"
ADMIN_INDEX = PUBLIC / "admin" / "index.html"
OPERATOR_INDEX = PUBLIC / "operator" / "index.html"
SCREEN_INDEXES = [INDEX, LOGIN_INDEX, ADMIN_INDEX, OPERATOR_INDEX]


def _js_files() -> list[Path]:
    return sorted(PUBLIC.rglob("*.js"))


def _code(path: Path) -> str:
    """주석 줄을 뺀 소스. 규칙 검사가 주석 속 낱말에 걸리지 않게 한다."""
    return re.sub(r"(?m)^\s*//.*$", "", path.read_text(encoding="utf-8"))


def _reference(base: Path, ref: str) -> Path | None:
    """HTML이 참조하거나 JS가 불러오는 같은 출처의 파일."""
    if ref.startswith(("http:", "https:", "data:", "#")):
        return None
    if ref.endswith("/"):  # 화면 이동 링크(/ui/login/). 화면 HTML은 따로 내주는지 본다
        return None
    if ref.startswith("/ui/"):
        return PUBLIC / ref.removeprefix("/ui/")
    return (base.parent / ref).resolve()


def _local_references(path: Path) -> list[Path]:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".html":
        refs = re.findall(r"""(?:src|href)=["']([^"']+)["']""", text)
    elif path.suffix == ".js":
        refs = re.findall(r"""(?:from|import)\s*\(?\s*["'](\.{1,2}/[^"']+)["']""", text)
    else:
        refs = []
    found = [_reference(path, ref.split("?")[0]) for ref in refs]
    return [p for p in found if p is not None]


def _reachable() -> set[Path]:
    seen: set[Path] = set()
    todo = [index for index in SCREEN_INDEXES if index.exists()]
    while todo:
        current = todo.pop()
        if current in seen:
            continue
        seen.add(current)
        todo.extend(_local_references(current))
    return seen


# 이용자 화면 내주기


@pytest.mark.parametrize("url", ["/ui/librarian/", "/ui/login/", "/ui/admin/", "/ui/operator/"])
async def test_screen_html_is_served_without_token(client: AsyncClient, url: str):
    """[web-ui] 화면 HTML(이용자·로그인·관리자): 토큰 없이 200이고 HTML이다."""
    response = await client.get(url)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")


async def test_every_referenced_file_is_served(client: AsyncClient):
    """[web-ui] 화면이 참조하는 파일: 스타일, 스크립트, 불러오는 모듈이 모두 200이다."""
    files = _reachable()
    assert len(files) > 1  # 틀 말고 참조가 있어야 이 검사가 뜻이 있다
    for path in files:
        assert path.exists(), f"참조하는 파일이 없다: {path}"
        url = "/ui/" + path.relative_to(PUBLIC).as_posix()
        assert (await client.get(url)).status_code == 200, url


@pytest.mark.parametrize("url", ["/ui/shared/base.css", "/ui/operator/"])
async def test_screen_files_are_revalidated(client: AsyncClient, url: str):
    """[web-ui] 화면 파일은 매번 확인 / 헤더: Cache-Control이 no-cache다."""
    response = await client.get(url)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"


async def test_unchanged_screen_file_is_304(client: AsyncClient):
    """[web-ui] 화면 파일은 매번 확인 / 바뀌지 않은 파일: ETag를 보내면 304다."""
    first = await client.get("/ui/shared/base.css")
    again = await client.get(
        "/ui/shared/base.css", headers={"If-None-Match": first.headers["etag"]}
    )
    assert again.status_code == 304


async def test_missing_screen_file_is_404(client: AsyncClient):
    """[web-ui] 없는 화면 파일: 404다."""
    assert (await client.get("/ui/librarian/없는파일.js")).status_code == 404


@pytest.mark.parametrize("name", ["README.md", "CLAUDE.md"])
async def test_package_docs_are_not_served(client: AsyncClient, name: str):
    """[web-ui] 화면 패키지 문서는 내주지 않는다."""
    assert (WEB / name).exists()
    assert (await client.get(f"/ui/{name}")).status_code == 404


# 화면 경로가 API를 가리지 않음


async def test_librarian_messages_still_requires_token(client: AsyncClient):
    """[web-ui] AI 사서 대화 경로: 토큰 없이 401이다(화면이 가리지 않는다)."""
    assert (await client.post("/librarian/messages", json={"message": "안녕"})).status_code == 401


async def test_catalog_suggest_still_requires_token(client: AsyncClient):
    """[web-ui] 검색 경로: 토큰 없이 401이다."""
    assert (await client.get("/catalog/suggest", params={"q": "데"})).status_code == 401


async def test_api_docs_still_served(client: AsyncClient):
    """[web-ui] API 문서: 200이다."""
    assert (await client.get("/docs")).status_code == 200


# 기존 API만 사용

# 화면이 부르는 경로와 메서드. 서버의 OpenAPI 경로에 모두 있어야 한다.
ALLOWED_CALLS = {
    "/auth/login": {"POST"},
    "/auth/me": {"GET"},
    "/auth/logout": {"POST"},
    "/auth/member-login": {"POST"},
    "/auth/member-logout": {"POST"},
    "/catalog/suggest": {"GET"},
    "/catalog/search": {"GET"},
    "/catalog/topic": {"GET"},
    "/catalog/books/{id}/similar": {"GET"},
    "/librarian/messages": {"POST"},
    "/librarian/sessions/{id}": {"DELETE"},
    "/librarian/curations": {"GET"},
    "/library": {"GET", "PATCH"},
    "/library/guide": {"GET", "PUT"},
    "/library/closures": {"GET", "POST"},
    "/library/closures/{id}": {"DELETE"},
    "/holdings": {"GET", "POST"},
    "/holdings/{id}": {"GET", "PATCH"},
    "/library-books": {"GET", "POST"},
    "/members": {"GET", "POST"},
    "/members/{id}": {"PATCH", "DELETE"},
    "/members/{id}/activity": {"GET"},
    "/basket": {"GET", "DELETE"},
    "/basket/{id}": {"PUT", "DELETE"},
    "/loans": {"GET", "POST"},
    "/loans/return": {"POST"},
    "/book-requests": {"GET", "POST"},
    "/book-requests/{id}": {"PATCH"},
    "/admin-agent/messages": {"POST"},
    "/admin-agent/sessions/{id}": {"DELETE"},
    "/admin-actions/{id}": {"GET"},
    "/admin-actions/{id}/confirm": {"POST"},
    "/admin-actions/{id}/cancel": {"POST"},
    "/curations": {"GET"},
    "/curations/{id}": {"GET"},
    "/curations/{id}/approve": {"POST"},
    "/curations/{id}/reject": {"POST"},
    "/curations/{id}/unpublish": {"POST"},
    "/overdue-notice-template": {"GET", "PUT", "DELETE"},
    "/purchase-requests": {"GET"},
    "/purchase-requests/{id}": {"GET"},
    "/purchase-requests/{id}/approve": {"POST"},
    "/purchase-requests/{id}/reject": {"POST"},
    "/overdue-notices/today": {"GET"},
    "/overdue-messages": {"GET", "POST"},
    "/overdue-messages/{id}": {"GET"},
    "/overdue-messages/{id}/approve": {"POST"},
    "/overdue-messages/{id}/resume": {"POST"},
    "/holding-imports": {"GET", "POST"},
    "/holding-imports/{id}": {"GET", "DELETE"},
    "/holding-imports/{id}/rows": {"GET"},
    "/holding-imports/{id}/apply": {"POST"},
    "/registration-candidates": {"GET", "POST", "DELETE"},
    "/registration-candidates/file": {"POST"},
    "/registration-candidates/lookup": {"POST"},
    "/registration-candidates/register": {"POST"},
    "/registration-candidates/{id}": {"PATCH", "DELETE"},
    "/registration-candidates/{id}/retry": {"POST"},
    "/registration-candidates/{id}/choice": {"POST"},
    "/children/refresh": {"POST"},
    "/children/books/{id}": {"GET"},
    "/library-books/{id}": {"GET"},
    # 운영자 화면(add-operator-dashboard): 로그인·로그아웃·내 정보, 현황 셋, 전국 인기 갱신
    "/operator/auth/login": {"POST"},
    "/operator/auth/logout": {"POST"},
    "/operator/auth/me": {"GET"},
    "/operator/libraries": {"GET"},
    "/operator/catalog": {"GET"},
    "/operator/agents": {"GET"},
    "/operator/popular-books/refresh": {"POST"},
}


def test_ui_has_one_static_mount_and_no_api_route():
    """[web-ui] 서버 경로: /ui 아래에는 정적 파일 경로 하나만 있고 API 경로가 없다."""
    ui = [r for r in app.routes if getattr(r, "path", "").startswith("/ui")]
    assert len(ui) == 1
    assert not isinstance(ui[0], APIRoute)
    assert not [r for r in app.routes if isinstance(r, APIRoute) and r.path.startswith("/ui")]


API_JS = PUBLIC / "shared" / "api.js"


def _api_entries() -> dict[str, str]:
    """api.js의 `export const api = { ... }` 안의 항목 이름 → 소스."""
    text = API_JS.read_text(encoding="utf-8")
    body = text[text.index("export const api = {") :]
    parts = re.split(r"^  (\w+):", body, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def _approval_bases() -> dict[str, str]:
    text = API_JS.read_text(encoding="utf-8")
    block = text[text.index("const APPROVAL_BASES = {") :].split("};")[0]
    return dict(re.findall(r"(\w+):\s*\"(/[^\"]+)\"", block))


def _entry_calls(source: str) -> set[tuple[str, str]]:
    """api 항목 하나가 부르는 (경로, 메서드). 승인 종류 자리는 종류마다 풀어 쓴다."""
    bases = _approval_bases()
    method = (re.search(r'method:\s*"(\w+)"', source) or [None, "GET"])[1]
    literal = re.search(r"(?:request|query)\(\s*`([^`]+)`", source) or re.search(
        r"(?:request|query)\(\s*[\"'](/[^\"']+)[\"']", source
    )
    assert literal, source
    raw = literal.group(1).split("?")[0]
    results: set[tuple[str, str]] = set()
    if "APPROVAL_BASES[kind]" in raw:
        for base in bases.values():
            results.add((raw.replace("${APPROVAL_BASES[kind]}", base), method))
    elif "APPROVAL_BASES.curations" in raw:
        results.add((raw.replace("${APPROVAL_BASES.curations}", bases["curations"]), method))
    else:
        results.add((raw, method))
    return {(re.sub(r"\$\{[^}]*\}", "{id}", path), m) for path, m in results}


def _screen_calls() -> set[tuple[str, str]]:
    calls: set[tuple[str, str]] = set()
    for source in _api_entries().values():
        calls |= _entry_calls(source)
    return calls


def test_screen_requests_only_allowed_paths():
    """[web-ui] 화면이 부르는 경로: 소스의 서버 경로·메서드가 허용 목록과 같다."""
    calls = _screen_calls()
    expected = {(path, method) for path, methods in ALLOWED_CALLS.items() for method in methods}
    assert calls == expected, f"차이: {calls ^ expected}"
    # api.js 밖에는 서버 경로를 쓰는 곳이 없다(화면 이동 /ui/ 경로는 제외)
    for path in _js_files():
        if path == API_JS:
            continue
        text = path.read_text(encoding="utf-8")
        for raw in re.findall(r"""[`'"](/[a-z][^`'"\s]*)[`'"]""", text):
            assert raw.startswith("/ui/"), f"api.js 밖의 서버 경로: {path} {raw}"


def test_screen_requests_exist_on_server():
    """[web-ui] 부르는 경로가 서버에 있음: 모든 (경로, 메서드)가 서버 OpenAPI에 있다."""
    server: dict[tuple[str, str], bool] = {}
    for route, operations in app.openapi()["paths"].items():
        for method in operations:
            server[(re.sub(r"\{[^}]*\}", "{id}", route), method.upper())] = True
    missing = [call for call in _screen_calls() if call not in server]
    assert not missing, f"서버에 없는 경로: {missing}"


# 회원 토큰의 행선지


def test_member_token_header_only_in_loan_request_logout():
    """[web-ui] 회원 토큰의 행선지: `X-Member-Token`은 대출·신청·담은 책·로그아웃에만 붙는다."""
    entries = _api_entries()
    assert {name for name, src in entries.items() if "MEMBER_HEADER" in src} == {
        "memberLogout",
        "borrow",
        "requestBook",
        "basket",
        "addBasket",
        "removeBasket",
        "clearBasket",
    }
    # 헤더 이름을 쓰는 곳은 api.js의 상수 하나뿐이다
    for path in _js_files():
        text = _code(path)
        assert text.count("X-Member-Token") == (1 if path == API_JS else 0), path


def test_member_number_nowhere_but_admin_readers():
    """[web-ui] 회원 토큰의 행선지: `member_number`는 관리자 회원 값 파일 말고는 어디에도 없다."""
    readers = {PUBLIC / "admin" / name for name in ("requests.js", "overdue.js", "members.js")}
    for path in _js_files():
        if path not in readers:
            assert "member_number" not in _code(path), path


def test_member_required_error_kind():
    """[web-ui] 회원 로그인: 403은 회원 세션 오류(member_required)이고 401과 따로 다룬다."""
    code = _code(API_JS)
    assert '403: "member_required"' in code
    actions = _code(PUBLIC / "librarian" / "actions.js")
    assert 'error.kind === "member_required"' in actions
    assert actions.count("ui.onMemberLost()") == 1
    # 회원 세션 오류는 키오스크 토큰을 지우거나 로그인 화면으로 보내지 않는다
    block = actions[actions.index('error.kind === "member_required"') :].split("} else {")[0]
    assert not re.search(r"goLogin|clearToken|onUnauthorized", block)


def test_member_token_not_in_storage():
    """[web-ui] 회원 토큰은 저장소에 없음: 회원 토큰은 member.js의 변수 한 칸에만 있다."""
    member_js = _code(PUBLIC / "librarian" / "member.js")
    assert not re.search(r"localStorage|sessionStorage|indexedDB|document\.cookie", member_js)
    assert "setToken" not in member_js
    for path in (PUBLIC / "librarian").glob("*.js"):
        assert "setToken" not in _code(path), path


def test_member_login_markup():
    """[web-ui] 회원 로그인: 로그인은 보이고 담은 책·로그아웃은 숨김으로 시작한다."""
    html = INDEX.read_text(encoding="utf-8")

    def tag(element_id: str) -> str:
        match = re.search(rf"<\w+\b[^>]*\bid=\"{element_id}\"[^>]*>", html)
        assert match, element_id
        return match.group(0)

    assert not re.search(r"\bhidden\b", tag("open-login"))
    for element_id in ("basket-toggle", "basket", "basket-clear", "member-status", "member-logout"):
        assert re.search(r"\bhidden\b", tag(element_id)), element_id
    # 회원번호 칸은 없고 휴대폰 번호 칸이 하나 있다
    assert 'id="in-member"' not in html and "회원번호" not in html
    assert len(re.findall(r"<input\b[^>]*\bid=\"in-phone\"", html)) == 1
    for field in re.findall(r"<input\b[^>]*>", html):
        if re.search(r'id="in-(phone|accession|title|author|isbn)"', field):
            assert 'autocomplete="off"' in field, field


def test_member_logout_also_clears_the_chat():
    """[web-ui] 이용자 화면의 무입력·이용 상한 비우기: 회원 로그아웃은 바로 시작 화면이다."""
    code = _code(LIBRARIAN_MAIN)
    # 버튼·무입력·이용 상한: 문구 없이 resetAll로 바로 시작 화면(익명 시계를 다시 세지 않음)
    body = code[code.index("function memberLogout(") :].split("\n}\n")[0]
    assert "idle.memberLoggedOut();" in body and "member.logout()" in body
    assert "resetAll({ toStart: true })" in body and "showNotice" not in body
    # 403은 시작 화면 없이 화면만 로그아웃하고 로그인 칸으로 간다
    lost = code[code.index("function memberLost(") :].split("\n}\n")[0]
    assert (
        "resetChat();" in lost and "idle.memberLoggedOut();" in lost and "basket.clear();" in lost
    )
    assert "toStart" not in lost
    # resetAll은 대화·담은 책·입력칸을 비운다
    reset_all = code[code.index("function resetAll(") :].split("\n}\n")[0]
    assert "chat.reset();" in reset_all and "basket.clear();" in reset_all
    # [새 대화]는 로그인과 담은 책을 남긴다
    reset_chat = code[code.index("function resetChat()") :].split("\n}\n")[0]
    assert "basket.clear" not in reset_chat and "member.logout" not in reset_chat


def test_staff_login_link():
    """[web-ui] 이용자 화면의 직원 로그인 이동: 로그인 화면으로 가는 링크는 이동만 한다."""
    html = INDEX.read_text(encoding="utf-8")
    link = re.search(r"<a\b[^>]*\bid=\"staff-login\"[^>]*>", html)
    assert link and 'href="/ui/login/"' in link.group(0)
    assert not re.search(r"\bhidden\b", link.group(0))
    # 링크는 HTML뿐이다: 직원 로그아웃도 토큰 지우기도 하지 않는다
    for path in (PUBLIC / "librarian").glob("*.js"):
        assert "staff-login" not in _code(path), path


def test_member_status_shows_phone_tail_only():
    """[web-ui] 이용자 화면의 번호 로그인 / 로그인 중 표시·뒤 4자리의 출처:
    위 띠에는 입력한 번호의 뒤 4자리와 "로그인 중"만 보이고,
    뒤 4자리는 응답이 아니라 보낸 입력값에서 만든다."""
    html = INDEX.read_text(encoding="utf-8")
    assert "hidden" in _tag(html, "member-status")
    member = _code(PUBLIC / "librarian" / "member.js")
    login = member[member.index("async login(phone)") :].split("\n    },\n")[0]
    # 보낸 번호에서 숫자만 남겨 끝 4자리. 응답에서는 토큰만 읽는다
    assert 'phone.replace(/\\D/g, "").slice(-4)' in login
    assert re.findall(r"response\.(\w+)", login) == ["member_token"]
    # 로그아웃하면 지운다
    logout = member[member.index("async logout(") :].split("\n    },\n")[0]
    assert 'tail = "";' in logout
    assert "localStorage" not in member and "sessionStorage" not in member
    main = _code(LIBRARIAN_MAIN)
    render = main[main.index("function renderMember") :].split("\n}\n")[0]
    assert "`${member.tail}님 로그인 중`" in render
    assert "textContent" in render


def test_chat_request_body_keys():
    """[web-ui] 대화 요청의 본문: 키는 session_id, message, selected_library_book_id, scope,
    scope_auto뿐이다."""
    text = (PUBLIC / "librarian" / "chat.js").read_text(encoding="utf-8")
    keys = set(re.findall(r"runTurn\(\{\s*(\w+):", text)) | set(
        re.findall(r"\.\.\.sent,\s*(\w+):", text)
    )
    [extra] = re.findall(r"const sent = \{ \.\.\.body, ([^}]*) \};", text)
    keys |= set(re.findall(r"(\w+):", extra))
    assert keys == {"message", "selected_library_book_id", "session_id", "scope", "scope_auto"}
    assert "openMessages" in _api_entries()


# 대출·반납 버튼


def test_loan_button_starts_hidden_and_request_button_is_shown():
    """[web-ui] 대출·반납 버튼 / 처음 그린 화면: [대출·반납]과 [희망도서 신청]이 모두
    숨김이 아니다."""
    html = INDEX.read_text(encoding="utf-8")
    loan = re.search(r"<button\b[^>]*\bid=\"open-loan\"[^>]*>", html)
    request = re.search(r"<button\b[^>]*\bid=\"open-request\"[^>]*>", html)
    assert loan and not re.search(r"\bhidden\b", loan.group(0))
    assert request and not re.search(r"\bhidden\b", request.group(0))


def test_loan_button_shown_only_for_internal_library():
    """[web-ui] 대출·반납 버튼 / 운영 방식을 읽지 않음: loan_mode·due_is_estimate를 읽는 곳과
    [대출·반납]을 숨기는 곳이 없다."""
    for path in sorted((PUBLIC / "librarian").glob("*.js")) + [PUBLIC / "shared" / "card.js"]:
        text = _code(path)
        assert "loan_mode" not in text and "due_is_estimate" not in text, path
        assert not re.search(r"loanButton\.hidden\s*=", text), path
        assert "setLoanAvailable" not in text, path


def test_desk_inputs_disable_autocomplete():
    """[web-ui] 대출·희망도서 입력칸 비우기 / 입력칸 자동 완성: 입력칸과 폼은 autocomplete="off"다.

    대출·반납, 희망도서, 로그인 세 창을 모두 본다(polish-screens-feedback).
    """
    html = INDEX.read_text(encoding="utf-8")
    counts = {"loan-dialog": 1, "request-dialog": 3, "login-dialog": 1}
    for dialog_id, count in counts.items():
        block = _block_of(html, dialog_id)
        inputs = re.findall(r"<input\b[^>]*>", block)
        assert len(inputs) == count, dialog_id
        for tag in [*inputs, re.search(r"<form\b[^>]*>", block).group(0)]:
            assert 'autocomplete="off"' in tag, tag


# 브라우저 저장


def test_token_keys_one_per_screen():
    """[web-ui] 저장소 사용: localStorage는 키오스크 키, sessionStorage는 관리자 키뿐."""
    for path in _js_files():
        code = _code(path)
        assert not re.search(r"indexedDB|document\.cookie|caches\.", code), path
        if path != API_JS:
            assert not re.search(r"localStorage|sessionStorage", code), path
    api = _code(API_JS)
    assert re.findall(r'const (\w+_TOKEN_KEY) = "([^"]+)"', api) == [
        ("KIOSK_TOKEN_KEY", "chaekbang.kiosk.token"),
        ("ADMIN_TOKEN_KEY", "chaekbang.admin.token"),
        ("OPERATOR_TOKEN_KEY", "chaekbang.operator.token"),
    ]
    local = re.findall(r"localStorage\.(\w+)Item\(\s*(\w+)", api)
    session = re.findall(r"sessionStorage\.(\w+)Item\(\s*(\w+)", api)
    assert local == [(op, "KIOSK_TOKEN_KEY") for op in ("get", "set", "remove")]
    assert sorted(session) == sorted(
        (op, key)
        for op in ("get", "set", "remove")
        for key in ("ADMIN_TOKEN_KEY", "OPERATOR_TOKEN_KEY")
    )


def test_old_token_key_and_hash_token_are_gone():
    """[web-ui] 옛 토큰 키: 옛 키 chaekbang.token과 주소의 #token=을 읽는 곳이 없다."""
    for path in [*_js_files(), *PUBLIC.rglob("*.html")]:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"chaekbang\.token\b", text), path
        assert "#token=" not in text, path


# 서버 값의 안전한 표시


def test_no_html_interpretation():
    """[web-ui] HTML 해석 없음: 해석하는 API가 소스에 없다."""
    pattern = r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function|srcdoc"
    for path in _js_files():
        assert not re.search(pattern, path.read_text(encoding="utf-8")), path


def test_urls_go_through_safe_url():
    """[web-ui] 주소 형식: src·href에 넣는 값은 모두 safeUrl이 거른 값이다."""
    guarded = 0
    for path in _js_files():
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"setAttribute\(\s*[\"'](?:src|href)", text), path
        safe_names = set(re.findall(r"const (\w+) = safeUrl\(", text))
        for name in re.findall(r"\.(?:src|href)\s*=\s*([^;]+);", text):
            assert name.strip() in safe_names, f"safeUrl을 거치지 않은 주소: {path} {name}"
            guarded += 1
    assert guarded >= 2  # 표지와 상품 링크


# 카드 필드와 응답 스키마 일치


def _card_schema_fields() -> set[str]:
    return (
        set(BookSummary.model_fields) | set(BookCard.model_fields) | set(RelatedBook.model_fields)
    )


def _card_fields_read(text: str) -> set[str]:
    return set(re.findall(r"\bbook\.(\w+)", text))


def test_card_fields_exist_in_schemas():
    """[web-ui] 카드 필드: 화면이 책 값에서 읽는 필드는 모두 응답 스키마에 있다."""
    read: set[str] = set()
    for path in _js_files():
        read |= _card_fields_read(path.read_text(encoding="utf-8"))
    assert {"title", "library_book_id", "cover_url", "reason", "basis_text"} <= read
    assert read <= _card_schema_fields(), f"스키마에 없는 필드: {read - _card_schema_fields()}"


def test_unknown_card_field_is_reported():
    """[web-ui] 필드 이름이 바뀜: 스키마에 없는 필드를 읽는 소스는 그 이름이 걸러진다."""
    renamed = "const text = book.title + book.cover_image_url;"
    assert _card_fields_read(renamed) - _card_schema_fields() == {"cover_image_url"}


# 로그인과 역할


LOGIN_JS = PUBLIC / "login" / "login.js"
LIBRARIAN_MAIN = PUBLIC / "librarian" / "main.js"


def test_login_destinations_by_role():
    """[web-ui] 역할별 행선지: kiosk·admin만 이동하고 그 밖의 역할은 이동하지 않는다."""
    code = _code(LOGIN_JS)
    table = re.search(r"const DESTINATIONS = \{(.*?)\};", code, re.DOTALL).group(1)
    assert dict(re.findall(r"(\w+):\s*\"([^\"]+)\"", table)) == {
        "kiosk": "/ui/librarian/",
        "admin": "/ui/admin/",
    }
    assert "if (!destination)" in code
    assert len(re.findall(r"location\.assign\(", code)) == 1


def test_login_inputs_disable_autocomplete_and_note_exists():
    """[web-ui] 로그인 입력칸: 아이디·비밀번호 칸과 폼은 autocomplete off, 저장 안내가 있다."""
    html = LOGIN_INDEX.read_text(encoding="utf-8")
    inputs = re.findall(r"<input\b[^>]*>", html)
    assert len(inputs) == 2
    for tag in [*inputs, re.search(r"<form\b[^>]*>", html).group(0)]:
        assert 'autocomplete="off"' in tag, tag
    assert "비밀번호를 저장하지 마세요" in html


def test_login_shows_server_message_for_401_and_429():
    """[web-ui] 로그인과 역할별 행선지 / 막힘 문구를 보이는 갈래.

    401(unauthorized)과 429(limit)는 서버 문구, 그 밖의 실패는 공통 실패 문구다.
    """
    code = _code(LOGIN_JS)
    handler = code.split("catch (error)")[1].split("finally")[0]
    assert 'const shown = error.kind === "unauthorized" || error.kind === "limit";' in handler
    assert "showError(shown && error.detail ? error.detail : GENERIC_ERROR);" in handler
    assert "setToken" not in handler


def test_kiosk_screen_requires_kiosk_role_and_has_no_logout():
    """[web-ui] 받는 역할(이용자 쪽)과 로그아웃: kiosk만 받고 이용자 화면에 로그아웃이 없다."""
    code = _code(LIBRARIAN_MAIN)
    assert code.index('await requireRole("kiosk")') < code.index("createChat(")
    # 직원 로그아웃(`/auth/logout`)은 없다. 있는 [로그아웃]은 회원 로그아웃이다.
    for path in (PUBLIC / "librarian").glob("*.js"):
        text = _code(path)
        assert "api.logout" not in text and "/auth/logout" not in text, path
        assert "clearToken" not in text, path


def test_require_role_clears_only_own_key_and_goes_to_login():
    """[web-ui] 화면의 역할 확인: 토큰 없음·401·다른 역할이면 이 화면의 키만 지우고 로그인으로."""
    code = _code(API_JS)
    body = code[code.index("export async function requireRole") :]
    assert body.count("goLogin()") == 3  # 토큰 없음, 401, 역할 다름
    assert "me.role !== role" in body
    assert re.search(r'const LOGIN_PATH = "/ui/login/"', code)
    assert re.search(r"export function goLogin\(\) \{\s*clearToken\(\);", code)


# 이용자 화면의 무입력·이용 상한 비우기

IDLE_JS = PUBLIC / "librarian" / "idle.js"


def _seconds(name: str) -> int:
    match = re.search(rf"export const {name} = (\d+) \* 1000;", _code(IDLE_JS))
    assert match, name
    return int(match.group(1))


def test_clearing_time_values():
    """[web-ui] 시간 값: 무입력 60초·알림 45초, 이용 상한 180초·알림 150초, 서버 세션보다 짧다."""
    assert _seconds("IDLE_MS") == 60
    assert _seconds("IDLE_WARN_MS") == 45
    assert _seconds("CAP_MS") == 180
    assert _seconds("CAP_WARN_MS") == 150
    session_seconds = get_settings().librarian_session_idle_minutes * 60
    assert _seconds("IDLE_MS") < session_seconds
    assert _seconds("CAP_MS") < session_seconds
    # 서버 회원 세션 수명은 이용 상한과 같다(화면이 로그아웃을 놓쳐도 서버가 같은 때 끊는다)
    assert get_settings().member_session_minutes * 60 == _seconds("CAP_MS")


def test_cap_clock_starts_at_login_and_does_not_pause_or_extend():
    """[web-ui] 이용 상한: 로그인에서 시작하고, 답 받는 중에 멈추지 않으며 입력해도 늘지 않는다."""
    code = _code(IDLE_JS)
    pause = code[code.index("pause() {") : code.index("resume() {")]
    assert "stopCap" not in pause and "armCap" not in pause
    # 상한을 거는 곳은 회원 로그인 한 곳뿐이다(첫 입력과 입력마다는 걸지 않는다)
    assert len(re.findall(r"armCap\(\)", code)) == 2  # 정의와 호출
    login = code[code.index("memberLoggedIn() {") : code.index("memberLoggedOut() {")]
    assert "armCap();" in login
    activity = code[code.index("function activity()") :].split("}\n")[0]
    assert "armCap" not in activity


def test_idle_clock_logs_out_member_only():
    """[web-ui] 이용 상한: 로그인 중에는 회원만 로그아웃하고 아니면 화면을 비운다."""
    code = _code(IDLE_JS)
    expire = code[code.index("function expire()") : code.index("function expireMember()")]
    assert "if (memberOn)" in expire and "onClear({ member: true })" in expire
    assert "reset();" in expire and "onClear({ member: false })" in expire
    assert code.count("onClear({ member: true })") == 2  # 무입력과 이용 상한


# 관리자 화면

ADMIN = PUBLIC / "admin"


def _admin_code(name: str) -> str:
    return _code(ADMIN / name)


def test_admin_screen_requires_admin_role():
    """[web-ui] 받는 역할(관리자 쪽): 관리자 화면은 admin만 받고 로그아웃이 있다."""
    code = _admin_code("main.js")
    assert code.index('await requireRole("admin")') < code.index("createChat(")
    assert "api.logout()" in code and "goLogin()" in code
    assert "persisted" in code and 'requireRole("admin")' in code.split("persisted")[1]


def test_admin_mode_tabs_start_hidden():
    """[web-ui] 관리자 화면의 탭 / 처음 그린 화면: 첫 탭은 [오늘]이고 [책 가져오기] 탭이 없으며,
    아홉 탭과 연체 안내 양식 칸이 모두 숨김이 아니다."""
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    tabs = re.findall(r'<button\b[^>]*\bclass="tab"[^>]*\bdata-tab="(\w+)"', html)
    assert len(tabs) == 9 and tabs[0] == "today", tabs
    assert "imports" not in tabs and 'id="tab-imports"' not in html
    for tag in re.findall(r'<button\b[^>]*\bclass="tab"[^>]*>', html):
        assert not re.search(r"\bhidden\b", tag), tag
    assert not re.search(r"\bhidden\b", _tag(html, "overdue-template"))


def test_admin_mode_tabs_shown_in_one_place():
    """[web-ui] 관리자 화면의 탭 / 운영 방식을 읽지 않음: loan_mode를 읽는 곳과 운영 방식 값을
    넘기는 함수(mode)가 없다."""
    for path in sorted(ADMIN.glob("*.js")):
        code = _code(path)
        assert "loan_mode" not in code, path
        assert not re.search(r"\bmode: \(\) =>|\bui\.mode\(\)", code), path
    main = _admin_code("main.js")
    for name in ("libraryMode", "overdueEnabled", "collectionEnabled", "loadLibrary"):
        assert name not in main, name


def test_admin_hidden_tab_hash_opens_today():
    """[web-ui] 관리자 화면의 탭 / 기본 탭: 기본 탭은 [오늘]이고 없는 탭의 주소는 그리로 간다."""
    code = _admin_code("main.js")
    block = code[code.index("function tabName()") :].split("\n}")[0]
    assert 'const DEFAULT_TAB = "today";' in code
    assert "if (!(name in tabs)) return DEFAULT_TAB;" in block
    assert block.count("return DEFAULT_TAB;") == 1
    # 예전 [휴관일] 주소(#closures)는 없는 탭이라 [오늘]로 간다
    tabs = code[code.index("const tabs = {") :].split("\n};")[0]
    assert "guide:" in tabs and not re.search(r"(?m)^  closures:", tabs)
    # 예전 [책 가져오기] 주소(#imports)도 없는 탭이라 [오늘]로 간다(polish-ui-dialogs)
    assert not re.search(r"(?m)^  imports:", tabs)


def test_admin_chat_request_body_keys():
    """[web-ui] 대화 요청의 본문(운영 에이전트): 키는 session_id, message뿐이다."""
    code = _admin_code("chat.js")
    keys = set(re.findall(r"adminOpenMessages\(\s*sessionId \? \{ (\w+):", code))
    keys |= set(re.findall(r"\{ session_id: sessionId, (\w+):", code))
    keys |= set(re.findall(r": \{ (\w+): text \}", code))
    assert keys == {"session_id", "message"}
    assert "member_number" not in code


def test_admin_chat_draws_results_after_answer():
    """[web-ui] 운영 대화의 표 / 사건 처리: result는 모으기만 하고 answer에서 그리며,
    table, draft, action 종류만 처리한다."""
    code = _admin_code("chat.js")
    assert 'else if (event.name === "result") results.push(event.data);' in code
    answer = code[code.index('event.name === "answer"') : code.index('event.name === "done"')]
    assert "showResults(reply, results);" in answer
    assert code.count("showResults(") == 2  # 정의 하나와 answer 갈래의 호출 하나
    kinds = set(re.findall(r'result\.kind === "(\w+)"', code))
    assert kinds == {
        TableResult.model_fields["kind"].default,
        DraftLink.model_fields["kind"].default,
        ActionLink.model_fields["kind"].default,
    }


def test_admin_chat_result_table_reads_schema_fields():
    """[web-ui] 운영 대화의 표 / 사건 처리: 읽는 result 필드가 결과 모양에 있고, 잘리면 전체 수와
    보인 수를 보인다."""
    code = _admin_code("chat.js")
    read = set(re.findall(r"\bresult\.(\w+)", code))
    read |= set(re.findall(r"const \{ ([\w, ]+) \} = result;", code)[0].split(", "))
    fields = set(TableResult.model_fields) | set(DraftLink.model_fields)
    assert read <= fields | set(ActionLink.model_fields)
    assert "if (result.truncated)" in code and "${result.total}건 중 ${rows.length}건" in code


def _card_calls(name: str) -> set[str]:
    """cards.js의 카드 함수 하나가 부르는 api 항목 이름."""
    code = _admin_code("cards.js")
    body = code[code.index(f"export function {name}(") :]
    body = body[: body.index("\n}\n")]
    return set(re.findall(r"\bapi\.(\w+)\(", body))


def test_admin_action_card_paths():
    """[web-ui] 작업 확인 카드 / 확인 카드의 경로: 작업 카드는 작업 요청 읽기·확인·취소만 부른다."""
    calls = _card_calls("actionCard")
    assert calls == {"adminAction", "confirmAdminAction", "cancelAdminAction"}
    entries = _api_entries()
    paths = set().union(*(_entry_calls(entries[name]) for name in calls))
    assert paths == {
        ("/admin-actions/{id}", "GET"),
        ("/admin-actions/{id}/confirm", "POST"),
        ("/admin-actions/{id}/cancel", "POST"),
    }
    chat = _admin_code("chat.js")
    actions = re.search(r"const ACTION_KINDS = \[([^\]]*)\];", chat).group(1)
    action_kinds = set(get_args(ActionLink.model_fields["action"].annotation))
    assert set(re.findall(r'"(\w+)"', actions)) == action_kinds
    assert "actionCard(result.id, hooks)" in chat


def test_admin_message_card_paths():
    """[web-ui] 연체 문자 카드 / 문자 카드의 경로: 읽기·승인·이어서 보내기만 부른다."""
    calls = _card_calls("messageCard")
    assert calls == {"overdueMessage", "approveOverdueMessage", "resumeOverdueMessage"}
    entries = _api_entries()
    paths = set().union(*(_entry_calls(entries[name]) for name in calls))
    assert paths == {
        ("/overdue-messages/{id}", "GET"),
        ("/overdue-messages/{id}/approve", "POST"),
        ("/overdue-messages/{id}/resume", "POST"),
    }
    chat = _admin_code("chat.js")
    assert 'result.action === "overdue_messages"' in chat
    assert "messageCard(result.id, hooks)" in chat


def test_admin_message_card_reads_schema_fields():
    """[web-ui] 연체 문자 카드: 읽는 값은 묶음 응답의 필드이고, 버튼은 서버가 허락할 때만."""
    code = _admin_code("cards.js")
    body = code[code.index("export function messageCard(") :].split("\n}\n")[0]
    assert set(re.findall(r"\bb\.(\w+)", body)) <= set(OverdueMessageBatchRead.model_fields)
    assert body.index("if (b.can_approve)") < body.index('button("승인"')
    assert body.index("if (b.can_resume)") < body.index('button("이어서 보내기"')


def test_practice_note():
    """[web-ui] 연습용 문자 안내 / 안내 문구: `is_practice`로만 켜지고 두 곳의 문구가 같다."""
    note = "연습용이라 실제 문자는 나가지 않아요."
    words = _admin_code("message-words.js")
    assert words.count(note) == 1
    for path in ADMIN.glob("*.js"):
        if path.name != "message-words.js":
            assert note not in _code(path), path
    cards = _admin_code("cards.js")
    assert cards.count("b.is_practice") == 1 and "b.is_practice ? PRACTICE_NOTE : null" in cards
    # [오늘의 연체]의 창과 멈춘 묶음 칸도 같은 카드 함수를 쓴다
    assert "messageCard(" in _admin_code("overdue.js")


def _words(name: str) -> dict[str, str]:
    code = _admin_code("message-words.js")
    body = code[code.index(f"export const {name} = {{") :].split("};")[0]
    return dict(re.findall(r'(\w+): "([^"]+)"', body))


def test_overdue_line_words():
    """[web-ui] 연체 줄의 문자 표시 / 값마다 말이 있음"""
    reasons = {reason.value for reason in ExclusionReason}
    assert set(_words("EXCLUSION_NOTES")) == set(_words("EXCLUSION_WORDS")) == reasons
    assert reasons == set(ExcludedCounts.model_fields)
    counts = _words("COUNT_WORDS")
    assert set(counts) == {status.value for status in MessageStatus}
    assert set(counts) == set(MessageCounts.model_fields)
    assert (counts["sent"], counts["failed"], counts["unknown"]) == ("보냄", "거절됨", "확인 필요")
    for name in ("EXCLUSION_NOTES", "EXCLUSION_WORDS", "COUNT_WORDS"):
        assert all(re.search("[가-힣]", word) for word in _words(name).values())
    line = _function(_admin_code("overdue.js"), "line")
    assert "EXCLUSION_NOTES[notice.exclusion]" in line
    assert "COUNT_WORDS[notice.last_message.status]" in line


def test_overdue_prepare_and_approve_are_separate():
    """[web-ui] [오늘의 연체]의 문자 보내기 / 만들기와 승인은 다른 누름"""
    code = _admin_code("overdue.js")
    assert set(re.findall(r"\bapi\.(\w+)\(", code)) == {
        "overdueToday",
        "recentOverdueMessages",
        "createOverdueMessages",
    }
    prepare = _function(code, "prepare")
    assert set(re.findall(r"\bapi\.(\w+)\(", prepare)) == {"createOverdueMessages"}
    assert code.count("api.createOverdueMessages(") == 1
    entries = _api_entries()
    assert _entry_calls(entries["createOverdueMessages"]) == {("/overdue-messages", "POST")}
    assert _entry_calls(entries["recentOverdueMessages"]) == {("/overdue-messages", "GET")}
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    panel = _block_of(html, "panel-overdue")
    assert 'id="message-dialog"' in panel
    assert re.search(r"\bhidden\b", _tag(html, "message-open"))  # 연체가 있을 때만 보인다


def test_admin_action_card_reads_schema_fields():
    """[web-ui] 작업 확인 카드: 카드가 읽는 작업 요청 값은 `AdminActionRead` 필드이고, 버튼은
    proposed일 때만 있으며 회원 값을 읽지 않는다."""
    code = _admin_code("cards.js")
    body = code[code.index("export function actionCard(") :].split("\n}\n")[0]
    assert set(re.findall(r"\ba\.(\w+)", body)) <= set(AdminActionRead.model_fields)
    assert body.index('if (a.status === "proposed")') < body.index('button("확인"')
    assert 'button("확인", () => act(() => api.confirmAdminAction(id)), "primary")' in body
    assert 'button("취소", () => act(() => api.cancelAdminAction(id)), "btn btn-quiet")' in body
    for word in ("member", "phone", "name"):
        assert word not in code, word


def test_admin_draft_card_paths():
    """[web-ui] 초안 승인 카드 / 승인 카드의 경로: 승인 카드는 초안 상세와 승인만 부르고
    반려가 없다. [승인]은 승인 목록과 같은 확인 문구로 한 번 묻는다."""
    calls = _card_calls("draftCard")
    assert calls == {"approvalGet", "approve"}
    entries = _api_entries()
    paths = set().union(*(_entry_calls(entries[name]) for name in calls))
    assert paths == {
        ("/curations/{id}", "GET"),
        ("/purchase-requests/{id}", "GET"),
        ("/curations/{id}/approve", "POST"),
        ("/purchase-requests/{id}/approve", "POST"),
    }
    code = _admin_code("cards.js")
    assert "reject" not in code
    assert 'import { APPROVE_CONFIRM, STATUS_LABELS } from "./approvals.js";' in code
    assert "if (confirm(APPROVE_CONFIRM[kind])) act(() => api.approve(kind, id));" in code
    # 성공·실패 뒤 승인 대기 수를 다시 센다(화면의 onDone)
    assert "hooks.onDone();" in code
    chat = _admin_code("chat.js")
    assert "draftCard(DRAFT_KINDS[result.draft], result.id, hooks)" in chat
    assert "onDone: ui.onDone" in chat


def test_admin_draft_kinds_match_server_and_approval_groups():
    """[web-ui] 초안 보기 / 종류 이름 맞춤: 서버의 초안 종류 둘이 승인 목록 묶음 하나씩으로 간다."""
    code = _admin_code("chat.js")
    body = re.search(r"const DRAFT_KINDS = \{([^}]*)\};", code).group(1)
    pairs = dict(re.findall(r'(\w+): "(\w+)"', body))
    assert set(pairs) == set(get_args(DraftKind)) == {"curation", "purchase"}
    approvals = _admin_code("approvals.js")
    groups = approvals[approvals.index("const KINDS = {") :].split("\n};")[0]
    assert set(pairs.values()) == set(re.findall(r"(?m)^  (\w+): \{", groups))
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    for group in pairs.values():
        assert f'id="list-{group}"' in html, group


def test_admin_open_draft_button_and_reveal():
    """[web-ui] 초안 보기: [초안 보기]는 승인 목록의 reveal을 거쳐 탭을 바꾸고, 대기에 없으면 전체
    보기로 찾은 뒤 없으면 알린다."""
    chat = _admin_code("chat.js")
    assert "onOpenDraft: ui.onOpenDraft" in chat
    assert 'button("초안 보기", () => hooks.onOpenDraft(kind, id)' in _admin_code("cards.js")
    main = _admin_code("main.js")
    assert "onOpenDraft: openDraft" in main
    assert "tabs.approvals.reveal(kind, id);" in main and 'location.hash = "approvals"' in main
    approvals = _admin_code("approvals.js")
    assert "return { show, reveal };" in approvals
    show = approvals[approvals.index("async function showTarget") :].split("\n  }")[0]
    assert show.index('view = "all"') < show.index("ui.note.textContent = NOT_FOUND")
    assert "scrollIntoView" in show
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    assert 'id="approvals-note"' in html


def test_admin_member_values_only_in_member_tabs():
    """[web-ui] 회원 값을 읽는 곳: member_number·phone은 목록 둘과 회원 탭에서만, 다시 읽음."""
    allowed = {"requests.js", "overdue.js", "members.js"}
    for path in ADMIN.glob("*.js"):
        code = _code(path)
        found = re.search(r"\.(member_number|phone)\b", code)
        assert bool(found) == (path.name in allowed), path
    # 탭에 들어올 때마다 비우고 서버에서 다시 읽는다(떠날 때 지우지는 않는다)
    for name, loader in (("requests.js", "loadMore();"), ("overdue.js", "load();")):
        code = _admin_code(name)
        shown = code[code.index("show() {") :]
        assert "replaceChildren()" in shown.split(loader)[0] or "clear();" in shown.split(loader)[0]
        assert loader in shown
        assert "hide" not in code.replace("hidden", "")
    members = _admin_code("members.js")
    shown = members[members.index("show() {") :]
    assert "replaceChildren()" in shown.split("reload();")[0] and "reload();" in shown
    assert "tabs[current].hide()" not in _admin_code("main.js")


def test_no_console_output_and_no_copy_buttons():
    """[web-ui] 콘솔 출력 없음: 화면 스크립트에 console 호출과 복사·출력·내려받기가 없다."""
    for path in _js_files():
        code = _code(path)
        assert not re.search(r"\bconsole\.", code), path
        assert not re.search(r"clipboard|window\.print|\bdownload\b|createObjectURL", code), path


def test_admin_approval_actions_guarded():
    """[web-ui] 승인 목록: 승인은 확인을 거치고 빈 반려 사유는 요청하지 않으며 고치기가 없다."""
    code = _admin_code("approvals.js")
    assert code.index("confirm(APPROVE_CONFIRM[kind])") < code.index("api.approve(kind, row.id)")
    assert code.index("if (!reason)") < code.index("api.reject(kind, row.id, reason)")
    assert "REJECT_LIMIT = 200" in code
    api_text = API_JS.read_text(encoding="utf-8")
    # 승인 목록의 고치기 없음: PUT은 담은 책 담기, 도서관 안내 바꾸기, 연체 안내 양식 저장뿐
    putting = {name for name, src in _api_entries().items() if 'method: "PUT"' in src}
    assert api_text.count('method: "PUT"') == 3
    assert putting == {"addBasket", "updateGuide", "saveOverdueTemplate"}
    # PATCH는 희망도서 닫기, 사본 상태, 회원 고치기, 대출 기간, 등록 후보 고치기뿐
    # (승인 목록의 초안은 고치지 않는다)
    patching = {name for name, src in _api_entries().items() if 'method: "PATCH"' in src}
    assert patching == {
        "closeBookRequest",
        "updateHolding",
        "updateMember",
        "updateLibrary",
        "updateCandidate",
    }
    # 상태별 동작: 게시 내리기는 큐레이션의 게시 상태에서만
    assert 'kind === "curations" && row.status === "published"' in code
    assert 'row.status === "pending_approval"' in code


def test_admin_purchase_detail_shows_estimate_and_record():
    """[web-ui] 승인 목록(구매 요청서): 추정 금액·가격 없음·조회 불가·확정본 기록을 보인다."""
    code = _admin_code("approvals.js")
    for needle in (
        "estimate.estimated_total",
        "estimate.missing_price_count",
        "estimate.unavailable",
        "가격 없음",
        "조회 불가",
        "row.total_amount",
        "row.price_source",
        "error.detail || GENERIC_ERROR",  # 409·503은 서버 문구만
    ):
        assert needle in code, needle


def test_admin_pending_count_kinds():
    """[web-ui] 운영 대화 화면: 답이 끝나면 승인 대기 수를 다시 세고, 세는 묶음은 큐레이션과
    구매 요청서 둘이다(연체 안내 양식 묶음 없음)."""
    main = _admin_code("main.js")
    chat = _admin_code("chat.js")
    assert "onDone: refreshPendingCount" in main and "ui.onDone()" in chat
    kinds = _function(main.replace("\n}\n", "\n  }\n"), "enabledKinds")
    assert 'return ["curations", "purchases"];' in kinds
    assert "templates" not in main
    assert "enabledKinds().map((kind) => api.approvalPending(kind))" in main
    assert main.count("    enabledKinds,\n") == 2  # [오늘]과 승인 목록이 같은 함수를 쓴다


def test_approvals_have_no_template_group():
    """[web-ui] 승인 목록 / 연체 안내 양식 묶음 없음: 묶음은 큐레이션과 구매 요청서 둘이고 양식
    묶음과 그 경로 호출이 없다."""
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    groups = re.findall(r'<section class="group" data-kind="(\w+)"', html)
    assert groups == ["curations", "purchases"], groups
    assert "group-templates" not in html and "list-templates" not in html
    approvals = _admin_code("approvals.js")
    kinds = approvals[approvals.index("const KINDS = {") :].split("\n};")[0]
    assert set(re.findall(r"(?m)^  (\w+): \{", kinds)) == {"curations", "purchases"}
    assert "templates" not in approvals
    assert set(_approval_bases()) == {"curations", "purchases"}
    for path in [*ADMIN.glob("*.js"), API_JS]:
        assert "overdue-notice-templates" not in path.read_text(encoding="utf-8"), path.name


def test_start_screen_shown_first_and_clear_does_not_log_out():
    """[web-ui] 시작 화면: 처음엔 보이고 시간이 다 돼 비울 때만 다시 보이며 로그아웃하지 않는다."""
    html = INDEX.read_text(encoding="utf-8")
    tag = re.search(r"<button\b[^>]*\bid=\"start-screen\"[^>]*>", html)
    assert tag and not re.search(r"\bhidden\b", tag.group(0))
    code = _code(LIBRARIAN_MAIN)
    # 시작 화면을 다시 보이는 건 시계가 부르는 resetAll 하나뿐이고 다른 비우기는 보이지 않는다
    assert code.count("toStart: true") == 2  # 시계의 익명 비우기와 회원 로그아웃 둘
    assert "loggedIn ? memberLogout() : resetAll({ toStart: true })" in code
    assert "onSessionLost() {\n    resetChat();" in code
    assert '$("new-chat").addEventListener("click", () => resetChat());' in code
    # 비우는 길(resetAll, resetChat, memberLogout, showStart)에는 직원 토큰·로그인 화면 이동이 없다
    start = code.index("function showStart()")
    end = code.index('$("composer")')
    clearing = code[start:end]
    assert not re.search(r"goLogin|clearToken|api\.logout|/auth/logout|location\.", clearing)
    assert "if (toStart) showStart();" in clearing


# 이용자 화면의 두 단계 검색

SUGGEST_JS = PUBLIC / "librarian" / "suggest.js"
CHAT_JS = PUBLIC / "librarian" / "chat.js"


def test_two_step_query_limit_matches_server():
    """[web-ui] 긴 입력: 화면의 질의 상한은 서버의 질의 상한과 같고 Enter 갈림이 쓴다."""
    match = re.search(r"export const MAX_QUERY = (\d+);", _code(SUGGEST_JS))
    assert match
    assert int(match.group(1)) == MAX_QUERY_LENGTH
    main = _code(LIBRARIAN_MAIN)
    assert 'import { MAX_QUERY, createSuggest } from "./suggest.js";' in main
    assert "text.length > MAX_QUERY" in main


def test_two_step_top_count():
    """[web-ui] 위 단 권수: 두 단계 결과의 위 단은 찾기 결과의 앞 2권이다."""
    assert re.search(r"export const TWO_STEP_TOP_COUNT = 2;", _code(CHAT_JS))
    assert "found.slice(0, TWO_STEP_TOP_COUNT)" in _code(CHAT_JS)


def test_two_step_enter_flow_and_no_session():
    """[web-ui] 두 단계 결과: 찾기 먼저, 위 단 제외, 사서에게 한 번, 세션을 안 건드린다."""
    chat = _code(CHAT_JS)
    start = chat.index("async function fillLower")
    end = chat.index("function reset()")
    flow = chat[start:end]
    # 찾기 → 주제 검색 순서, 0권·실패는 대화, 401은 로그인 화면
    assert flow.index("api.search(") < flow.index("showTwoStep(block, text, found)")
    assert "return sendText(text)" in flow
    assert "ui.onUnauthorized()" in flow
    # 아래 단은 위 단의 책을 빼고, 비거나 실패하면 제목째 지운다
    assert "!shown.has(book.library_book_id)" in flow
    assert flow.count("lower.remove()") == 2
    # 사서에게 물어보기는 한 번만 보내고 꺼진다
    assert "if (busy || ask.disabled) return;" in flow
    assert "ask.disabled = true;" in flow
    # 두 단계 결과는 서버 세션을 만들거나 바꾸지 않는다
    assert "sessionId" not in flow and "openMessages" not in flow and "endSession" not in flow
    # 찾는 중의 Enter는 무시한다
    assert "chat.busy || chat.searching" in _code(LIBRARIAN_MAIN)


# 검색어와 비슷한 말 표시(show-search-query)


@pytest.mark.skipif(shutil.which("node") is None, reason="node가 없으면 건너뜀")
def test_search_title_and_similar_note():
    """[web-ui] 검색어와 비슷한 말 표시 / 그대로 맞은 검색어, 오타, 받침 있는 비슷한 말"""
    script = (
        f"import {{ searchTitle, similarNote }} from {json.dumps(CHAT_JS.as_uri())};"
        "const note = (text) => similarNote([{ similar_text: text }, { similar_text: '둘째' }]);"
        "console.log(JSON.stringify([searchTitle('소년이 온대'), note('소년이 온다'),"
        " note('데미안'), note('나의 서울'), note('1984'), note(null), similarNote([])]));"
    )
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True
    )
    assert json.loads(done.stdout) == [
        "'소년이 온대' 검색 결과",
        "비슷한 '소년이 온다'로 찾았어요.",
        "비슷한 '데미안'으로 찾았어요.",
        "비슷한 '나의 서울'로 찾았어요.",
        "비슷한 '1984'로 찾았어요.",
        None,
        None,
    ]


def test_search_title_shown_while_waiting():
    """[web-ui] 검색어와 비슷한 말 표시 / 기다리는 동안의 제목, 모두 찾기의 비슷한 말"""
    chat = _code(CHAT_JS)
    maker = chat[chat.index("function searchBlock(") :].split("\n}\n")[0]
    assert "searchTitle(query)" in maker
    submit = chat[chat.index("async function submitText(") :].split("\n  }\n")[0]
    assert submit.index("searchBlock(text)") < submit.index("api.search(")
    every = chat[chat.index("async function showSearch(") :].split("\n  }\n")[0]
    assert every.index("searchBlock(query)") < every.index("api.search(")
    two = chat[chat.index("function showTwoStep(") :].split("\n  }\n")[0]
    # 비슷한 말 줄은 제목 바로 아래, 카드보다 앞이다
    assert two.index("addSimilarNote(block, found)") < two.index("cards(top")
    assert every.index("addSimilarNote(block, books)") < every.index("cards(books")


def test_similar_text_is_only_shown():
    """[web-ui] 검색어와 비슷한 말 표시 / 친 말로 찾는 관련된 책: 비슷한 말은 요청에 쓰지 않는다."""
    assert "similar_text" in FoundBook.model_fields
    chat = _code(CHAT_JS)
    assert chat.count("similar_text") == 1  # 문구를 만드는 곳 하나
    two = chat[chat.index("function showTwoStep(") :].split("\n  }\n")[0]
    assert "fillLower(lower, query," in two and "sendText(query)" in two


# 담은 책 칸


def test_basket_add_button_follows_login_class():
    """[web-ui] 담은 책 칸: 로그인 전에는 [담기]가 없고 바깥 클래스 하나로 바로 바뀐다."""
    css = (PUBLIC / "librarian" / "librarian.css").read_text(encoding="utf-8")
    assert re.search(r"\.btn-basket\s*\{\s*display:\s*none", css)
    assert re.search(r"\.app\.logged-in \.btn-basket\s*\{\s*display:\s*inline-block", css)
    code = _code(LIBRARIAN_MAIN)
    body = code[code.index("function renderMember(") :].split("\n}\n")[0]
    assert 'classList.toggle("logged-in", loggedIn)' in body
    # 로그인 전 담기를 로그인 뒤 이어서 하는 길은 없다
    assert "memberBasket" not in code
    assert "then:" not in _code(PUBLIC / "librarian" / "actions.js")


def test_basket_loads_after_login_and_logout_keeps_server_copy():
    """[web-ui] 담은 책 칸: 로그인하면 불러오고, 로그아웃·403은 화면의 사본만 비운다."""
    code = _code(LIBRARIAN_MAIN)
    login = code[code.index("onChange(loggedIn)") :].split("\n  },\n")[0]
    assert "basket.load()" in login
    for name in ("resetAll", "memberLost"):
        body = code[code.index(f"function {name}(") :].split("\n}\n")[0]
        assert "basket.clear();" in body and "clearBasket" not in body, name
    basket_js = _code(PUBLIC / "librarian" / "basket.js")
    clear = basket_js[basket_js.index("clear() {") :].split("\n    },")[0]
    assert "api." not in clear  # 비우기(clear)는 서버를 부르지 않는다
    assert not re.search(r"localStorage|sessionStorage|indexedDB|document\.cookie", basket_js)


def test_basket_mutations_wait_for_server():
    """[web-ui] 담은 책 칸: 서버가 성공한 뒤에 사본을 바꾸고, 실패 문구는 둘뿐이다."""
    basket_js = _code(PUBLIC / "librarian" / "basket.js")
    change = basket_js[basket_js.index("async function change(") :].split("\n  }\n")[0]
    assert change.index("await api.") < change.index("entries.set(") < change.index("catch")
    code = _code(LIBRARIAN_MAIN)
    assert '"담은 책은 10권까지예요."' in code and "GENERIC_ERROR" in code
    # 401은 로그인 화면, 403은 회원 로그아웃과 로그인 칸
    handler = code[code.index("function basketError(") :].split("\n}\n")[0]
    assert "onUnauthorized()" in handler and "memberLost()" in handler
    assert "actions.openLogin()" in handler


def test_basket_has_no_synced_time():
    """[web-ui] 담은 책 칸 / 기준 시각 없음: 담은 책 줄과 책 카드는 갱신 시각을 읽지 않는다."""
    for path in (PUBLIC / "librarian" / "basket.js", PUBLIC / "shared" / "card.js"):
        code = _code(path)
        assert "status_synced_at" not in code and "formatSynced" not in code, path
        assert "기준" not in code, path
    css = "".join(
        (PUBLIC / name).read_text(encoding="utf-8")
        for name in ("shared/base.css", "librarian/librarian.css")
    )
    assert ".synced" not in css


# 파일로 도서 등록 화면(register-books-from-file)


def _js_table(code: str, name: str) -> dict[str, str]:
    block = code[code.index(f"const {name} = {{") :].split("};")[0]
    return dict(re.findall(r"(\w+):\s*\"([^\"]+)\"", block))


def test_import_screen_reads_only_schema_fields():
    """[web-ui] 파일로 도서 등록 화면 / 화면이 읽는 값: record.·row. 필드는 응답 스키마에 있다."""
    code = _admin_code("imports.js")
    for name, schema in (("record", HoldingImportRead), ("row", HoldingImportRow)):
        used = set(re.findall(rf"\b{name}\.(\w+)", code))
        assert used, name
        assert used <= set(schema.model_fields), (name, used - set(schema.model_fields))
    assert "donor" not in set(re.findall(r"\brow\.(\w+)", code))


def test_import_screen_labels_match_server():
    """[web-ui] 파일로 도서 등록 화면 / 열과 표기의 이름: 열 키·이름이 서버와 같고
    (대출 상태 열은 없음) 표기 셋이 모두 있다."""
    code = _admin_code("imports.js")
    assert _js_table(code, "FIELD_LABELS") == LABELS
    assert "status" not in LABELS
    flags = {getattr(import_rows, name) for name in dir(import_rows) if name.startswith("FLAG_")}
    assert len(flags) == 3
    assert set(_js_table(code, "FLAG_LABELS")) == flags


def test_import_summary_line():
    """[web-ui] 파일로 도서 등록 화면 / 요약 문구: create·existing·skipped로 한 줄을 만들고
    없는 값은 0으로 보며, 제적·빠진 책·missing_count를 쓰지 않는다."""
    code = _admin_code("imports.js")
    line = _function(code, "summaryLine")
    for key in ("create", "existing", "skipped"):
        assert f"summary.{key} || 0" in line, key
    for word in ("제적", "빠진", "missing_count", "update", "unchanged"):
        assert word not in code, word
    # 등록할 도서 목록: create 행만 20줄씩, 이미 등록된 행은 목록이 없다
    assert '{ outcome: "create" }' in code
    assert '"existing" }' not in code


def test_import_created_list_columns():
    """[web-ui] 파일로 도서 등록 화면 / 미리 보기 요약: 등록할 도서 목록은
    등록번호·도서명·저자다."""
    code = _admin_code("imports.js")
    assert 'const CREATED_COLUMNS = ["등록번호", "도서명", "저자"];' in code
    assert "등록할 도서" in code and "등록한 도서" in code


def test_import_apply_confirms_once():
    """[web-ui] 파일 등록의 등록 버튼 / 대량 제적 응답의 구분: 확인창은 하나이고 "까요?"로 끝나며
    confirm_withdraw와 대량 제적 갈래가 없다(적용 취소: 확인 뒤에만 요청한다)."""
    code = _admin_code("imports.js")
    apply = _function(code, "applyRecord")
    assert apply.count("confirm(") == 1
    assert re.search(r"confirm\(`\$\{[^}]+\}권을 등록할까요\?`\)", apply), apply
    assert apply.index("confirm(") < apply.index("api.importApply(id)")
    assert code.count("api.importApply(") == 1
    for word in ("confirm_withdraw", "MASS_WITHDRAW", "importApplyConfirmed"):
        assert word not in code, word
    entries = _api_entries()
    assert "importApplyConfirmed" not in entries
    assert "confirm_withdraw" not in _code(SHARED / "api.js")


def test_import_apply_button_only_on_latest_preview():
    """[web-ui] 파일 등록의 등록 버튼 / 오래된 미리 보기: [등록]은 가장 최근 기록이
    미리 보기일 때만 만든다."""
    code = _admin_code("imports.js")
    assert 'record.status === "preview" && record.id === latestId' in code
    assert code.count('button("등록"') == 1 and 'button("적용"' not in code
    assert 'const STATUS_LABELS = { preview: "미리 보기", applied: "등록함" };' in code
    assert "latestId = page.items.length ? page.items[0].id : null;" in code


def test_import_delete_button_only_on_preview():
    """[web-ui] 파일 등록의 파일 선택과 기록 정리 / 삭제 버튼의 자리: 미리 보기에만 만들고
    확인 뒤에만 삭제를 요청한다."""
    code = _admin_code("imports.js")
    assert code.count('button("삭제"') == 1
    start = code.index('if (record.status === "preview") {')
    block = code[start:].split("box.append(actions);")[0]
    assert 'button("삭제"' in block
    assert code.index("confirm(DELETE_CONFIRM)") < code.index("api.importDelete(id)")
    assert code.count("api.importDelete(") == 1


# 도서 등록 탭(add-registration-candidates)


def test_registration_panel_places():
    """[web-ui] 도서 등록 탭 / 탭의 칸: 책 더하기(한 권·파일)와 표 셋의 자리가 있고
    [도서 목록]의 [도서 등록] 버튼과 창은 그대로 있다."""
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    panel = _block_of(html, "panel-registration")
    order = [
        panel.index(f'id="{name}"')
        for name in (
            "candidate-form",
            "candidate-file-form",
            "waiting-table",
            "ready-table",
            "review-table",
        )
    ]
    assert order == sorted(order)
    for name in ("isbn", "title", "author", "publisher", "accession"):
        assert f'id="candidate-{name}"' in panel, name
    # 처음에는 확인할 책도 등록할 책도 없다
    for name in ("candidate-lookup", "candidate-register", "candidate-file-submit"):
        assert re.search(r"\bdisabled\b", _tag(html, name)), name
    assert re.search(r"\bhidden\b", _tag(html, "candidate-clear"))
    collection = _block_of(html, "panel-collection")
    assert 'id="register-open"' in collection and 'id="register-dialog"' in collection


def test_registration_fields_and_reasons_match_server():
    """[web-ui] 도서 등록 탭 / 화면이 읽는 값: 읽고 보내는 필드는 스키마에 있고
    이유·출처·중단 사유마다 한국어 문구가 있다."""
    code = _admin_code("registration.js")
    read = set(re.findall(r"\bcandidate\.(\w+)", code))
    assert read and read <= set(CandidateRead.model_fields), read - set(CandidateRead.model_fields)
    found = set(re.findall(r"\bfound\.(\w+)", code))
    assert found and found <= set(FoundBookRead.model_fields)
    results = set(re.findall(r"\bresult\.(\w+)", code))
    assert results <= (
        set(CandidateFileResult.model_fields)
        | set(LookupResult.model_fields)
        | set(RegisterResult.model_fields)
    )
    pages = set(re.findall(r"\bpage\.(\w+)", code)) | {"counts"}
    assert pages <= set(CandidatePage.model_fields)
    assert {g.value for g in CandidateGroup} == set(CandidateCounts.model_fields)
    assert set(_js_table(code, "EMPTY")) == set(CandidateCounts.model_fields)

    sent = _object_keys(_function(code, "addOne"))
    assert sent == {"isbn", "title", "author", "publisher", "accession_number"}
    assert sent <= set(CandidateCreate.model_fields)
    fields = set(re.findall(r'^  \["(\w+)", "[^"]+", "(?:text|date|number)"\],$', code, re.M))
    assert fields | {"acquisition_type", "donor"} == set(CandidateUpdate.model_fields)

    assert set(_js_table(code, "REASON_LABELS")) == {reason.value for reason in Reason}
    # 창의 안내: 이유마다 할 일 문구가 있다(등록 후보 창의 자동 채움과 안내)
    assert set(_js_table(code, "REASON_TODOS")) == {reason.value for reason in Reason}
    assert set(_js_table(code, "SOURCE_LABELS")) == {source.value for source in ExternalSource}
    assert set(_js_table(code, "STOP_LABELS")) == {reason.value for reason in StopReason}


def test_registration_lookup_loop():
    """[web-ui] 도서 정보 확인 버튼 / 끝까지 이어 부르기: 남은 수 0·중단·처리 0이면 멈추고,
    겹쳐 부르지 않으며, 탭을 떠나거나 로그아웃하면 다음 요청이 없다."""
    code = _admin_code("registration.js")
    loop = _function(code, "lookUp")
    assert code.count("api.lookUpCandidates()") == 1
    assert loop.index("if (running ||") < loop.index("running = true;")
    assert loop.index("running = true;") < loop.index("await api.lookUpCandidates()")
    assert "while (!stopping)" in loop
    stopped = loop[loop.index("if (result.stopped_reason)") :]
    assert "break;" in stopped.split("\n        }")[0]
    assert "if (result.remaining === 0 || result.processed === 0) break;" in loop
    assert "running = false;" in loop[loop.index("finally") :]
    assert "ui.lookup.disabled = busy || counts.waiting === 0;" in code
    main = _admin_code("main.js")
    assert "tabs.registration.stop();" in main[main.index("function showTab()") :].split("\n}")[0]
    logout = main[main.index('$("logout")') :].split("\n});")[0]
    assert logout.index("tabs.registration.stop();") < logout.index("api.logout()")


def test_registration_dialog_is_text_only():
    """[web-ui] 등록 후보 창 / 창의 안전한 표시: 서버 값은 글자로만 넣고, 기증처 값은 읽지 않으며
    삭제는 확인 뒤에만 부른다."""
    code = _admin_code("registration.js")
    assert not re.search(r"innerHTML|insertAdjacentHTML", code)
    assert "candidate.donor" not in code and "candidate.has_donor" in code
    assert "if (donor.value.trim()) payload.donor = donor.value.trim();" in code
    remove = _function(code, "remove")
    assert remove.index("confirm(DELETE_CONFIRM)") < remove.index("api.deleteCandidate(")
    for text in ("이 책이에요", "입력한 정보로 등록할게요", "다시 확인", "저장", "삭제"):
        assert f'button("{text}"' in code, text


def test_registration_dialog_fills_found_values():
    """[web-ui] 등록 후보 창의 자동 채움과 안내 / 찾은 정보로 채우기

    빈 칸은 찾은 값이고, 바뀐 칸만 보내며, 정가는 구입가 칸에 채우지 않는다."""
    code = _admin_code("registration.js")
    fields = set(re.findall(r'^  \["(\w+)", "[^"]+", "(?:text|date|number)"\],$', code, re.M))
    renamed = _js_table(code, "FOUND_NAMES")
    own = {"accession_number", "call_number", "separate_mark", "shelf_location", "price"}
    assert {renamed.get(f, f) for f in fields - own} <= set(FoundBookRead.model_fields)
    assert 'field === "price") return null;' in _function(code, "foundValue")
    assert "candidate[field] ?? found" in _function(code, "shownValue")
    assert "if (value === shownValue(candidate, field)) continue;" in code
    assert "api.chooseCandidate(candidate.id, isbn, unsaved())" in _function(code, "choose")


def test_registration_register_confirms_once():
    """[web-ui] 등록 후보의 등록 버튼 / 확인 뒤에만 등록: 확인창 하나를 지난 뒤에만 부른다."""
    code = _admin_code("registration.js")
    register = _function(code, "register")
    assert code.count("api.registerCandidates()") == 1 and register.count("confirm(") == 1
    assert "confirm(`${total}권을 등록할까요?`)" in register
    assert register.index("confirm(") < register.index("api.registerCandidates()")
    assert "ui.register.disabled = busy || counts.ready === 0;" in code


def test_registration_clear_confirms_with_count():
    """[web-ui] 등록 후보 모두 삭제 / 확인 뒤에만 지움: 확인 문장에 권수가 있다."""
    code = _admin_code("registration.js")
    clear = _function(code, "clearAll")
    assert code.count("api.deleteCandidates()") == 1
    assert "confirm(`${total}권을 모두 삭제할까요? 도서 목록은 바뀌지 않아요.`)" in clear
    assert clear.index("confirm(") < clear.index("api.deleteCandidates()")


# 도서 목록 화면


def _function(code: str, name: str) -> str:
    """스크립트의 함수 하나(두 칸 들여쓴 블록)의 소스."""
    start = code.index(f"function {name}(")
    return code[start:].split("\n  }\n")[0]


def _object_keys(source: str) -> set[str]:
    """`payload = { a, b: c }`와 `payload.d = ...`로 만든 본문의 키."""
    keys: set[str] = set()
    for body in re.findall(r"payload = \{([^{}]*)\}", source):
        keys |= {part.split(":")[0].strip() for part in body.split(",") if part.strip()}
    keys |= set(re.findall(r"\bpayload\.(\w+) =", source))
    return keys


def test_collection_search_sends_only_query_and_page():
    """[web-ui] 도서 목록 찾기 / 찾기 요청: q, limit, offset만 보내고 status는 없다."""
    entry = _api_entries()["holdings"]
    assert "listQuery({ q, offset, limit })" in entry and "status" not in entry
    code = _admin_code("collection.js")
    assert "api.holdings(lastQuery, offset, PAGE)" in code


def test_collection_first_list_and_show_all():
    """[web-ui] 도서 목록 찾기 / 처음 목록과 전체 보기: 들어오면 목록을 읽고, [전체 보기]는
    찾은 동안에만 있으며 처음 목록으로 돌아간다."""
    code = _admin_code("collection.js")
    search = _function(code, "search")
    assert "ui.all.hidden = !text;" in search and "    load();" in search
    assert 'search("");' in code[code.index('ui.all.addEventListener("click"') :]
    assert "search(lastQuery);" in code[code.index("show() {") :]
    tag = re.search(r'<button\b[^>]*\bid="collection-all"[^>]*>', ADMIN_INDEX.read_text("utf-8"))
    assert tag and re.search(r"\bhidden\b", tag.group(0))


def test_collection_reads_only_holding_fields():
    """[web-ui] 도서 목록 찾기 / 읽는 필드: holding.·updated. 필드는 HoldingRead에 있다."""
    used = set(re.findall(r"\bholding\.(\w+)", _admin_code("collection.js")))
    assert used and used <= set(HoldingRead.model_fields), used - set(HoldingRead.model_fields)


def test_holding_info_fields_and_labels():
    """[web-ui] 도서 정보 창 / 읽는 필드와 이름: 기증처는 값을 글자로 넣지 않는다."""
    code = _admin_code("holding-info.js")
    used = set(re.findall(r"\bholding\.(\w+)", code))
    assert used and used <= set(HoldingRead.model_fields)
    used = set(re.findall(r"\bowned\.(\w+)", code))
    assert used and used <= set(LibraryBookRead.model_fields)
    assert {"cover_url", "cover_source"} <= set(LibraryBookRead.model_fields)  # cover()가 읽는다
    assert "audience" in AudienceRead.model_fields
    for table, values in (
        ("STATUS_LABELS", HoldingStatus),
        ("ACQUISITION_LABELS", AcquisitionType),
        ("SOURCE_NAMES", HoldingSource),
        ("AUDIENCE_LABELS", Audience),
    ):
        assert set(_js_table(code, table)) == {value.value for value in values}, table
    assert re.findall(r"holding\.donor[^,)]*", code) == ['holding.donor ? "저장돼 있어요" : null']
    row = _function(_admin_code("collection.js"), "holdingRow")
    assert 'if (!event.target.closest("select, button")) open();' in row


def test_collection_status_options_match_server():
    """[web-ui] 도서 목록의 상태 바꾸기와 반납 / 고를 수 있는 상태: 서버 상태에서 on_loan을 뺀
    넷이다."""
    block = _admin_code("collection.js")
    block = block[block.index("const STATUS_OPTIONS = {") :].split("};")[0]
    options = set(re.findall(r"(?m)^  (\w+):", block))
    assert options == {status.value for status in HoldingStatus} - {HoldingStatus.ON_LOAN.value}


def test_collection_confirms_only_withdraw_before_patch():
    """[web-ui] 도서 목록의 상태 바꾸기와 반납 / 제적만 한 번 더 묻기: 취소하면 요청하지 않는다."""
    change = _function(_admin_code("collection.js"), "changeStatus")
    assert change.count("confirm(") == 1
    ask = 'if (next === "withdrawn" && !confirm(WITHDRAW_CONFIRM)) {'
    assert change.index(ask) < change.index("api.updateHolding(")
    assert "return;" in change[change.index(ask) : change.index("api.updateHolding(")]
    returning = _function(_admin_code("collection.js"), "returnHolding")
    assert returning.index("confirm(RETURN_CONFIRM)") < returning.index("api.returnBook(")
    assert returning.index("api.returnBook(") < returning.index("api.holdingGet(")


def test_collection_register_checks_isbn_and_reuses_book():
    """[web-ui] 도서 등록 창 / 이미 있는 책, 사본 등록이 실패한 뒤 다시 누르기."""
    code = _admin_code("collection.js")
    register = _function(code, "register")
    find = register.index("await findByIsbn(isbn)")
    create = register.index("await createBook(")
    copy = register.index("api.createHolding(")
    assert find < create < copy
    assert "if (!owned && isbn) {" in register[:find]
    assert "if (!owned) {" in register[find:create]
    # 만든 책은 칸의 상태로 남아 다시 누르면 사본만 보낸다. 닫거나 새로 열 때만 버린다.
    assert "setBook(created);" in register[create:copy]
    assert "setBook(null);" in _function(code, "resetEntry")
    assert "api.libraryBooksByIsbn(isbn)" in _function(code, "findByIsbn")
    assert 'error.kind !== "conflict"' in _function(code, "createBook")


def test_collection_register_body_keys_exist_in_schemas():
    """[web-ui] 도서 등록 창 / 보내는 값: 키는 요청 스키마에 있다."""
    code = _admin_code("collection.js")
    book_keys = _object_keys(_function(code, "createBook"))
    assert book_keys == {"title", "author", "isbn"}
    assert book_keys <= set(LibraryBookCreate.model_fields)
    holding_keys = _object_keys(_function(code, "holdingBody"))
    holding_keys |= {"library_book_id"}
    assert "library_book_id: owned.id" in _function(code, "register")
    assert holding_keys == {
        "library_book_id",
        "accession_number",
        "acquisition_type",
        "call_number",
        "purchase_price",
        "donor",
    }
    assert holding_keys <= set(HoldingCreate.model_fields)


# 회원 화면


def test_member_screen_body_keys_exist_in_schemas():
    """[web-ui] 회원 화면 / 보내는 값: 등록은 MemberCreate, 고치기는 MemberUpdate의 키만."""
    code = _admin_code("members.js")
    created = _object_keys(_function(code, "create"))
    assert created == {"member_number", "name", "phone"}
    assert created <= set(MemberCreate.model_fields)
    updated = _object_keys(_function(code, "saveRow"))
    assert updated == {"name", "phone", "message_opt_out"} and updated <= set(
        MemberUpdate.model_fields
    )
    assert "api.updateMember(member.id, payload)" in code
    used = set(re.findall(r"\bmember\.(\w+)", code))
    assert used <= set(MemberListRead.model_fields)
    assert {"active_loans", "overdue_loans", "created_at"} <= used


def test_member_phone_is_required():
    """[web-ui] 회원 화면 / 번호는 필수."""
    code = _admin_code("members.js")
    create = _function(code, "create")
    guard = create.index("if (!name || !phone) {")
    assert guard < create.index("api.createMember(")
    save = _function(code, "saveRow")
    refuse = save.index("if (member.phone && !phone.value.trim()) {")
    assert refuse < save.index("api.updateMember(")
    assert "null" not in save


def test_member_create_without_number():
    """[web-ui] 회원 화면 / 회원번호를 비운 등록: 비우면 member_number를 보내지 않고, 성공 뒤
    찾기를 비우고 최근 등록 순으로 다시 읽으며 매긴 번호를 알린다."""
    code = _admin_code("members.js")
    create = _function(code, "create")
    assert "const payload = { name, phone };" in create
    assert "if (memberNumber) payload.member_number = memberNumber;" in create
    after = create[create.index("api.createMember(payload)") :]
    assert after.index('ui.q.value = "";') < after.index("reload();")
    assert after.index('ui.sort.value = "recent";') < after.index("reload();")
    assert "created.member_number" in after and "registered(" in after
    assert "const REGISTERED = (number) => `회원번호 ${number}로 등록했어요.`;" in code
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    assert 'placeholder="비우면 다음 번호"' in _tag(html, "member-number")


def test_member_sort_values():
    """[web-ui] 회원 화면 / 정렬 값: 보내는 정렬 값은 서버의 정렬 값이고 셋 모두 늘 고를 수 있다."""
    code = _admin_code("members.js")
    sorts = dict(re.findall(r'\["(\w+)", "([^"]+)"\]', code[code.index("const SORTS") :]))
    assert sorts == {"number": "회원번호 순", "recent": "최근 등록 순", "overdue": "연체 순"}
    assert set(sorts) == {str(value) for value in MemberSort}
    assert "...SORTS.map(([value, label])" in code and "SORTS.filter" not in code
    assert "api.members(query, offset, PAGE, ui.sort.value)" in code
    assert "listQuery({ q, offset, limit, sort })" in _api_entries()["members"]
    # 대출 중 열은 모든 기관에 있다
    assert 'const COLUMNS = ["회원번호", "이름", "휴대폰 번호", "대출 중", "등록일"];' in code
    assert "row.append(loanCell(member));" in code
    assert "internal" not in code
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    assert "<select" in _tag(html, "member-sort")


def test_member_toolbar_order():
    """[web-ui] 회원 화면 / 칸 머리 순서와 정렬 이름: 찾기 칸, [찾기], [회원 등록], 정렬 고르기."""
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    panel = _block_of(html, "panel-members")
    marks = ('id="member-q"', ">찾기<", 'id="member-open"', 'id="member-sort"')
    order = [panel.index(mark) for mark in marks]
    assert order == sorted(order), order
    assert "연체 먼저" not in _admin_code("members.js")


def test_member_rows_have_no_buttons():
    """[web-ui] 회원 화면 / 줄에는 버튼이 없음: [수정]·[삭제]는 회원 정보 창에만 있다.

    줄을 누르거나 Enter면 회원 정보 창을 그 줄에서 연다(닫으면 초점이 줄로 돌아간다).
    """
    code = _admin_code("members.js")
    row = _function(code, "viewRow")
    assert "button(" not in row and "cell-actions" not in row
    assert row.count("openInfo(member, row)") == 2
    assert "|| row);" in _function(code, "openInfo")  # 다시 그린 줄이 없으면 연 줄
    assert "activity-row" not in code and "editRow" not in code
    info = _function(code, "drawInfo")
    assert 'button("수정"' in info and 'button("삭제"' in info
    assert "ui.infoBody" in info
    # 회원 정보 창도 공통 도우미로 연다
    assert code.count("createDialog({") == 2
    main = _admin_code("main.js")
    members = main[main.index("members: createMembers({") :].split("}),")[0]
    assert 'infoDialog: $("member-info-dialog"),' in members


def test_member_info_edit_and_delete():
    """[web-ui] 회원 화면 / 겹친 번호: 회원 정보 창의 수정·삭제 실패는 창 안에 보인다.

    저장에 성공하면 창의 값과 목록을 다시 읽고, 삭제에 성공하면 창을 닫고 목록을 다시 읽는다.
    """
    code = _admin_code("members.js")
    save = _function(code, "saveRow")
    assert "ui.infoError" in save and "ui.error" not in save
    assert save.index("api.updateMember(") < save.index("reload()")
    assert "drawInfo(" in save[save.index("api.updateMember(") :]
    remove = _function(code, "remove")
    assert "ui.infoError" in remove
    after = remove[remove.index("api.deleteMember(") :]
    assert after.index("info.close()") < after.index("reload()")


def test_member_info_returns_focus_to_redrawn_row():
    """[web-ui] 작은 창의 공통 동작 / 초점과 Esc: 회원 정보 창을 닫으면 그 회원 줄로 초점.

    저장하면 표를 다시 그려 연 줄이 바뀌므로, 줄 요소 대신 그 회원 줄을 찾는 함수를 넘긴다.
    """
    dialog = _code(DIALOG_JS)
    close = _function(dialog, "close")
    assert 'typeof opener === "function"' in close
    code = _admin_code("members.js")
    assert "data-member-id" in _function(code, "viewRow")
    opened = _function(code, "openInfo")
    assert "info.open(() =>" in opened and "data-member-id" in opened


def test_member_activity_reads_schema_fields():
    """[web-ui] 회원 화면 / 회원 한 명 보기가 읽는 값: 지금 이용 응답 스키마의 필드만 읽는다."""
    code = _admin_code("members.js")
    assert code.count("api.memberActivity(member.id)") == 1
    assert _reads(code, "activity") == set(MemberActivity.model_fields)
    assert _reads(code, "loan") <= set(MemberActivityLoan.model_fields) and _reads(code, "loan")
    assert _reads(code, "request") <= set(MemberActivityRequest.model_fields)
    assert _reads(code, "request")
    assert "memberActivity" in _api_entries()
    # 대출 칸과 희망도서 칸을 늘 그린다, 빈 문구
    show = _function(code, "drawActivity")
    assert "internal" not in show and show.count("parts.push(") == 2
    assert '"대출 중인 책이 없어요."' in code and '"처리 전 희망도서가 없어요."' in code


# 휴대폰 번호의 하이픈

PHONE_JS = PUBLIC / "shared" / "phone.js"


@pytest.mark.skipif(shutil.which("node") is None, reason="node가 없으면 건너뜀")
@pytest.mark.parametrize(
    "path", sorted(PUBLIC.glob("*/*.js")), ids=lambda p: f"{p.parent.name}/{p.name}"
)
def test_scripts_parse(path: Path):
    """화면 스크립트는 문법 오류 없이 모듈로 읽힌다(소스 검사가 못 잡는 같은 이름 두 번 선언 등)."""
    done = subprocess.run(
        ["node", "--input-type=module", "--check"],
        input=path.read_text(encoding="utf-8"),
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="node가 없으면 건너뜀")
def test_phone_format_examples():
    """[web-ui] 휴대폰 번호의 하이픈 / 보이는 꼴."""
    inputs = ["01012345678", "0101234567", "021234567", "0212345678", "0311234567", "12"]
    script = (
        f'import {{ formatPhone }} from "{PHONE_JS.as_uri()}";'
        f"console.log(JSON.stringify({json.dumps(inputs)}.map(formatPhone)));"
    )
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True
    )
    assert json.loads(done.stdout) == [
        "010-1234-5678",
        "010-123-4567",
        "02-123-4567",
        "02-1234-5678",
        "031-123-4567",
        "12",
    ]


def test_phone_rule_lives_in_one_place():
    """[web-ui] 휴대폰 번호의 하이픈 / 한 곳의 규칙."""
    uses = {
        PUBLIC / "admin" / "members.js": ("formatPhone(member.phone)", "attachPhoneInput("),
        PUBLIC / "admin" / "overdue.js": ("formatPhone(notice.phone)",),
        PUBLIC / "librarian" / "actions.js": ("attachPhoneInput(ui.login.phone);",),
    }
    for path, calls in uses.items():
        code = _code(path)
        assert 'from "../shared/phone.js";' in code, path
        for call in calls:
            assert call in code, (path, call)
    # 번호 칸의 길이는 하이픈을 넣은 11자리다
    tag = re.search(r'<input\b[^>]*\bid="in-phone"[^>]*>', INDEX.read_text("utf-8")).group(0)
    assert 'maxlength="13"' in tag


def test_member_delete_confirms_first():
    """[web-ui] 회원 화면 / 삭제는 확인 뒤: 취소하면 요청하지 않는다."""
    remove = _function(_admin_code("members.js"), "remove")
    assert remove.index("if (!confirm(DELETE_CONFIRM)) return;") < remove.index("api.deleteMember(")
    assert _admin_code("members.js").count("api.deleteMember(") == 1


def test_member_inputs_disable_autocomplete():
    """[web-ui] 회원 화면 / 입력칸: 모두 autocomplete="off"다."""
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    panel = html[html.index('id="panel-members"') :].split("</section>")[0]
    inputs = re.findall(r"<input\b[^>]*>", panel)
    assert len(inputs) == 4
    assert all('autocomplete="off"' in tag for tag in inputs), inputs
    # 고치기 입력칸은 스크립트가 만든다
    assert 'autocomplete: "off"' in _function(_admin_code("members.js"), "textInput")


# 휴관일 화면


def test_closure_list_asks_one_year():
    """[web-ui] 휴관일 화면 / 읽는 기간: from과 to를 보내고 to는 from부터 365일 뒤다."""
    assert "listQuery({ from, to })" in _api_entries()["closures"]
    code = _admin_code("closures.js")
    assert "const DAYS = 365;" in code
    load = _function(code, "load")
    assert "const from = isoDate(today);" in load
    assert "today.getDate() + DAYS" in load
    assert "api.closures(from, to)" in load
    remove = _function(code, "removeClosure")
    assert remove.index("confirm(DELETE_CONFIRM)") < remove.index("api.deleteClosure(")
    used = set(re.findall(r"\bclosure\.(\w+)", code))
    assert used <= set(ClosureRead.model_fields)


def test_closure_reason_length_matches_schema():
    """[web-ui] 휴관일 화면 / 사유 길이: 입력칸의 최대 길이가 서버 상한과 같다."""
    limit = next(
        item.max_length
        for item in get_args(get_args(ClosureCreate.model_fields["reason"].annotation)[0])[1:]
        for item in getattr(item, "metadata", [item])
        if hasattr(item, "max_length")
    )
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    tag = re.search(r"<input\b[^>]*\bid=\"closure-reason\"[^>]*>", html).group(0)
    assert f'maxlength="{limit}"' in tag


# 도서관 안내 고치기·저장(add-admin-guide-ui)

GUIDE_JS = ADMIN / "guide.js"
CLASSIFY_JS = ADMIN / "classify.js"


def _max_length(field) -> int:
    """스키마 필드의 최대 길이. `X | None`의 Annotated 안쪽도 찾는다."""
    found = [m.max_length for m in field.metadata if hasattr(m, "max_length")]
    for arg in get_args(field.annotation):
        for item in get_args(arg)[1:]:
            found += [
                m.max_length for m in getattr(item, "metadata", []) if hasattr(m, "max_length")
            ]
    assert len(found) == 1, field
    return found[0]


def _js_int(code: str, name: str) -> int:
    match = re.search(rf"const {name} = (\d+);", code)
    assert match, name
    return int(match.group(1))


def test_guide_reads_schema_fields():
    """[web-ui] 도서관 안내 고치기 / 읽는 필드: 양식을 채울 때 읽는 필드가 모두 GuideRead에 있다."""
    code = _code(GUIDE_JS)
    assert "api.guide()" in code
    fill = _function(code, "fill")
    assert _reads(fill, "guide") == {
        "contact_phone",
        "loan_limit",
        "closed_on_public_holidays",
        "due_on_closed_day",
        "weekly_hours",
        "entries",
    }
    assert _reads(code, "guide") <= set(GuideRead.model_fields)
    assert _reads(code, "day") <= set(DayHours.model_fields) and _reads(code, "day")
    assert _reads(code, "span") <= set(Span.model_fields) and _reads(code, "span")
    assert _reads(code, "entry") <= set(EntryRead.model_fields) and _reads(code, "entry")
    # 시각은 HH:MM으로 채운다
    assert "value.slice(0, 5)" in code
    assert '"쉬는 날"' in code or "OFF_DAY" in code


def test_guide_limits_match_schema():
    """[web-ui] 도서관 안내 고치기 / 칸 상한: 연락처·제목·내용 길이와 하루 구간·항목 수가
    서버 스키마의 상한과 같다."""
    code = _code(GUIDE_JS)
    assert _js_int(code, "TITLE_MAX") == _max_length(EntryIn.model_fields["title"]) == 50
    assert _js_int(code, "BODY_MAX") == _max_length(EntryIn.model_fields["body"]) == 500
    assert _js_int(code, "MAX_SPANS_PER_DAY") == MAX_SPANS_PER_DAY == 4
    assert _js_int(code, "MAX_ENTRIES") == MAX_ENTRIES == 50
    assert "maxlength: String(TITLE_MAX)" in code and "maxlength: String(BODY_MAX)" in code
    assert ".parts.length >= MAX_SPANS_PER_DAY" in code
    assert ".length >= MAX_ENTRIES" in code
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    phone = _tag(html, "guide-phone")
    assert f'maxlength="{_max_length(GuideUpdate.model_fields["contact_phone"])}"' in phone
    assert 'maxlength="30"' in phone and "pattern=" in phone
    # 연락처 안내 문구
    block = _text_of(_block_of(html, "guide-form"))
    assert "기관 대표 번호만 넣어 주세요. 이용자 화면과 AI 사서의 답에 그대로 나와요." in block


def test_guide_body_keys():
    """[web-ui] 도서관 안내 저장 / 보내는 필드: 키가 모두 GuideUpdate의 필드이고 hours와 entries를
    늘 보낸다."""
    code = _code(GUIDE_JS)
    body = _function(code, "formBody")
    top = set(re.findall(r"(?m)^      (\w+):", body))
    assert top == set(GuideUpdate.model_fields), top ^ set(GuideUpdate.model_fields)
    inner = [
        {part.split(":")[0].strip() for part in obj.split(",") if part.strip()}
        for obj in re.findall(r"\(\{([^{}]*)\}\)", body)
    ]
    assert set(SpanIn.model_fields) in inner and set(EntryIn.model_fields) in inner
    # 비운 연락처·권수는 값 없음
    assert body.count(": null") >= 2 or body.count("null,") >= 2
    # 부분 본문을 만들지 않는다: 보내는 곳은 한 곳이고 만든 본문을 그대로 보낸다
    assert code.count("api.updateGuide(") == 1
    assert "api.updateGuide(body)" in _function(code, "save")
    assert "delete body" not in code
    assert "updateGuide" in _api_entries()


def test_guide_checks_before_send():
    """[web-ui] 도서관 안내 저장 / 화면이 막는 입력: 세 확인이 보내기 전에 있고 걸리면
    보내지 않는다."""
    code = _code(GUIDE_JS)
    messages = {
        "ORDER_ERROR": "여는 시각이 닫는 시각보다 앞이어야 해요.",
        "OVERLAP_ERROR": "같은 요일의 운영 시간이 겹쳐요.",
        "ENTRY_ERROR": "이용 안내의 제목과 내용을 채워 주세요.",
    }
    check = _function(code, "check")
    for name, text in messages.items():
        assert f'const {name} = "{text}";' in code, name
        assert name in check, name
    save = _function(code, "save")
    assert save.index("check(body)") < save.index("api.updateGuide(body)")
    assert "return;" in save[save.index("check(body)") : save.index("api.updateGuide(body)")]
    # 저장 중 끄기, 성공 문구와 다시 채우기, 실패 문구
    assert save.index("ui.submit.disabled = true;") < save.index("api.updateGuide(body)")
    assert 'const SAVED = "저장했어요.";' in code
    after = save[save.index("api.updateGuide(body)") :]
    assert after.index("fill(") < after.index("SAVED")
    assert "error.detail || GENERIC_ERROR" in code


def test_guide_save_waits_for_load():
    """[web-ui] 도서관 안내 저장 / 보내는 필드: 안내를 읽어 채우기 전에는 [저장]이 꺼져 있다
    (빈 양식이 안내를 지우지 않게)."""
    code = _code(GUIDE_JS)
    load = _function(code, "load")
    assert load.index("ui.submit.disabled = true;") < load.index("api.guide()")
    assert load.index("fill(") < load.index("ui.submit.disabled = false;")
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    assert re.search(r"\bdisabled\b", _tag(html, "guide-submit"))


def test_guide_loan_days_reads():
    """[web-ui] 도서관 안내의 대출 기간 / 읽는 값: 기관 정보에서 default_loan_days만 읽고,
    안내와 기관 정보를 모두 읽은 뒤 [저장]을 켠다."""
    code = _code(GUIDE_JS)
    assert _reads(code, "library") == {"default_loan_days"}
    assert "default_loan_days" in LibraryRead.model_fields
    load = _function(code, "load")
    assert "Promise.all([api.guide(), api.library()])" in load
    assert load.index("Promise.all(") < load.index("ui.submit.disabled = false;")
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    tag = _tag(html, "guide-loan-days")
    assert 'type="number"' in tag and 'min="1"' in tag and 'step="1"' in tag
    assert "대출 기간(일)" in _text_of(_block_of(html, "guide-form"))
    assert 'loanDays: $("guide-loan-days"),' in _admin_code("main.js")


def test_guide_loan_days_send_order():
    """[web-ui] 도서관 안내의 대출 기간 / 보내는 값과 순서: PATCH 본문 키는 default_loan_days
    하나이고 안내 저장 뒤, 읽은 값과 다를 때만 보낸다. 안내가 실패하면 보내지 않는다."""
    code = _code(GUIDE_JS)
    save = _function(code, "save")
    assert code.count("api.updateLibrary(") == 1
    assert "api.updateLibrary({ default_loan_days: loanDays })" in save
    assert {"default_loan_days"} <= set(LibraryUpdate.model_fields)
    guide_at = save.index("api.updateGuide(body)")
    changed = save.index("if (loanDays !== savedLoanDays)")
    assert guide_at < changed < save.index("api.updateLibrary(")
    # 안내 실패는 catch에서 끝난다(대출 기간 요청 앞에서 return)
    guide_try = save[guide_at : save.index("api.updateLibrary(")]
    assert "catch (error)" in guide_try and "return;" in guide_try
    assert 'const GUIDE_ONLY_SAVED = "안내는 저장했어요.";' in code
    failed = "대출 기간은 저장하지 못했어요. 잠시 뒤 다시 해 주세요."
    assert f'const LOAN_DAYS_FAILED = "{failed}";' in code
    after = save[save.index("api.updateLibrary(") :]
    assert "GUIDE_ONLY_SAVED" in after and "LOAN_DAYS_FAILED" in after


def test_guide_loan_days_checked_before_send():
    """[web-ui] 도서관 안내의 대출 기간 / 화면이 막는 값: 1 이상의 정수가 아니면 안내와 대출
    기간 모두 보내지 않는다."""
    code = _code(GUIDE_JS)
    assert 'const LOAN_DAYS_ERROR = "대출 기간은 1 이상의 날수로 넣어 주세요.";' in code
    save = _function(code, "save")
    check = save.index("LOAN_DAYS_ERROR")
    assert check < save.index("api.updateGuide(body)")
    assert "return;" in save[check : save.index("api.updateGuide(body)")]
    assert "Number.isInteger(loanDays) && loanDays >= 1" in code


def test_guide_panel_has_form_then_closures():
    """[web-ui] 휴관일 화면 / 안내 양식과 따로: [도서관 안내] 탭의 위 칸은 안내 양식, 아래 칸은
    임시 휴관일이고 휴관일 칸은 안내 양식 밖의 다른 폼이다."""
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    panel = _block_of(html, "panel-guide")
    assert 'data-panel="guide"' in panel
    form = _block_of(html, "guide-form")
    assert panel.index(form) < panel.index('id="closure-form"')
    assert 'id="closure-form"' not in form
    main = _admin_code("main.js")
    tabs = main[main.index("const tabs = {") :].split("\n};")[0]
    guide = tabs[tabs.index("guide:") :]
    assert "guideForm.show();" in guide and "closures.show();" in guide


# 연체 안내 양식(simplify-overdue-notice-template)

OVERDUE_TEMPLATE_JS = ADMIN / "overdue-template.js"


def test_overdue_template_reads_and_limit():
    """[web-ui] 연체 안내 양식 칸 / 읽는 필드와 상한: 읽는 필드는 body, is_default뿐이고
    입력칸 최대 길이 300이 서버 상한과 같다."""
    code = _code(OVERDUE_TEMPLATE_JS)
    assert _reads(code, "template") == {"body", "is_default"}
    assert {"body", "is_default"} <= set(TemplateRead.model_fields)
    assert "api.overdueTemplate()" in code
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    tag = _tag(html, "overdue-template-body")
    assert tag.startswith("<textarea") and f'maxlength="{BODY_LIMIT}"' in tag
    assert BODY_LIMIT == 300 and _js_int(code, "BODY_MAX") == BODY_LIMIT
    assert "/${BODY_MAX}`" in code  # 글자 수 n/300


def test_overdue_template_box_in_guide_panel():
    """[web-ui] 연체 안내 양식 칸: [도서관 안내] 맨 아래(임시 휴관일 아래)에 따로 있는 칸이고
    자리표시 안내, 기본 양식 표시, 두 버튼이 있다. [도서관 안내]에 들어올 때마다 읽는다."""
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    panel = _block_of(html, "panel-guide")
    box = _block_of(html, "overdue-template")
    assert panel.index('id="closure-table"') < panel.index(box)
    assert not re.search(r"\bhidden\b", _tag(html, "overdue-template"))
    assert re.search(r"<h2>연체 안내 양식\b", box) and "guide-form" not in box
    for word in ("{이름}", "{서명}", "{반납예정일}", "{연체일수}", "{도서관}"):
        assert word in box, word
    assert "기본 양식 사용 중" in box
    assert re.search(r"<button\b[^>]*>\s*기본 양식으로\s*<", box)
    assert re.search(r"<button\b[^>]*>\s*저장\s*<", box)
    assert 'class="primary"' in _tag(html, "overdue-template-submit")
    main = _admin_code("main.js")
    tabs = main[main.index("const tabs = {") :].split("\n};")[0]
    guide = tabs[tabs.index("guide:") :]
    assert "      overdueTemplate.show();" in guide and "if (" not in guide
    assert 'import { createOverdueTemplate } from "./overdue-template.js";' in main


def test_overdue_template_api_calls():
    """[web-ui] 연체 안내 양식 저장과 되돌리기: 읽기 GET, 저장 PUT {body}, 되돌리기 DELETE."""
    entries = _api_entries()
    assert _entry_calls(entries["overdueTemplate"]) == {("/overdue-notice-template", "GET")}
    assert _entry_calls(entries["saveOverdueTemplate"]) == {("/overdue-notice-template", "PUT")}
    assert "body: { body }" in entries["saveOverdueTemplate"]
    assert _entry_calls(entries["resetOverdueTemplate"]) == {("/overdue-notice-template", "DELETE")}


def test_overdue_template_save_checks_before_send():
    """[web-ui] 연체 안내 양식 저장과 되돌리기 / 빈 양식: 빈 입력 확인이 보내기 전에 있고, 저장
    중에는 버튼이 꺼지며, 성공하면 응답으로 다시 채우고 "저장했어요."를 보인다."""
    code = _code(OVERDUE_TEMPLATE_JS)
    assert 'const EMPTY_ERROR = "연체 안내 양식을 적어 주세요.";' in code
    save = _function(code, "save")
    send = save.index("api.saveOverdueTemplate(")
    assert save.index("EMPTY_ERROR") < send
    assert "return;" in save[save.index("EMPTY_ERROR") : send]
    assert save.index("ui.submit.disabled = true;") < send
    assert 'const SAVED = "저장했어요.";' in code
    after = save[send:]
    assert after.index("fill(") < after.index("SAVED")
    assert "error.detail || GENERIC_ERROR" in code


def test_overdue_template_reset_confirm():
    """[web-ui] 연체 안내 양식 저장과 되돌리기 / 기본 양식으로 되돌리기: 확인 한 번 뒤 DELETE를
    보내고 다시 읽는다. 기본 양식을 쓰는 동안 [기본 양식으로]는 꺼진다."""
    code = _code(OVERDUE_TEMPLATE_JS)
    reset = _function(code, "reset")
    confirm = reset.index("confirm(RESET_CONFIRM)")
    assert confirm < reset.index("api.resetOverdueTemplate()") < reset.index("load()")
    text = re.search(r'const RESET_CONFIRM =\s*"([^"]+)"', code).group(1)
    assert text.startswith("기본 양식으로 되돌릴까요?"), text
    assert "ui.reset.disabled = template.is_default;" in code


def test_classify_button_in_collection():
    """[web-ui] 도서 분류 / 버튼이 있는 곳: [도서 분류]는 [책 목록] 칸에 하나만 있다.

    다른 탭과 창에는 없다.
    """
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    assert len(re.findall(r">\s*도서 분류\s*</button>", html)) == 1
    block = _block_of(html, "panel-collection")
    head = block.split("<dialog")[0]  # 창 밖, 칸 머리
    assert len(re.findall(r">\s*도서 분류\s*</button>", head)) == 1
    assert (
        "서지 정보를 채운 뒤 눌러 주세요. 어린이 도서 같은 이용 대상을 다시 나누고, "
        "직접 정한 것은 바뀌지 않아요." in _text_of(head)
    )
    assert "classify-imports" not in html
    main = _admin_code("main.js")
    assert main.count("attachClassify({") == 1
    call = main[main.index("attachClassify({") :].split("});")[0]
    assert 'button: $("classify-collection"),' in call


def test_classify_calls_refresh_and_reads_updated():
    """[web-ui] 도서 분류 / 부르는 경로와 읽는 값: POST /children/refresh를 부르고 updated만
    읽는다."""
    entry = _api_entries()["refreshChildren"]
    assert _entry_calls(entry) == {("/children/refresh", "POST")}
    code = _code(CLASSIFY_JS)
    assert "api.refreshChildren()" in code
    assert _reads(code, "refreshed") == {"updated"} <= set(RefreshResult.model_fields)
    assert "의 분류가 바뀌었어요." in code and '"바뀐 책이 없어요."' in code
    assert "confirm(" not in code
    # 누르는 동안 끄고, 실패는 서버 문구 또는 일반 실패 문구
    assert code.index("ui.button.disabled = true;") < code.index("api.refreshChildren()")
    assert "ui.button.disabled = false;" in code
    assert "error.detail || GENERIC_ERROR" in code


# 화면의 시각 체계(polish-ui-look)

SHARED = PUBLIC / "shared"
BASE_CSS = SHARED / "base.css"
LOGO = SHARED / "logo.svg"
SCREEN_CSS = sorted(p for p in PUBLIC.rglob("*.css") if p != BASE_CSS)


def _css(path: Path) -> str:
    """주석을 뺀 CSS."""
    return re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)


def _css_rules(path: Path) -> list[tuple[str, str]]:
    """(선택자, 선언) 목록. @media 안의 규칙도 안쪽 규칙 하나씩 나온다."""
    return [
        (sel.strip(), body)
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", _css(path))
        if not sel.strip().startswith("@")
    ]


def _css_block(text: str, head: str) -> str:
    """`head {` 로 시작하는 블록의 안쪽(중괄호 짝을 센다)."""
    start = text.index("{", text.index(head)) + 1
    depth = 1
    for i in range(start, len(text)):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        if depth == 0:
            return text[start:i]
    raise AssertionError(f"닫히지 않은 블록: {head}")


def _tag(html: str, element_id: str) -> str:
    match = re.search(rf"<\w+\b[^>]*\bid=\"{element_id}\"[^>]*>", html)
    assert match, element_id
    return match.group(0)


def _classes(tag: str) -> set[str]:
    match = re.search(r'\bclass="([^"]*)"', tag)
    return set(match.group(1).split()) if match else set()


@pytest.mark.parametrize("index", SCREEN_INDEXES, ids=lambda p: p.parent.name)
def test_logo_on_three_screens(index: Path):
    """[web-ui] 화면의 표시와 기관 이름 / 세 화면의 표시: 같은 표시 그림과 "AI 사서" 글자가 있다."""
    html = index.read_text(encoding="utf-8")
    body = html[html.index("<body") :]
    images = re.findall(r"<img\b[^>]*\bsrc=\"([^\"]+)\"", body)
    assert any(_reference(index, src) == LOGO for src in images), index
    assert "AI 사서" in re.sub(r"<title>.*?</title>", "", body), index


async def test_logo_file_is_served(client: AsyncClient):
    """[web-ui] 화면의 표시와 기관 이름 / 표시 파일: 토큰 없이 200이고 SVG다."""
    response = await client.get("/ui/shared/logo.svg")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in response.text


def test_library_name_is_text_only():
    """[web-ui] 화면의 표시와 기관 이름 / 기관 이름은 글자로만: 내 정보의 이름을 textContent로."""
    code = _code(LIBRARIAN_MAIN)
    # 이름은 이미 부르는 역할 확인(/auth/me) 결과에서 온다. 새 호출은 "화면이 부르는 경로"가 본다.
    assert 'const me = await requireRole("kiosk");' in code
    assert "me.library_name" in code
    for line in code.splitlines():
        if "library_name" in line or "libraryName" in line:
            assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML", line), line
    assert re.search(r"\.textContent = libraryName;", code)
    # 위 띠와 시작 화면 두 곳에 넣고, 이름이 비면 숨겨 "AI 사서"만 보인다
    html = INDEX.read_text(encoding="utf-8")
    for element_id in ("org-name", "start-org"):
        _tag(html, element_id)
        assert f'"{element_id}"' in code, element_id
    assert re.search(r"\.hidden = !libraryName;", code)


@pytest.mark.parametrize("index", SCREEN_INDEXES, ids=lambda p: p.parent.name)
def test_icon_link(index: Path):
    """[web-ui] 탭 아이콘 / 아이콘 링크: <head>에 rel="icon" 링크가 표시 그림을 가리킨다."""
    html = index.read_text(encoding="utf-8")
    head = html[: html.index("</head>")]
    links = [t for t in re.findall(r"<link\b[^>]*>", head) if re.search(r'\brel="icon"', t)]
    assert len(links) == 1, index
    href = re.search(r'\bhref="([^"]+)"', links[0]).group(1)
    assert _reference(index, href) == LOGO
    assert 'type="image/svg+xml"' in links[0]


def _style_addresses(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    found = re.findall(r"""\b(?:src|href)=["']([^"']+)["']""", text)
    found += re.findall(r"""url\(\s*["']?([^"')]+)""", text)
    found += re.findall(r"""@import\s+(?:url\()?\s*["']?([^"');\s]+)""", text)
    return found


def test_no_external_addresses():
    """[web-ui] 외부 요청 없는 글꼴과 스타일 / 외부 주소 없음: HTML·CSS에 외부 주소가 없다."""
    files = [*SCREEN_INDEXES, BASE_CSS, *SCREEN_CSS]
    assert len(files) >= 7
    for path in files:
        for address in _style_addresses(path):
            assert not re.match(r"(?i)(https?:)?//", address), (path, address)


async def test_font_files_are_served(client: AsyncClient):
    """[web-ui] 외부 요청 없는 글꼴과 스타일 / 글꼴 파일: 공통 CSS의 글꼴과 라이선스가 200이다."""
    css = _css(BASE_CSS)
    face = _css_block(css, "@font-face")
    assert re.search(r'font-family:\s*"Pretendard"', face)
    assert "font-display: swap" in face
    urls = re.findall(r"""url\(\s*["']?([^"')]+)""", face)
    assert urls
    for ref in urls:
        assert ref.startswith("./"), ref  # 상대 경로
        path = (BASE_CSS.parent / ref).resolve()
        assert path.exists(), path
        url = "/ui/" + path.relative_to(PUBLIC).as_posix()
        assert (await client.get(url)).status_code == 200, url
    license_file = SHARED / "fonts" / "OFL.txt"
    assert (await client.get("/ui/shared/fonts/OFL.txt")).status_code == 200
    assert "SIL Open Font License" in license_file.read_text(encoding="utf-8")
    # 글꼴 목록은 Pretendard 다음에 PC 기본 글꼴로 내려간다
    assert re.search(r'--font:\s*"Pretendard",[^;]*"Malgun Gothic"', css)


COLOR_LITERAL = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?)\(")


def test_no_color_literals_outside_base():
    """[web-ui] 색은 공통 토큰으로 / 색 직접 값 없음: 공통 CSS 밖에 #색·rgb(·hsl(이 없다."""
    assert {p.name for p in SCREEN_CSS} >= {"login.css", "librarian.css", "admin.css"}
    for path in SCREEN_CSS:
        values = re.findall(r":\s*([^;{}]+)[;}]", _css(path))
        for value in values:
            assert not COLOR_LITERAL.search(value), (path.name, value.strip())
    # 옛 토큰 이름은 남지 않는다(별칭 없음)
    for path in [BASE_CSS, *SCREEN_CSS]:
        assert not re.search(r"var\(--(surface|text|warn|radius)\)", _css(path)), path.name


TOP_BUTTON_KINDS = {
    "open-login": "primary",
    "open-loan": "secondary",
    "open-request": "secondary",
    "basket-toggle": "secondary",
    "new-chat": "quiet",
    "member-logout": "quiet",
    "staff-login": "quiet",
}


def _button_kind(classes: set[str]) -> str:
    assert "btn" in classes, classes
    assert not {"btn-primary", "btn-quiet"} <= classes, classes
    if "btn-primary" in classes:
        return "primary"
    return "quiet" if "btn-quiet" in classes else "secondary"


def test_top_bar_button_kinds():
    """[web-ui] 이용자 화면 위 띠의 버튼 위계 / 버튼 종류: [회원 로그인]만 주 버튼이다."""
    html = INDEX.read_text(encoding="utf-8")
    top = html[html.index('<header class="top"') : html.index("</header>")]
    buttons = re.findall(r"<(?:button|a)\b[^>]*>", top)
    found = {}
    for tag in buttons:
        element_id = re.search(r'\bid="([^"]+)"', tag).group(1)
        found[element_id] = _button_kind(_classes(tag))
    assert found == TOP_BUTTON_KINDS


def test_top_bar_buttons_easy_to_press():
    """[web-ui] 이용자 화면 위 띠의 버튼 위계 / 누르기 쉬운 크기: 위 띠 버튼 최소 높이 56px 이상."""
    heights = []
    for path in (BASE_CSS, PUBLIC / "librarian" / "librarian.css"):
        for selector, body in _css_rules(path):
            if not re.search(r"\.(app|top|top-actions)\s+\.btn\b(?![-\w])", selector):
                continue
            match = re.search(r"min-height:\s*(\d+)px", body)
            if match:
                heights.append(int(match.group(1)))
    assert heights and min(heights) >= 56, heights


def test_reduced_motion_rule():
    """[web-ui] 움직임 줄이기 / 움직임 줄이기 규칙: 공통 CSS가 transition과 animation을 끈다."""
    css = _css(BASE_CSS)
    block = _css_block(css, "@media (prefers-reduced-motion: reduce)")
    assert re.search(r"transition(?:-duration)?:\s*(?:none|0m?s)\s*!important", block)
    assert re.search(r"animation(?:-duration)?:\s*(?:none|0m?s)\s*!important", block)
    # 움직임은 누름(100ms)과 칸(200ms) 토큰만 쓴다
    assert re.search(r"--t-press:\s*100ms", css) and re.search(r"--t-panel:\s*200ms", css)
    # 기다림 표시의 점 세 개(.dots)만 따로 시간을 쓴다(움직임이 있는 곳 검사가 본다)
    for path in [BASE_CSS, *SCREEN_CSS]:
        for selector, body in _css_rules(path):
            if _is_dots_rule(selector):
                continue
            for duration in re.findall(r"\b\d+(?:\.\d+)?m?s\b", body):
                assert duration in {"100ms", "200ms", "0s", "0ms"}, (path.name, selector, duration)


# 이용자 화면 배치(polish-librarian-layout)

LIBRARIAN = PUBLIC / "librarian"
LIBRARIAN_CSS = LIBRARIAN / "librarian.css"
ACTIONS_JS = LIBRARIAN / "actions.js"
LOAN_DESK_JS = LIBRARIAN / "loan-desk.js"
BASKET_JS = LIBRARIAN / "basket.js"
CARD_JS = SHARED / "card.js"


def _is_dots_rule(selector: str) -> bool:
    """기다림 표시의 점 세 개 규칙. 움직임은 여기에만 있다."""
    return all(re.search(r"\.dots\b", part) for part in selector.split(","))


def _block_of(html: str, element_id: str) -> str:
    """id가 붙은 요소의 여는 태그부터 짝이 맞는 닫는 태그까지."""
    start = html.index(_tag(html, element_id))
    name = re.match(r"<(\w+)", html[start:]).group(1)
    depth = 0
    for match in re.finditer(rf"<(/?){name}\b[^>]*>", html[start:]):
        depth += -1 if match.group(1) else 1
        if depth == 0:
            return html[start : start + match.end()]
    raise AssertionError(f"닫히지 않은 요소: {element_id}")


def _text_of(fragment: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fragment)).strip()


def _media_blocks(css: str, head: str) -> list[str]:
    """`@media`로 시작하는 블록 가운데 머리(괄호 안 조건)가 head와 같은 것들의 안쪽."""
    blocks = []
    for match in re.finditer(r"@media([^{]+)\{", css):
        if re.sub(r"\s+", " ", match.group(1)).strip() == head:
            blocks.append(_css_block(css[match.start() :], "@media"))
    return blocks


START_CARDS = {
    "책 찾기": "책 제목이나 저자로 있는 곳을 찾아요",
    "추천 받기": "읽고 싶은 것을 말하면 AI 사서가 골라 드려요",
    "빌리기·반납": "휴대폰 번호로 로그인하고 빌려요",
}


def test_start_screen_cards():
    """[web-ui] 시작 화면 카드 셋 / 카드 셋: 책 찾기·추천 받기·빌리기·반납이 숨김 없이 있고
    희망도서 신청 카드가 없으며, 안에 버튼·링크가 없다."""
    html = INDEX.read_text(encoding="utf-8")
    start = _block_of(html, "start-screen")
    inner = start[start.index(">") + 1 :]
    assert not re.search(r"<(?:button|a)\b", inner)
    text = _text_of(start)
    for title, line in START_CARDS.items():
        assert title in text and line in text, title
    assert text.index("책 찾기") < text.index("추천 받기") < text.index("빌리기·반납")
    assert "희망도서 신청" not in text
    cards = re.findall(r'<span\b[^>]*\bclass="start-card"[^>]*>', start)
    assert len(cards) == 3 and not [c for c in cards if re.search(r"\bhidden\b", c)]
    assert 'id="start-loan"' not in html and 'id="start-request"' not in html


def test_third_start_card_follows_loan_mode():
    """[web-ui] 시작 화면 카드 셋 / 카드를 바꾸는 곳 없음: 시작 화면 카드를 숨기거나 바꾸는 곳이
    없다."""
    for path in sorted((PUBLIC / "librarian").glob("*.js")):
        code = _code(path)
        assert not re.search(r"start(?:Loan|Request)\b|setStartCard|start-card", code), path
    code = _code(LIBRARIAN_MAIN)
    guide = code[code.index("async function loadGuide(") :].split("\n}\n")[0]
    assert "internal" not in guide


def _example_questions() -> list[str]:
    code = _code(CHAT_JS)
    block = re.search(r"export const EXAMPLE_QUESTIONS = \[(.*?)\];", code, re.S)
    assert block
    return re.findall(r'"([^"]+)"', block.group(1))


def test_example_questions_count_and_text():
    """[web-ui] 빈 대화의 예시 질문 / 버튼 수와 문구: 3~4개, 해요체, 마침표 없음."""
    questions = _example_questions()
    assert 3 <= len(questions) <= 4, questions
    for text in questions:
        assert not re.search(r"니다(?=[.?\s]|$)", text), text
        assert not text.endswith("."), text
        assert "AI 사서" in text or "사서" not in text, text


def test_example_question_goes_straight_to_chat():
    """[web-ui] 빈 대화의 예시 질문 / 바로 대화로: sendText만 부르고 찾기를 거치지 않는다."""
    code = _code(LIBRARIAN_MAIN)
    assert "EXAMPLE_QUESTIONS" in code
    loop = code[code.index("for (const text of EXAMPLE_QUESTIONS)") :].split("\n}\n")[0]
    assert "chat.sendText(text)" in loop
    assert "submitText" not in loop and "api.search" not in loop and "showSearch" not in loop
    # 답을 받는 중이거나 찾는 중이면 보내지 않는다
    assert loop.index("chat.busy || chat.searching") < loop.index("chat.sendText(text)")
    assert 'className = "btn"' in loop  # 보조 버튼. 빈 대화의 채운 버튼은 [보내기] 하나다


def test_picks_read_published_curation_fields():
    """[web-ui] 빈 대화의 이달의 추천 / 읽는 필드: PublishedCuration 필드만, 같은 책 카드."""
    from app.library.schemas.curation import PublishedCuration

    assert "publishedCurations: () =>" in API_JS.read_text(encoding="utf-8")
    read: set[str] = set()
    for path in sorted(LIBRARIAN.glob("*.js")):
        read |= set(re.findall(r"\bcuration\.(\w+)", _code(path)))
    assert {"title", "books"} <= read
    assert read <= set(PublishedCuration.model_fields), read - set(PublishedCuration.model_fields)
    chat = _code(CHAT_JS)
    picks = chat[chat.index("function showPicks(curation)") :].split("\n  }\n")[0]
    assert 'cards(books, "recommend")' in picks  # 대화의 추천 카드와 같은 카드
    assert "slice(0, PICKS_COUNT)" in picks
    assert re.search(r"const PICKS_COUNT = 3;", chat)
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML", picks)


def test_picks_hidden_without_curation():
    """[web-ui] 빈 대화의 이달의 추천 / 게시본이 없음: 줄을 제목째 숨기고 실패 문구가 없다."""
    html = INDEX.read_text(encoding="utf-8")
    picks = _tag(html, "picks")
    assert re.search(r"\bhidden\b", picks)
    assert "이달의 추천" in _text_of(_block_of(html, "picks"))
    assert "picks" in _text_of(_block_of(html, "empty")) or 'id="picks"' in _block_of(html, "empty")
    chat = _code(CHAT_JS)
    picks_js = chat[chat.index("function showPicks(curation)") :].split("\n  }\n")[0]
    assert "ui.picks.hidden = true;" in picks_js and "books.length === 0" in picks_js
    main = _code(LIBRARIAN_MAIN)
    load = main[main.index("async function loadPicks()") :].split("\n}\n")[0]
    assert "api.publishedCurations()" in load
    caught = load.split("} catch (error) {")[1]
    assert "chat.showPicks(null);" in caught
    assert "onUnauthorized()" in caught
    assert not re.search(r"showNotice|GENERIC_ERROR|textContent", caught)
    # 도서관 안내를 부르는 세 곳(처음, resetAll, resetChat)에서 함께 부른다
    assert main.count("loadGuide();") == 3 and main.count("loadPicks();") == 3


def test_empty_state_toggled_in_two_places():
    """[web-ui] 빈 대화와 대화 중의 배치 / 시작 거리는 한 곳에서 숨김: add 숨김, reset 보임."""
    chat = _code(CHAT_JS)
    assert len(re.findall(r"ui\.emptyState\.hidden\s*=", chat)) == 2
    assert len(re.findall(r"is-empty", chat)) == 2
    add = chat[chat.index("function add(node)") :].split("\n  }\n")[0]
    assert "ui.emptyState.hidden = true;" in add
    assert 'ui.column.classList.remove("is-empty");' in add
    reset = chat[chat.index("function reset()") :].split("\n  }\n")[0]
    assert "ui.emptyState.hidden = false;" in reset
    assert 'ui.column.classList.add("is-empty");' in reset
    # 처음 그린 화면은 빈 대화 상태다
    html = INDEX.read_text(encoding="utf-8")
    column = re.search(r'<section\b[^>]*\bclass="chat-col[^"]*"', html)
    assert column and "is-empty" in column.group(0)
    # 빈 대화에서 입력칸은 제목 아래, 자동완성은 아래로 펼친다
    css = _css(LIBRARIAN_CSS)
    assert re.search(r"\.chat-col\.is-empty\s+\.composer\s*\{[^}]*\border:", css)
    assert re.search(r"\.is-empty\s+\.suggest\s*\{[^}]*top:\s*100%", css)


def test_chat_column_one_width():
    """[web-ui] 가운데 대화 칸 / 한 폭 값: 세 칸 배치 밖은 모두 --chat-w(720px).

    폭 값은 공통 CSS에 하나뿐이고(polish-ui-dialogs) 다른 영역에는 고정 최대 폭이 없다.
    """
    assert len(re.findall(r"--chat-w:\s*720px", _css(BASE_CSS))) == 1
    for path in SCREEN_CSS:
        assert "--chat-w:" not in _css(path), path.name
    widths = []
    for selector, body in _css_rules(LIBRARIAN_CSS):
        for value in re.findall(r"max-width:\s*([^;]+)", body):
            widths.append((selector, value.strip()))
    chat = [(s, v) for s, v in widths if v == "var(--chat-w)"]
    assert sorted(s for s, _ in chat) == [".bubble", ".composer"], chat
    wide = [(s, v) for s, v in widths if v == "var(--composer-w)"]
    assert [s for s, _ in wide] == [".composer"], wide
    # 글 폭은 대화 칸의 안쪽 여백 값 하나가 --chat-w로 정한다(polish-screens-feedback)
    chat_rule = next(body for s, body in _css_rules(LIBRARIAN_CSS) if s == ".chat-col")
    inset = re.search(r"--chat-inset:\s*([^;]+);", chat_rule).group(1)
    assert "var(--chat-w)" in inset and "100%" in inset
    # 알림·시작 거리·대화 줄에는 따로 고정 최대 폭이 없다
    region = re.compile(r"\.(notice|empty|thread)\b")
    for selector, value in widths:
        if region.search(selector):
            assert value in {"100%", "none"}, (selector, value)
    assert "760px" not in _css(LIBRARIAN_CSS) and "800px" not in _css(LIBRARIAN_CSS)


def test_wide_screen_chat_fills_middle():
    """[web-ui] 가운데 대화 칸 / 세 칸 배치의 넓은 대화 칸: 글 폭을 풀어 양옆 여백만 둔다.

    말풍선은 어느 배치에서나 --chat-w이고, 입력칸 줄은 세 칸 배치에서만 --composer-w(960px)다.
    """
    css = _css(LIBRARIAN_CSS)
    wide = _media_blocks(css, "(min-width: 1440px) and (orientation: landscape)")[0]
    assert re.search(r"\.chat-col\s*\{[^}]*--chat-inset:\s*var\(--s-5\)", wide)
    assert re.search(r"\.composer\s*\{[^}]*max-width:\s*var\(--composer-w\)", wide)
    assert ".bubble" not in wide
    outside = css.replace(wide, "")
    assert re.search(r"\.bubble\s*\{[^}]*max-width:\s*var\(--chat-w\)", outside)
    assert re.search(r"\.composer\s*\{[^}]*max-width:\s*var\(--chat-w\)", outside)
    assert "--composer-w" not in outside
    assert len(re.findall(r"--composer-w:\s*960px", _css(BASE_CSS))) == 1
    assert "--composer-w" not in _css(ADMIN_CSS)


def test_chat_scrollbar_at_column_edge():
    """[web-ui] 가운데 대화 칸 / 스크롤 막대 자리:
    대화 칸은 최대 폭·바깥 여백 없이 채우고, 대화 줄·시작 거리는 글을 안쪽 여백으로 모은다."""
    rules = _css_rules(LIBRARIAN_CSS)
    chat_rule = next(body for s, body in rules if s == ".chat-col")
    assert "max-width" not in chat_rule and "margin-inline" not in chat_rule
    assert re.search(r"padding:\s*var\(--s-4\)\s+0\s+0", chat_rule)
    inner = dict(rules)[".empty-title, .empty-more, .thread"]
    assert "padding-inline: var(--chat-inset)" in inner
    assert "margin-inline: var(--chat-inset)" in dict(rules)[".notice"] or any(
        s == ".notice" and "margin-inline: var(--chat-inset)" in b for s, b in rules
    )


def test_scrollbar_look():
    """[web-ui] 스크롤 막대 모양 / 공통 규칙·얇은 막대: 막대 길은 투명, 막대는 토큰의 흐린 색."""
    base = dict(_css_rules(BASE_CSS))
    color = re.search(r"scrollbar-color:\s*([^;]+);", base[":root"]).group(1)
    assert color.strip().endswith("transparent") and "var(--muted)" in color
    assert not COLOR_LITERAL.search(color)
    thin = dict(_css_rules(LIBRARIAN_CSS))[".thread, .empty-more, .basket ul"]
    assert "scrollbar-width: thin" in thin
    assert "scrollbar-width: thin" in _css_block(_css(BASE_CSS), ".dialog {")
    # scrollbar-color를 모르는 브라우저도 막대 길이 투명하다
    fallback = _css(BASE_CSS).split("@supports not (scrollbar-color: auto) {")[1].split("\n}\n")[0]
    assert "::-webkit-scrollbar-track" in fallback and "background: transparent" in fallback
    assert not COLOR_LITERAL.search(fallback)


def test_card_rows_up_to_three():
    """[web-ui] 책 카드 줄 / 한 줄 최대 3장: 카드 칸 최소 폭은 320px과 줄 폭의 3분의 1 중 큰 값."""
    rules = [body for selector, body in _css_rules(LIBRARIAN_CSS) if selector == ".cards"]
    assert len(rules) == 1
    columns = re.search(r"grid-template-columns:\s*([^;]+)", rules[0]).group(1)
    compact = re.sub(r"\s+", "", columns)
    expected = "repeat(auto-fill,minmax(max(320px,calc((100%-2*var(--s-3))/3)),1fr))"
    assert compact == expected, columns
    assert re.search(r"\bgap:\s*var\(--s-3\)", rules[0])


def test_wide_screen_rule():
    """[web-ui] 넓은 화면의 세 칸 배치 / 넓은 화면 규칙: 1440px 이상이고 가로일 때만 세 칸."""
    css = _css(LIBRARIAN_CSS)
    blocks = _media_blocks(css, "(min-width: 1440px) and (orientation: landscape)")
    assert len(blocks) == 1
    wide = blocks[0]
    assert re.search(r"grid-template-columns:\s*260px\s+minmax\(0,\s*1fr\)\s+300px", wide)
    assert re.search(r"\.top\s*\{[^}]*display:\s*contents", wide)
    # 1440px 경계는 이 규칙에만 있다
    assert len(re.findall(r"1440px", css)) == 1
    # 위 띠 배치(기본)에서 메뉴 묶음은 위 띠 한 줄에 풀린다
    outside = css.replace(wide, "")
    assert re.search(r"\.menu\s*\{[^}]*display:\s*contents", outside)


TOP_BUTTONS = {
    "open-loan": "대출·반납",
    "open-request": "희망도서 신청",
    "new-chat": "새 대화",
    "open-login": "회원 로그인",
    "member-logout": "로그아웃",
    "basket-toggle": "담은 책",
    "staff-login": "직원 로그인",
}


def test_top_buttons_one_set():
    """[web-ui] 넓은 화면의 세 칸 배치 / 버튼은 한 벌: 위 띠 버튼이 각각 하나씩이다."""
    html = INDEX.read_text(encoding="utf-8")
    controls = re.findall(r"<(?:button|a)\b[^>]*>(.*?)</(?:button|a)>", html, re.S)
    texts = [_text_of(inner) for inner in controls]
    for element_id, label in TOP_BUTTONS.items():
        assert len(re.findall(rf'\bid="{element_id}"', html)) == 1, element_id
        assert sum(1 for t in texts if t == label or t.startswith(f"{label} ")) == 1, label
    # 위 띠는 메뉴 묶음과 회원 묶음 둘로 나뉜다
    top = html[html.index('<header class="top"') : html.index("</header>")]
    menu = _block_of(html, "menu")
    member = _block_of(html, "member")
    assert menu in top and member in top
    for element_id in ("open-loan", "open-request", "new-chat", "staff-login", "due"):
        assert f'id="{element_id}"' in menu, element_id
    for element_id in ("open-login", "basket-toggle", "member-status", "member-logout"):
        assert f'id="{element_id}"' in member, element_id


def test_member_column_hint():
    """[web-ui] 넓은 화면의 세 칸 배치 / 회원 칸의 안내: 로그인 전 안내 문장."""
    html = INDEX.read_text(encoding="utf-8")
    member = _text_of(_block_of(html, "member"))
    assert "로그인하면 책을 담고 빌릴 수 있어요." in member
    assert "회원" in member
    # 제목·안내 보이기는 .app.logged-in 클래스 하나로 CSS가 한다(스크립트는 안 바꾼다)
    assert "member-hint" not in _code(LIBRARIAN_MAIN)


# 회원 로그인은 칸의 모드가 아니라 따로 뜨는 작은 창이다(polish-ui-dialogs)
DESK_TITLES = {
    "loan-dialog": "대출·반납",
    "request-dialog": "희망도서 신청",
    "login-dialog": "회원 로그인",
}


def test_desk_titles():
    """[web-ui] 입력칸 칸의 제목과 닫기 / 칸 제목:
    세 창의 제목은 HTML 고정 글자이고 화면 안의 칸은 없다."""
    html = INDEX.read_text(encoding="utf-8")
    for dialog_id, title in DESK_TITLES.items():
        tag = _tag(html, dialog_id)
        assert tag.startswith("<dialog") and "dialog" in _classes(tag), dialog_id
        _dialog_head_ok(_block_of(html, dialog_id), title)
    # 대출·반납 창에만 빌리기·반납하기 탭이 있다
    loan = _block_of(html, "loan-dialog")
    assert re.findall(r'data-mode="(\w+)"', loan) == ["borrow", "return"]
    assert 'data-mode="' not in _block_of(html, "request-dialog")
    # 예전 화면 안의 칸(대화 열 안의 입력 칸)과 모드 표는 없다
    assert 'id="desk"' not in html and "desk-panel" not in html
    assert "const MODES" not in _code(ACTIONS_JS)


def test_desk_close_button():
    """[web-ui] 입력칸 칸의 제목과 닫기 / 닫기 버튼:
    세 창 머리의 [닫기]는 글자 "닫기", 조용한 버튼, × 없음."""
    html = INDEX.read_text(encoding="utf-8")
    for dialog_id, close_id in (
        ("loan-dialog", "loan-close"),
        ("request-dialog", "request-close"),
        ("login-dialog", "login-close"),
    ):
        close = _tag(html, close_id)
        assert _button_kind(_classes(close)) == "quiet", close_id
        assert "aria-label" not in close
        assert _text_of(_block_of(html, close_id)) == "닫기"
        block = _block_of(html, dialog_id)
        assert "×" not in block
        assert f'id="{close_id}"' in block


def test_reply_waiting_dots():
    """[web-ui] 기다림 표시 / AI 사서 답 기다림: 점 세 개와 진행 문구, 답이나 오류가 오면 지운다."""
    chat = _code(CHAT_JS)
    dots = chat[chat.index("function dots()") :].split("\n}\n")[0]
    assert 'element("span", "dots")' in dots
    assert "for (let i = 0; i < 3; i += 1)" in dots
    turn = chat[chat.index("async function runTurn(") :].split("\n  }\n")[0]
    assert "status.append(dots(), statusText)" in turn
    assert "statusText.textContent = event.data.text" in turn
    assert turn.count("status.remove();") >= 2
    assert "font-style: italic" not in _css(LIBRARIAN_CSS)


def test_search_waiting_skeletons():
    """[web-ui] 기다림 표시 / 카드 뼈대: 찾기와 주제 검색은 뼈대 2장이고 글자 줄은 없다."""
    chat = _code(CHAT_JS)
    assert re.search(r"export const SKELETON_COUNT = 2;", chat)
    assert "LOWER_WAITING" not in chat and "관련된 책을 찾는 중" not in chat
    maker = chat[chat.index("function skeletons()") :].split("\n}\n")[0]
    assert "i < SKELETON_COUNT" in maker and '"skeleton"' in maker
    # 서명·저자 찾기, 아래 단, 모두 찾기 세 곳에서 쓴다
    places = ("async function submitText(", "function showTwoStep(", "async function showSearch(")
    for name in places:
        body = chat[chat.index(name) :].split("\n  }\n")[0]
        assert "skeletons()" in body, name
    submit = chat[chat.index("async function submitText(") :].split("\n  }\n")[0]
    # 0권·실패로 대화로 넘어가거나 401이면 제목과 뼈대를 함께 지운다
    assert submit.index("block.remove()") < submit.index("ui.onUnauthorized()")
    assert submit.rindex("block.remove()") < submit.index("return sendText(text)")


def test_empty_result_buttons():
    """[web-ui] 빈 결과의 다음 행동 / 빈 결과 버튼: 문장 하나와 보조 버튼 둘."""
    chat = _code(CHAT_JS)
    search = chat[chat.index("async function showSearch(") :].split("\n  }\n")[0]
    empty = search[search.index("books.length === 0") : search.index("} else {")]
    assert '"찾은 책이 없어요."' in chat and "SEARCH_EMPTY" in empty
    assert "ASK_BUTTON" in empty and "BOOK_REQUEST_BUTTON" in empty
    assert "btn-primary" not in empty and '"send"' not in empty
    assert "ui.onRequestBook()" in empty
    # [AI 사서에게 묻기]는 한 번 보내고 꺼진다
    assert "ask.disabled = true;" in empty and "sendText(query)" in empty
    assert "if (busy || ask.disabled) return;" in empty


def test_error_alert_in_thread():
    """[web-ui] 대화 줄의 오류 알림 / 오류 띠: role="alert" 띠, 문구는 일반 실패나 서버 문구."""
    chat = _code(CHAT_JS)
    maker = chat[chat.index("function alertBox(text)") :].split("\n}\n")[0]
    assert '"alert alert-error"' in maker and 'setAttribute("role", "alert")' in maker
    assert "reply-error" not in chat
    failed = chat[chat.index("function failed(") :].split("\n  }\n")[0]
    assert "alertBox(shown || GENERIC_ERROR)" in failed
    turn = chat[chat.index("async function runTurn(") :].split("\n  }\n")[0]
    assert "alertBox(GENERIC_ERROR)" in turn
    css = _css(BASE_CSS)  # 오류 띠는 관리자 화면과 함께 쓰는 공통 부품이다(polish-admin-layout)
    rule = re.search(r"\.alert-error\s*\{([^}]*)\}", css)
    assert rule and "var(--danger)" in rule.group(1)


def test_failed_turn_restores_input():
    """[web-ui] 대화 줄의 오류 알림 / 보낸 글 되돌리기: 실패하면 비어 있는 입력칸에만 되돌린다."""
    chat = _code(CHAT_JS)
    turn = chat[chat.index("async function runTurn(") :].split("\n  }\n")[0]
    # 고른 책(본문에 message 없음)은 되돌리지 않는다
    assert "const restorable = body.message !== undefined;" in turn
    assert turn.count("if (restorable) ui.restoreInput(userText);") == 1
    assert "if (failed(error, reply) && restorable) ui.restoreInput(userText);" in turn
    # failed는 화면에 띠를 그렸을 때만 참이다(AbortError·401·404는 거짓)
    failed = chat[chat.index("function failed(") :].split("\n  }\n")[0]
    assert failed.count("return false;") == 3 and "return true;" in failed
    main = _code(LIBRARIAN_MAIN)
    restore = main[main.index("restoreInput(text) {") :].split("\n  },\n")[0]
    assert "if (!input.value.trim()) input.value = text;" in restore


def test_only_thread_scrolls():
    """[web-ui] 입력칸 고정과 세로 화면 / 스크롤하는 곳: 화면은 창 높이, 스크롤은 세 곳뿐."""
    rules = _css_rules(LIBRARIAN_CSS)
    app_rules = [body for selector, body in rules if selector == ".app"]
    assert any(re.search(r"height:\s*100dvh", body) for body in app_rules)
    assert any(re.search(r"overflow:\s*hidden", b) for s, b in rules if s == "body")
    scrolling = [s for s, b in rules if re.search(r"overflow-y:\s*auto", b)]
    assert scrolling, "스크롤하는 곳이 없다"
    for selector in scrolling:
        assert re.fullmatch(r"\.thread|\.empty-more|\.basket ul|#basket-list", selector), selector
    assert {".thread", ".empty-more"} <= set(scrolling)
    assert any(s in {".basket ul", "#basket-list"} for s in scrolling)
    composer = [b for s, b in rules if s == ".composer"]
    assert any(re.search(r"flex:\s*none", b) for b in composer)


def test_portrait_rule():
    """[web-ui] 입력칸 고정과 세로 화면 / 세로 화면 규칙: 세로·폭 900px 이하는 한 칸과 [담은 책]."""
    css = _css(LIBRARIAN_CSS)
    blocks = _media_blocks(css, "(max-width: 900px), (orientation: portrait)")
    assert len(blocks) == 1
    narrow = blocks[0]
    assert re.search(r"\.basket-toggle\s*\{[^}]*display:\s*inline-flex", narrow)
    assert re.search(r"grid-template-columns:\s*minmax\(0,\s*1fr\)\s*;", narrow)
    assert not _media_blocks(css, "(max-width: 900px)")  # 옛 규칙은 넓힌 규칙 하나로


def test_card_and_basket_show_publisher():
    """[web-ui] 책 카드와 담은 책의 출판사 / 카드와 담은 책이 읽는 값: 출판사 이름표를 붙인다."""
    card = _code(CARD_JS)
    meta = card[card.index("export function metaLine(book)") :].split("\n}\n")[0]
    assert "book.author" in meta and "book.publisher" in meta
    assert "`출판사 ${book.publisher}`" in meta
    assert '.join(" · ")' in meta
    assert "metaLine(book)" in card[card.index("export function createCard(") :]
    assert "[book.author, book.publisher]" not in card
    basket = _code(BASKET_JS)
    assert re.search(r"import \{[^}]*\bmetaLine\b[^}]*\} from \"\.\./shared/card\.js\";", basket)
    assert "metaLine(book)" in basket
    # 담은 책이 읽는 필드는 BookSummary(BasketBook)에 있다
    assert _card_fields_read(basket) <= set(BookSummary.model_fields)


def test_motion_only_on_dots():
    """[web-ui] 움직임 줄이기 / 움직임이 있는 곳: animation과 @keyframes는 점 세 개에만."""
    found_animation = False
    for path in [BASE_CSS, *SCREEN_CSS]:
        css = _css(path)
        names = re.findall(r"@keyframes\s+([\w-]+)", css)
        if path == BASE_CSS:  # 점 세 개는 공통 부품이다(polish-admin-layout)
            assert names == ["dots"], names
        else:
            assert not names, (path.name, names)
        for selector, body in _css_rules(path):
            if not re.search(r"\banimation(?:-[\w-]+)?\s*:", body):
                continue
            if path == BASE_CSS and "prefers-reduced-motion" in css and "!important" in body:
                continue  # 움직임 줄이기 규칙
            assert path == BASE_CSS and _is_dots_rule(selector), (path.name, selector)
            assert re.search(r"animation:\s*dots\b", body) or "animation-delay" in body
            found_animation = True
    assert found_animation
    # 뼈대는 움직이지 않는다
    for selector, body in [*_css_rules(BASE_CSS), *_css_rules(LIBRARIAN_CSS)]:
        if "skeleton" in selector:
            assert not re.search(r"\b(animation|transition)\b", body), selector


# 카드의 비슷한 책 찾기


def test_card_similar_button():
    """[web-ui] 카드의 비슷한 책 찾기 / 버튼 이름과 부르는 곳: 비슷한 책 경로만 부른다."""
    card = _code(CARD_JS)
    assert '"비슷한 책 찾기"' in card
    assert "이 책 물어보기" not in card
    assert "options.onSimilar(book)" in card
    chat = _code(CHAT_JS)
    assert "이 책 물어보기" not in chat
    options = chat[chat.index("const cardOptions = {") :].split("};")[0]
    assert "onSimilar:" in options
    assert "onAsk" not in options and "loadSimilar" not in options
    block = chat[chat.index("function similarBlock(") :].split("\n  }\n")[0]
    assert re.search(r"\bapi\s*\.similar\(", block)
    assert "sendText" not in block and "sendSelected" not in block and "openMessages" not in block


def test_card_has_no_inline_similar():
    """[web-ui] 카드의 비슷한 책 찾기 / 카드 안 펼치기 없음: 펼치는 자리·본문 누르기가 없다."""
    card = _code(CARD_JS)
    gone_names = ('element("div", "similar")', "aria-expanded", "card.expand", "loadSimilar")
    for gone in (*gone_names, 'role", "button'):
        assert gone not in card, gone
    create = card[card.index("export function createCard(") :]
    assert "main.addEventListener" not in create
    assert 'kind !== "similar"' not in create
    base = _css(BASE_CSS)
    assert not re.search(r"\.similar(-note)?\b", base)
    assert not re.search(r"\.card-main:hover", base)
    chat = _code(CHAT_JS)
    assert ".expand()" not in chat


def test_similar_block_added_to_thread():
    """[web-ui] 카드의 비슷한 책 찾기 / 대화 줄에 더함: add를 거치고 뼈대·빈 결과·오류 띠."""
    chat = _code(CHAT_JS)
    block = chat[chat.index("function similarBlock(") :].split("\n  }\n")[0]
    assert "skeletons()" in block
    assert "SIMILAR_EMPTY" in block and "alertBox(" in block
    assert re.search(r'const SIMILAR_EMPTY = "비슷한 책이 없어요\.";', chat)
    show = chat[chat.index("function showSimilar(") :].split("\n  }\n")[0]
    assert "add(" in show and "bubble-user" in show
    # 기다리는 요청은 [새 대화]·비우기가 끊는다
    assert "pending.add(" in block and "pending.delete(" in block
    # 찾은 책이 한 권이면 그 카드 아래에 저절로 더한다
    found = chat[chat.index("function showFound(") :].split("\n  }\n")[0]
    assert "books.length === 1" in found and "similarBlock(" in found


# 관리자 화면 배치(polish-admin-layout)

TODAY_JS = ADMIN / "today.js"
ADMIN_UI_JS = ADMIN / "ui.js"
ADMIN_CSS = ADMIN / "admin.css"


def _reads(code: str, name: str) -> set[str]:
    """`name.field` 꼴로 읽는 필드."""
    return set(re.findall(rf"\b{name}\.(\w+)", code))


def test_today_reads_only_counts():
    """[web-ui] 관리자 화면의 회원 값 / [오늘]이 읽는 값: 희망도서는 total과 첫 줄의 created_at,
    대출 목록은 total뿐이고 오늘의 연체 목록은 부르지 않는다."""
    code = _code(TODAY_JS)
    assert _reads(code, "requests") == {"items", "total"}
    assert "requests.items[0].created_at" in code
    assert re.findall(r"requests\.items\[0\]\.(\w+)", code) == ["created_at"]
    assert _reads(code, "loans") == {"total"}
    assert "loans" not in {m for m in re.findall(r"loans\.items", code)}
    assert "overdueToday" not in code
    assert {"total", "items"} <= set(Page.model_fields)
    assert "created_at" in BookRequestAdminRead.model_fields
    for field in ("member_number", "phone", "lines", "message", ".name"):
        assert field not in code, field


def test_today_rows_and_buttons():
    """[web-ui] [오늘]의 할 일 줄 / 줄과 버튼: 부르는 목록과 줄 버튼이 가는 탭. 가져오기 기록
    목록은 부르지 않고 imports 주소로 가는 버튼이 없다."""
    code = _code(TODAY_JS)
    calls = set(re.findall(r"\bapi\.(\w+)\(", code))
    assert calls == {"approvalPending", "bookRequests", "overdueLoanCount", "guide"}
    assert "location.hash = tab;" in code
    tabs = set(re.findall(r'tab: "(\w+)"', code)) | set(re.findall(r'go\("(\w+)"\)', code))
    assert tabs == {"approvals", "requests", "overdue", "chat", "guide"}
    assert "importsRow" not in code and "thirdRow" not in code
    assert "const jobs = [approvalsRow(), requestsRow(), overdueRow()];" in code
    # 연체 줄은 수만 보인다(양식 없음 경고가 없다)
    assert "templateNote" not in code and "templates" not in code


def test_today_overdue_count_from_loans():
    """[web-ui] [오늘]의 할 일 줄 / 연체 수는 대출 목록에서: 수는 status=overdue 대출
    목록의 total이고 오늘의 연체 목록·연체 안내 양식은 부르지 않는다."""
    code = _code(TODAY_JS)
    entry = _api_entries()["overdueLoanCount"]
    assert '"/loans?status=overdue&limit=1"' in entry
    overdue = _function(code, "overdueRow")
    assert "await api.overdueLoanCount()" in overdue
    assert "count: loans.total" in overdue
    assert "overdueToday" not in code and "overdueTemplate" not in code


def test_today_one_primary_button():
    """[web-ui] [오늘]의 할 일 줄 / 채운 버튼 하나: 수가 1 이상인 첫 줄만 채운 버튼이다."""
    code = _code(TODAY_JS)
    mark = _function(code, "markPrimary")
    assert "rows.find((row) => row.action && row.count !== null && row.count > 0)" in mark
    assert 'row.action.className = row === first ? "primary" : "btn";' in mark
    assert code.count('"primary"') == 1
    assert "markPrimary(rows);" in code


def test_today_mode_passed_in():
    """[web-ui] [오늘]의 할 일 줄 / 가져오기 문구 없음: 주석을 뺀 글자에 "가져오기"·"가져온"과
    운영 방식 값(mode)이 없다."""
    code = _code(TODAY_JS)
    for word in ("가져오기", "가져온", "mode", "loan_mode"):
        assert word not in code, word
    main = _admin_code("main.js")
    today = main[main.index("today: createToday({") :].split("}),")[0]
    assert "mode" not in today


def test_today_guide_fields():
    """[web-ui] 관리자 화면의 [오늘] 운영 / 안내를 읽는 곳: 읽는 안내 필드가 GuideRead에 있다."""
    code = _code(TODAY_JS)
    assert _reads(code, "guide") <= set(GuideRead.model_fields)
    assert {"registered", "today", "next_days"} <= _reads(code, "guide")
    assert _reads(code, "today") <= set(Today.model_fields)
    assert _reads(code, "day") <= set(DaySchedule.model_fields)
    assert _reads(code, "span") <= set(Span.model_fields)
    assert '"운영 시간을 등록하지 않았어요."' in code


def test_today_edit_goes_to_guide():
    """[web-ui] 관리자 화면의 [오늘] 운영 / 안내 수정으로 가기: 운영 칸의 [수정]이 [도서관 안내]
    탭으로 간다."""
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    tag = _tag(html, "today-guide")
    assert _text_of(_block_of(html, "today-guide")) == "수정"
    assert "btn" in _classes(tag)
    card = html[html.index("<h3>오늘 운영</h3>") - 200 : html.index('id="today-hours"')]
    assert 'id="today-guide"' in card
    code = _code(TODAY_JS)
    assert 'ui.edit.addEventListener("click", () => go("guide"));' in code
    assert 'edit: $("today-guide"),' in _admin_code("main.js")


def test_admin_example_question_sets():
    """[web-ui] 운영 대화의 빈 화면과 예시 질문 / 예시 질문 상수: 한 벌 4개, "이번 달"이 없고
    지난달 대출 질문이 있다."""
    code = _admin_code("chat.js")
    block = re.search(r"export const EXAMPLE_QUESTIONS = \[(.*?)\];", code, re.S)
    assert block
    items = re.findall(r'"([^"]+)"', block.group(1))
    assert len(items) == 4
    assert not [text for text in items if "이번 달" in text]
    assert "지난달 대출이 많았던 분야 알려 주세요" in items
    assert not [text for text in items if text.endswith(".")]
    assert "exampleSet" not in code and "exampleSet" not in _admin_code("main.js")


def test_admin_chat_input_placeholder():
    """[web-ui] 운영 대화의 빈 화면과 예시 질문 / 입력칸 안내:
    해요체이고 대출 기록이 없어도 답할 수 있는 질문(대출 아님)."""
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    [placeholder] = re.findall(r'<input id="chat-input"[^>]*placeholder="([^"]+)"', html)
    assert placeholder == "예: 분야별로 책이 몇 권인지 알려 주세요"
    assert "대출" not in placeholder
    assert not placeholder.endswith("줘")


def test_admin_chat_empty_toggled_in_two_places():
    """[web-ui] 운영 대화의 빈 화면과 예시 질문 / 보이고 숨는 곳:
    더할 때 숨기고 [새 대화]에서 보인다."""
    code = _admin_code("chat.js")
    assert code.count("ui.empty.hidden = ") == 2
    add = _function(code, "add")
    assert "ui.empty.hidden = true;" in add and 'ui.panel.classList.remove("is-empty");' in add
    reset = _function(code, "reset")
    assert "ui.empty.hidden = false;" in reset and 'ui.panel.classList.add("is-empty");' in reset
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    assert "is-empty" in _classes(_tag(html, "panel-chat"))
    assert not re.search(r"\bhidden\b", _tag(html, "chat-empty"))
    assert "회원 이름·번호는 적지 마세요." in _block_of(html, "chat-empty")


def test_admin_example_question_sends():
    """[web-ui] 운영 대화의 빈 화면과 예시 질문 / 누르면 보냄:
    보조 버튼이고 기다리는 중에는 보내지 않는다."""
    code = _admin_code("chat.js")
    build = _function(code, "buildExamples")
    assert "EXAMPLE_QUESTIONS.map(" in build
    assert "button(text, () => {" in build and "primary" not in build
    assert build.index("if (busy) return;") < build.index("send(text);")
    assert "show: buildExamples" in code


def test_admin_row_buttons_quiet():
    """[web-ui] 관리자 표의 줄 행동 / 줄 버튼 종류:
    [수정]·[반납]·[취소]는 조용한 버튼, [삭제]는 오류 색
    조용한 버튼이고 테두리 위험 버튼이 없다."""
    for name in ("members.js", "closures.js", "collection.js", "imports.js"):
        code = _admin_code(name)
        assert '"btn danger"' not in code, name
        for found in re.findall(r'button\("삭제", [^\n]*', code):
            assert '"btn btn-quiet danger")' in found, (name, found)
    members = _admin_code("members.js")
    assert re.search(r'button\("수정", [^\n]*"btn btn-quiet"\)', members)
    assert re.search(r'button\("취소", [^\n]*"btn btn-quiet"\)', members)
    assert 'button("삭제", () => remove(member), "btn btn-quiet danger")' in members
    collection = _admin_code("collection.js")
    assert re.search(r'button\("반납", [^\n]*"btn btn-quiet"\)', collection)
    css = _css(ADMIN_CSS)
    rule = re.search(r"\.btn-quiet\.danger\s*\{([^}]*)\}", css)
    assert rule and "var(--danger)" in rule.group(1)
    # 테두리 위험 버튼은 승인 목록 상세 안에서만 쓴다
    assert not re.search(r"(?m)^\.btn\.danger\b", css)


def test_admin_request_close_button_position():
    """[web-ui] 관리자 표의 줄 행동 / 처리 완료 자리: 보조 버튼이고 줄 오른쪽에 놓인다."""
    code = _admin_code("requests.js")
    close = code[code.index('const close = button("처리 완료"') :].split("\n    });")[0]
    assert "primary" not in close and '"btn' not in close  # 기본 보조 버튼
    assert '"row req-row"' in code and '"req-what"' in code
    rule = re.search(r"\.req-row\s*\{([^}]*)\}", _css(ADMIN_CSS))
    assert rule and "display: flex" in rule.group(1)


def test_admin_on_loan_badge():
    """[web-ui] 관리자 표의 줄 행동 / 대출 중 배지: 공통 대출 상태 배지 옆에 조용한 [반납]."""
    code = _admin_code("collection.js")
    status = _function(code, "statusCell")
    assert 'className: "status loan-state", text: "대출 중"' in status
    # 배지 다음에 [반납]을 둔다
    assert "children: [badge, back]" in status
    assert re.search(r"(?m)^\.status\s*\{", _css(BASE_CSS))
    rule = re.search(r"table\.grid td\s*\{([^}]*)\}", _css(ADMIN_CSS))
    assert rule and "height: 48px" in rule.group(1)


def test_admin_file_picker_markup():
    """[web-ui] 파일 등록의 파일 고르기 모양 / 기본 파일 칸 숨김:
    숨긴 입력칸과 이름표, 파일 이름 자리,
    꺼진 [올리기]."""
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    assert "visually-hidden" in _classes(_tag(html, "import-file"))
    assert re.search(r'<label for="import-file" class="btn">\s*파일 고르기\s*</label>', html)
    assert "고른 파일이 없어요" in _block_of(html, "import-file-name")
    assert re.search(r"\bdisabled\b", _tag(html, "import-submit"))
    rule = re.search(r"\.visually-hidden\s*\{([^}]*)\}", _css(BASE_CSS))
    assert rule and "display: none" not in rule.group(1) and "clip" in rule.group(1)
    assert 'input[type="file"]' not in _css(ADMIN_CSS)


def test_admin_file_picker_sync():
    """[web-ui] 파일 등록의 파일 고르기 모양 / 올리기 켜기:
    선택이 바뀌거나 비워질 때 이름과 [올리기]를 고친다."""
    code = _admin_code("imports.js")
    sync = _function(code, "syncFile")
    assert "ui.fileName.textContent" in sync and "ui.submit.disabled = busy || !file;" in sync
    assert 'ui.form.classList.toggle("has-file", Boolean(file));' in sync
    resets = code.count("ui.form.reset();")
    assert resets == 2 and len(re.findall(r"ui\.form\.reset\(\);\s*syncFile\(\);", code)) == resets
    change = code[code.index('ui.file.addEventListener("change"') :].split("});")[0]
    assert "syncFile();" in change
    assert "ui.submit.disabled = value || !ui.file.files[0];" in _function(code, "setBusy")


def test_admin_skeleton_appears_late():
    """[web-ui] 관리자 탭 바꾸기의 깜박임 없음 / 뼈대가 늦게 보임:
    뼈대 부품은 자리를 차지한 채 숨겨 두었다가 0.3초 뒤에 보이고,
    뼈대를 만드는 곳은 이 부품뿐이다."""
    helper = _code(ADMIN_UI_JS)
    assert "export const SKELETON_DELAY_MS = 300;" in helper
    late = _function(helper, "late")
    assert 'node.style.visibility = "hidden"' in late and "SKELETON_DELAY_MS" in late
    for name in ("skeletonItems", "skeletonTable", "skeletonLines"):
        assert "late(" in _function(helper, name), name
    # 뼈대 요소를 직접 만드는 곳은 ui.js 밖에 없다(모두 늦게 보이기를 지난다)
    for path in sorted((PUBLIC / "admin").glob("*.js")):
        if path.name == "ui.js":
            continue
        assert "skeleton-line" not in _code(path) and "skeleton-row" not in _code(path), path.name


def test_admin_skeleton_rows():
    """[web-ui] 관리자 화면의 기다림 표시 / 뼈대 줄: 상수 3, 목록·표를 읽기 전에 뼈대를 넣는다."""
    helper = _code(ADMIN_UI_JS)
    assert "export const SKELETON_ROWS = 3;" in helper
    for name in ("today.js", "approvals.js", "requests.js", "overdue.js", "imports.js"):
        assert "skeletonItems()" in _admin_code(name), name
    # 등록할 도서 목록(register-books-from-file)
    assert "skeletonTable(CREATED_COLUMNS.length)" in _admin_code("imports.js")
    for name in ("collection.js", "members.js", "closures.js"):
        assert "skeletonTable(COLUMNS.length)" in _admin_code(name), name
    # 뼈대 다음에 오는 결과·빈 결과·오류는 그 자리를 바꾼다(표 탭의 실패는 뼈대를 지운다)
    for name in ("collection.js", "members.js"):
        load = _function(_admin_code(name), "load")
        assert "if (offset === 0) ui.table.replaceChildren();" in load, name


def test_admin_errors_are_alerts():
    """[web-ui] 관리자 화면의 빈 결과와 알림 띠 / 오류는 알림 띠: 오류 요소는 role="alert" 띠다."""
    helper = _code(ADMIN_UI_JS)
    maker = helper[helper.index("export function alertBox(") :].split("\n}\n")[0]
    assert '"alert alert-warn" : "alert alert-error"' in maker and 'role: "alert"' in maker
    for path in [*ADMIN.glob("*.js"), ADMIN_INDEX, ADMIN_CSS]:
        text = path.read_text(encoding="utf-8")
        assert "error-line" not in text and "reply-error" not in text, path.name
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    for tag in re.findall(r'<\w+\b[^>]*\bid="[\w-]*(?:-error|-note)"[^>]*>', html):
        assert {"alert", "alert-error"} <= _classes(tag) and 'role="alert"' in tag, tag


def test_admin_overdue_without_template():
    """[web-ui] 관리자 화면의 회원 값 / 양식이 없는 연체:
    목록은 늘 받으므로 409 갈래·경고 띠·[AI 도우미] 버튼이 없다."""
    code = _admin_code("overdue.js")
    assert "NO_TEMPLATE_HELP" not in code and "양식을 만들어" not in code
    assert '"conflict"' not in code and "AI 도우미" not in code and "warn: true" not in code
    assert "onOpenChat" not in code


def test_admin_reply_waiting_dots():
    """[web-ui] 관리자 화면의 기다림 표시 / 답 기다림:
    점 세 개와 진행 문구, 답이나 오류가 오면 지운다."""
    code = _admin_code("chat.js")
    dots = code[code.index("function dots()") :].split("\n}\n")[0]
    assert 'className: "dots"' in dots and dots.count('el("span")') == 3
    send = _function(code, "send")
    assert 'el("p", { className: "reply-status", children: [dots(), statusText] })' in send
    assert "statusText.textContent = event.data.text" in send
    assert send.count("status.remove();") >= 2


STATE_PARTS = re.compile(r"^\.(alert|alert-error|alert-warn|dots|skeleton-line|visually-hidden)\b")


def test_state_parts_in_base_css():
    """[web-ui] 관리자 화면의 빈 결과와 알림 띠 / 공통 모양:
    띠·점 세 개·뼈대 규칙은 공통 CSS에만 있다."""
    base = _css(BASE_CSS)
    for selector in (".alert {", ".alert-error {", ".alert-warn {", ".dots {", ".skeleton-line {"):
        assert selector in base, selector
    warn = re.search(r"\.alert-warn\s*\{([^}]*)\}", base)
    assert warn and "var(--wait)" in warn.group(1) and "var(--wait-bg)" in warn.group(1)
    for path in SCREEN_CSS:
        for selector, _body in _css_rules(path):
            for part in selector.split(","):
                assert not STATE_PARTS.match(part.strip()), (path.name, selector)


def test_admin_header_logout_quiet():
    """[web-ui] 관리자 화면 머리와 상태 배지 / 머리 버튼:
    [로그아웃]은 조용한 버튼이고 아이디와 한 묶음이다."""
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    assert _classes(_tag(html, "logout")) == {"btn", "btn-quiet"}
    me = html[html.index('<div class="me">') :].split("</div>")[0]
    assert 'id="login-id"' in me and 'id="logout"' in me


def test_admin_status_badges():
    """[web-ui] 관리자 화면 머리와 상태 배지 / 상태 배지: 바탕과 글자가 함께 있고 색은 토큰이다."""
    code = _admin_code("approvals.js")
    tones = re.search(r"const STATUS_TONES = \{([^}]*)\};", code).group(1)
    assert dict(re.findall(r'(\w+): "([\w-]+)"', tones)) == {
        "pending_approval": "is-wait",
        "approved": "is-ok",
        "published": "is-ok",
        "confirmed": "is-ok",
    }
    assert 'return "is-rejected";' in code
    css = _css(ADMIN_CSS)
    for tone in ("is-wait", "is-ok"):
        rule = re.search(rf"\.status-badge\.{tone}\s*\{{([^}}]*)\}}", css)
        body = rule.group(1) if rule else ""
        assert "background: var(--" in body and "color: var(--" in body, tone
    base = re.search(r"\.status-badge\s*\{([^}]*)\}", css)
    assert base and "background:" in base.group(1)


# 작은 창(polish-ui-dialogs)

DIALOG_JS = SHARED / "dialog.js"


def test_dialog_close_paths():
    """[web-ui] 작은 창의 공통 동작 / 닫는 길: Esc와 [닫기]가 같은 닫기 함수다.

    바깥 누르기로 닫지 않고, 닫을 때 입력을 지운 뒤 연 버튼에 초점을 돌린다.
    """
    code = _code(DIALOG_JS)
    assert "showModal()" in code
    # [닫기]와 Esc(cancel)가 같은 close를 부른다
    assert re.search(r'closeButton\.addEventListener\("click",\s*close\)', code)
    cancel = re.search(r'addEventListener\("cancel",\s*\(event\)\s*=>\s*\{(.*?)\}\);', code, re.S)
    assert cancel and "event.preventDefault()" in cancel.group(1) and "close()" in cancel.group(1)
    # 바깥(::backdrop) 누르기로 닫는 코드가 없다: 창 요소 자체의 누르기를 듣지 않는다
    assert not re.search(r'dialog\.addEventListener\("(click|pointerdown|mousedown)"', code)
    close = _function(code, "close")
    assert close.index("onClose()") < close.index("dialog.close()") < close.index(".focus()")
    # 열 때 연 버튼을 기억한다
    assert "opener" in _function(code, "open")


def test_dialog_keeps_tab_inside():
    """[web-ui] 작은 창의 공통 동작 / 초점과 Esc: Tab은 창 밖으로 나가지 않는다.

    `showModal`만으로는 마지막 칸 다음 Tab이 브라우저 주소 칸으로 나가므로 양 끝에서 돌린다.
    키오스크 로그인 실패 뒤에는 꺼졌던 [로그인]에서 빠진 초점을 번호 칸으로 돌린다.
    """
    code = _code(DIALOG_JS)
    keys = re.search(r'dialog\.addEventListener\("keydown",.*?\n  \}\);', code, re.S)
    assert keys, code
    body = keys.group(0)
    assert 'event.key !== "Tab"' in body and body.count("event.preventDefault()") == 2
    assert "last.focus()" in body and "first.focus()" in body
    login = _function(_code(PUBLIC / "librarian" / "actions.js"), "sendLogin")
    failed = login[login.index("showText(ui.login.result, errorText(error), true);") :].split("}")[
        0
    ]
    assert "ui.login.phone.focus()" in failed


def test_dialog_look_in_base_css():
    """[web-ui] 작은 창의 공통 동작 / 좁은 화면: 창은 화면 폭 안에 든다.

    길면 창 안만 스크롤하고 그림자가 없다.
    """
    css = _css(BASE_CSS)
    block = _css_block(css, ".dialog {")
    assert "100vw" in block and "100dvh" in block and "overflow-y: auto" in block
    assert "box-shadow" not in block
    assert "100vw" in _css_block(css, ".dialog-wide {")
    assert "var(--scrim)" in _css_block(css, ".dialog::backdrop {")


ADMIN_DIALOGS = {
    # 창 id: (제목, 창 안에 있어야 하는 요소 id)
    "register-dialog": (
        "도서 등록",
        (
            "register-pick-single",
            "register-pick-file",
            "register-single",
            "register-form",
            "register-isbn",
            "register-accession",
            "register-error",
            "register-file",
            "import-form",
            "import-file",
            "import-columns",
            "import-error",
            "import-summary",
            "list-imports",
        ),
    ),
    "member-dialog": (
        "회원 등록",
        ("member-form", "member-number", "member-phone", "member-form-error"),
    ),
    "member-info-dialog": (
        "회원 정보",
        ("member-info-body", "member-info-activity", "member-info-error"),
    ),
    "message-dialog": ("연체 문자", ("message-body",)),
    "holding-info-dialog": ("도서 정보", ("holding-info-body",)),
    "candidate-dialog": ("등록할 도서", ("candidate-body", "candidate-dialog-error")),
}


def _dialog_head_ok(block: str, title: str) -> None:
    head = block.split("</h2>")[0]
    assert re.search(rf"<h2\b[^>]*>\s*{title}\s*$", head), head
    close = re.search(r"<button\b[^>]*>\s*닫기\s*</button>", block)
    assert close and {"btn", "btn-quiet"} <= _classes(close.group(0)), block[:300]
    assert "×" not in block


@pytest.mark.parametrize("dialog_id", list(ADMIN_DIALOGS))
def test_admin_dialog_elements(dialog_id: str):
    """[web-ui] 작은 창의 공통 동작 / 창 요소(관리자): 여섯 창은 창 요소 안에 있다.

    [도서 등록](한 권·파일)·[회원 등록]·회원 정보·연체 문자·등록 후보·도서 정보다.

    창마다 제목과 "닫기" 글자의 조용한 버튼이 있다.
    """
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    tag = _tag(html, dialog_id)
    assert tag.startswith("<dialog") and "dialog" in _classes(tag)
    title, inner = ADMIN_DIALOGS[dialog_id]
    block = _block_of(html, dialog_id)
    _dialog_head_ok(block, title)
    for element_id in inner:
        assert f'id="{element_id}"' in block, (dialog_id, element_id)


def test_admin_dialog_places():
    """[web-ui] 파일로 도서 등록 화면 / 창의 자리: 파일 칸은 [도서 등록] 창 안에 있다.

    따로 된 파일 등록 창이나 칸이 없다. [도서 등록] 창은 [도서 목록] 칸에, [회원 등록] 창은
    [회원] 칸에 있다. 두 칸 중 "파일" 칸은 숨김으로 시작한다.
    """
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    assert 'id="panel-imports"' not in html and 'data-panel="imports"' not in html
    assert 'id="import-dialog"' not in html
    collection = _block_of(html, "panel-collection")
    assert 'id="register-dialog"' in collection
    # 도서 등록, 도서 정보, 회원 등록, 회원 정보, 연체 문자, 등록 후보
    assert html.count("<dialog") == 6
    assert re.search(r"\bhidden\b", _tag(html, "register-file"))
    assert not re.search(r"\bhidden\b", _tag(html, "register-single"))
    single, file = _tag(html, "register-pick-single"), _tag(html, "register-pick-file")
    assert 'aria-selected="true"' in single and 'aria-selected="false"' in file
    assert 'role="tab"' in single and 'role="tab"' in file
    members = _block_of(html, "panel-members")
    assert 'id="member-dialog"' in members and 'id="member-info-dialog"' in members
    # 끼어드는 칸은 더 숨김으로 다루지 않는다(창이 연다)
    assert not re.search(r"\bhidden\b", _tag(html, "register-form"))
    assert not re.search(r"\bhidden\b", _tag(html, "member-form"))


@pytest.mark.parametrize("name", ["collection.js", "members.js", "overdue.js", "registration.js"])
def test_admin_dialogs_use_shared_helper(name: str):
    """[web-ui] 작은 창의 공통 동작 / 닫는 길(관리자): 창은 공통 도우미로 열고 닫는다."""
    code = _admin_code(name)
    assert 'from "../shared/dialog.js"' in code and "createDialog({" in code
    assert "showModal" not in code  # 여는 길은 도우미 하나
    assert ".form.hidden" not in code  # 끼어드는 칸을 숨기고 보이지 않는다


def test_collection_mode_decides_dialog_and_row_actions():
    """[web-ui] 도서 등록 창 / 창 하나: 운영 방식을 보지 않고 같은 창 하나를 열고 열 때 "한 권"을
    고른다.

    도서 목록의 상태 바꾸기와 반납 / 반납 버튼은 늘 있음도 본다. 대출 중 줄은 배지와 [반납]이고
    그 밖은 상태 고르기다.
    """
    code = _admin_code("collection.js")
    assert "loan_mode" not in code and "internal" not in code and "ui.mode" not in code
    opening = code[code.index("ui.open.addEventListener") :].split("});")[0]
    assert "registerDialog.open(" in opening
    assert 'pick("single");' in opening
    assert opening.index('pick("single");') < opening.index("registerDialog.open(")
    assert "importer" not in code and "importDialog" not in code
    # 고르기: 파일 칸은 넓은 창이고 고를 때마다 지난 기록을 다시 읽는다. 입력은 지우지 않는다
    choose = _function(code, "pick")
    assert 'ui.dialog.classList.toggle("dialog-wide", file);' in choose
    assert "ui.imports.show();" in choose
    assert "resetEntry" not in choose and "reset()" not in choose
    close = code[code.index("const registerDialog = createDialog({") :].split("});")[0]
    assert "resetEntry();" in close and "ui.imports.reset();" in close
    status = _function(code, "statusCell")
    before_loan = status.split('el("select"')[0].split("if (holding.status === ON_LOAN)")[0]
    assert "return" not in before_loan
    loan = status[status.index("if (holding.status === ON_LOAN)") : status.index('el("select"')]
    assert loan.count("return el(") == 1 and 'button("반납"' in loan
    assert loan.index('button("반납"') < loan.index("return el(")
    assert "statusText" not in code
    main = _admin_code("main.js")
    block = main[
        main.index("collection: createCollection({") : main.index("members: createMembers({")
    ]
    assert "mode" not in block and "imports: createImports({" in block
    html = ADMIN_INDEX.read_text(encoding="utf-8")
    assert "한 권 직접 넣기" not in _text_of(_block_of(html, "panel-collection"))


def test_kiosk_login_dialog_element():
    """[web-ui] 작은 창의 공통 동작 / 창 요소(이용자): 회원 로그인은 창 요소 안에 있다.

    제목 "회원 로그인", 휴대폰 번호 칸, [로그인], 결과 줄, 조용한 [닫기]가 있고 대출·반납 칸 밖이다.
    """
    html = INDEX.read_text(encoding="utf-8")
    tag = _tag(html, "login-dialog")
    assert tag.startswith("<dialog") and "dialog" in _classes(tag)
    block = _block_of(html, "login-dialog")
    _dialog_head_ok(block, "회원 로그인")
    for element_id in ("login-form", "in-phone", "login-submit", "login-result"):
        assert f'id="{element_id}"' in block, element_id
    assert ">로그인</button>" in block.replace("\n", "").replace(" ", "")
    for other in ("loan-dialog", "request-dialog"):
        assert 'id="in-phone"' not in _block_of(html, other)
    assert 'id="label-phone"' not in html


def test_kiosk_login_dialog_flow():
    """[web-ui] 이용자 화면의 번호 로그인 / 로그인 창: 로그인은 공통 창 도우미로 열고 닫는다.

    성공하면 번호를 지우고 창을 닫은 뒤 기다리는 동작을 잇는다. 닫으면 기다리는 동작을 버린다.
    화면을 비우는 reset은 세 창을 모두 닫는다.
    """
    code = _code(ACTIONS_JS)
    assert 'from "../shared/dialog.js"' in code and "createDialog({" in code
    assert "showModal" not in code and "showModal" not in _code(LOAN_DESK_JS)
    ask = _function(code, "askLogin")
    assert "loginDialog.open(" in ask and "pending = next;" in ask
    login = _function(code, "sendLogin")
    order = [
        login.index("await ui.member.login("),
        login.index('ui.login.phone.value = ""'),
        login.index("const next = pending;"),
        login.index("loginDialog.close();"),
        login.index("if (next) next();"),
    ]
    assert order == sorted(order), login
    closing = _function(code, "resetLogin")
    assert "pending = null;" in closing and 'ui.login.phone.value = ""' in closing
    reset = code[code.index("reset: ") :].split("\n")[0]
    assert "resetEverything" in reset
    everything = _function(code, "resetEverything")
    for call in ("loginDialog.close();", "requestDialog.close();", "loanDesk.close();"):
        assert call in everything, call
    # 화면을 비우는 길(resetAll)이 actions.reset을 부른다
    reset_all = _code(LIBRARIAN_MAIN)
    reset_all = reset_all[reset_all.index("function resetAll(") :].split("\n}\n")[0]
    assert "actions.reset();" in reset_all


# 채팅 입력칸의 보내기 아이콘, 직원 로그인 카드(polish-ui-dialogs)

CHAT_SENDS = {
    # 화면: (HTML, 입력칸 묶음 id, 입력칸 id, 보내기 버튼 id)
    "librarian": (INDEX, "composer-field", "input", "send"),
    "admin": (ADMIN_INDEX, "chat-field", "chat-input", "chat-send"),
}


@pytest.mark.parametrize("screen", list(CHAT_SENDS))
def test_chat_send_icon(screen: str):
    """[web-ui] 채팅 입력칸의 보내기 아이콘 / 버튼 이름과 글자: 입력칸 묶음 안의 아이콘 버튼이다.

    보이는 글자가 없고 읽기 프로그램용 이름이 "보내기"이며 아이콘은 문서 안의 그림이다.
    """
    html_path, field_id, input_id, send_id = CHAT_SENDS[screen]
    html = html_path.read_text(encoding="utf-8")
    field = _block_of(html, field_id)
    assert f'id="{input_id}"' in field and f'id="{send_id}"' in field
    send = _tag(html, send_id)
    assert 'aria-label="보내기"' in send and 'type="submit"' in send
    block = _block_of(html, send_id)
    assert _text_of(block) == ""
    svg = re.search(r"<svg\b[^>]*>", block)
    assert svg and 'aria-hidden="true"' in svg.group(0)
    assert "currentColor" in block and "http" not in block.replace("http://www.w3.org/2000/svg", "")


def test_chat_send_label_not_rewritten():
    """[web-ui] 채팅 입력칸의 보내기 아이콘 / 버튼 이름과 글자: 버튼 글자를 바꾸지 않는다."""
    librarian = _code(LIBRARIAN_MAIN)
    admin = _admin_code("chat.js")
    assert not re.search(r"\bsend\.(textContent|innerText)", librarian)
    assert not re.search(r"ui\.send\.(textContent|innerText)", admin)


def test_chat_row_inset():
    """[web-ui] 채팅 입력칸의 보내기 아이콘 / 입력칸 줄의 폭: 최대 --chat-w, 가운데, 양옆 여백.

    입력칸은 아이콘 자리만큼 오른쪽 안쪽 여백을 둔다. 두 화면의 말풍선도 --chat-w를 넘지 않는다.
    """
    for path, row, field in (
        (LIBRARIAN_CSS, ".composer", ".field"),
        (ADMIN_CSS, ".chat-form", ".chat-field"),
    ):
        rules = dict(reversed(_css_rules(path)))  # 같은 선택자는 @media 밖의 기본 규칙
        assert re.search(r"padding-inline:\s*var\(--s-\d\)", rules[row]), (path.name, row)
        assert re.search(r"max-width:\s*var\(--chat-w\)", rules[row]), (path.name, row)
        assert re.search(r"margin-inline:\s*auto", rules[row]), (path.name, row)
        assert re.search(r"max-width:\s*var\(--chat-w\)", rules[".bubble"]), path.name
        assert "position: relative" in rules[field], (path.name, field)
        assert re.search(r"padding-right:", rules[f"{field} input"]), (path.name, field)
        icon = rules[f"{field} .send-icon"]
        assert "position: absolute" in icon, (path.name, icon)


def test_empty_blocks_keep_side_inset():
    """[web-ui] 가운데 대화 칸 / 스크롤 막대 자리: 시작 거리와 대화 줄의 글은 안쪽 여백으로 모은다.

    뒤에 오는 규칙이 `padding` 한 줄로 양옆까지 다시 정하면 여백(--chat-inset)이 사라진다.
    """
    for block in (".empty-title", ".empty-more", ".thread"):
        bodies = [
            body
            for selectors, body in _css_rules(LIBRARIAN_CSS)
            if block in [part.strip() for part in selectors.split(",")]
        ]
        assert any("padding-inline: var(--chat-inset)" in body for body in bodies), block
        for body in bodies:
            assert not re.search(r"(?<![\w-])padding(-left|-right)?:", body), (block, body)


def test_librarian_input_height():
    """[web-ui] 채팅 입력칸의 보내기 아이콘 / 이용자 화면 입력칸의 높이: 56px, 안의 버튼 44px.

    관리자 화면의 입력칸(40px 값)과 보내기 버튼(36px)은 그대로다.
    """
    base = dict(reversed(_css_rules(BASE_CSS)))  # 값은 첫 :root에 있다
    assert re.search(r"--h-send:\s*56px", base[":root"])
    assert re.search(r"--h-send-btn:\s*44px", base[":root"])
    assert re.search(r"--h-send:\s*40px", base[".admin"])
    rules = dict(_css_rules(LIBRARIAN_CSS))
    assert "min-height: var(--h-send)" in rules[".field input"]
    for selector in (".field .send-icon", ".scope-toggle"):
        assert "width: var(--h-send-btn)" in rules[selector], selector
        assert "height: var(--h-send-btn)" in rules[selector], selector
    admin = dict(_css_rules(ADMIN_CSS))[".chat-field .send-icon"]
    assert "width: 36px" in admin and "--h-send-btn" not in _css(ADMIN_CSS)


def test_staff_login_card():
    """[web-ui] 직원 로그인 카드 / 카드 구조: 양식과 안내가 카드 하나 안에 있고 가운데에 놓인다.

    CSS에 색 직접 값과 그림자가 없다.
    """
    html = LOGIN_INDEX.read_text(encoding="utf-8")
    card = _block_of(html, "login-card")
    assert "login-card" in _classes(_tag(html, "login-card"))
    for element_id in ("login-form", "login-id", "login-password", "login-submit", "login-error"):
        assert f'id="{element_id}"' in card, element_id
    assert "비밀번호를 저장하지 마세요" in _text_of(card)
    css = _css(PUBLIC / "login" / "login.css")
    rules = dict(_css_rules(PUBLIC / "login" / "login.css"))
    body = rules["body"]
    assert "100dvh" in body and re.search(r"place-items:\s*center|align-items:\s*center", body)
    # 카드 모양은 공통 CSS에 있다(운영자 화면과 같이 씀, polish-screens-feedback)
    box = dict(_css_rules(BASE_CSS))[".login-card"]
    assert "var(--line)" in box and "var(--r-lg)" in box and "var(--card)" in box
    assert "box-shadow" not in css and not COLOR_LITERAL.search(css)
    assert "box-shadow" not in box


# 운영자 화면(add-operator-dashboard)

OPERATOR_DIR = PUBLIC / "operator"
OPERATOR_APIS = {
    "operatorLogin": ("/operator/auth/login", "POST"),
    "operatorLogout": ("/operator/auth/logout", "POST"),
    "operatorMe": ("/operator/auth/me", "GET"),
    "operatorLibraries": ("/operator/libraries", "GET"),
    "operatorCatalog": ("/operator/catalog", "GET"),
    "operatorAgents": ("/operator/agents", "GET"),
    "operatorRefreshPopular": ("/operator/popular-books/refresh", "POST"),
}


def _operator_code() -> str:
    return "\n".join(_code(path) for path in sorted(OPERATOR_DIR.glob("*.js")))


def test_operator_token_key_is_only_the_operator_one():
    """[web-ui] 운영자 화면 내주기와 로그인 / 토큰 키.

    운영자 갈래만 쓰고 직원 키·localStorage·로그인 화면 이동이 없다.
    """
    code = _operator_code()
    assert 'useScreen("operator")' in code
    assert not re.search(r"localStorage|sessionStorage|chaekbang\.|goLogin|requireRole", code)
    assert "/ui/login/" not in code
    assert "/ui/login/" not in OPERATOR_INDEX.read_text(encoding="utf-8")
    api = _code(API_JS)
    assert 'if (screen === "operator") return sessionStorage.getItem(OPERATOR_TOKEN_KEY)' in api


def test_operator_unauthorized_clears_token_and_shows_login():
    """[web-ui] 운영자 화면 내주기와 로그인 / 401이면 로그인 칸: 키를 지우고 로그인 칸을 보인다."""
    code = _operator_code()
    assert "api.operatorMe()" in code
    handler = code.split('error.kind === "unauthorized"')[1].split("}")[0]
    assert "clearToken()" in handler and "showLogin" in handler


def test_operator_login_shows_server_message():
    """[web-ui] 운영자 화면 내주기와 로그인 / 운영자 로그인의 막힘 문구.

    로그인 실패는 서버 문구가 있으면 그것을, 없을 때만 공통 실패 문구를 보인다.
    """
    code = _operator_code()
    after_login = code.split("api.operatorLogin(")[1]
    handler = after_login.split("catch (error)")[1].split("finally")[0]
    assert "loginError.textContent = error.detail || GENERIC_ERROR;" in handler


def test_operator_login_inputs_disable_autocomplete():
    """[web-ui] 운영자 화면 내주기와 로그인 / 입력칸: 모두 autocomplete="off"다."""
    inputs = re.findall(r"<input[^>]*>", OPERATOR_INDEX.read_text(encoding="utf-8"))
    assert inputs
    for tag in inputs:
        assert 'autocomplete="off"' in tag, tag


def test_operator_screen_calls_only_its_apis():
    """[web-ui] 운영자 화면 내용 / 부르는 API: 로그인·로그아웃·내 정보, 현황 셋, 갱신뿐이다."""
    code = _operator_code()
    assert set(re.findall(r"api\.(\w+)\(", code)) == set(OPERATOR_APIS)
    entries = _api_entries()
    for name, call in OPERATOR_APIS.items():
        assert _entry_calls(entries[name]) == {call}, name
    assert not re.search(r"fetch\(|XMLHttpRequest", code)


def test_operator_screen_has_no_write_buttons():
    """[web-ui] 운영자 화면 내용 / 쓰기 버튼 없음.

    데이터를 바꾸는 버튼은 [최신 인기 도서로 갱신] 하나이고 기간은 고르기 칸이다.
    """
    html = OPERATOR_INDEX.read_text(encoding="utf-8")
    labels = {m.strip() for m in re.findall(r"<button[^>]*>\s*([^<]+?)\s*<", html)}
    assert labels == {"로그인", "새로 고침", "로그아웃", "최신 인기 도서로 갱신"}
    assert 'value="7d"' in html and 'value="30d"' in html
    # 고르기 목록은 기간과 에이전트 칸의 기관 고르기 둘뿐이다(polish-screens-feedback)
    assert set(re.findall(r'<select id="([\w-]+)"', html)) == {"period", "agent-library"}
    code = _operator_code()
    assert not re.search(r"button\(|createElement\(\s*[\"']button", code)


def test_operator_period_and_refresh_reload_all_three():
    """[web-ui] 운영자 화면 내용 / 기간과 새로 고침.

    둘 다 세 현황 API를 다시 부르고 로그아웃은 서버를 부른다.
    """
    code = _operator_code()
    assert re.search(r'period\.addEventListener\("change", load', code)
    assert re.search(r'refresh\.addEventListener\("click", load', code)
    body = code[code.index("async function load") :].split("\n}\n")[0]
    for name in ("operatorLibraries", "operatorCatalog", "operatorAgents"):
        assert f"api.{name}(" in body
    assert "api.operatorLogout()" in code


def test_operator_catalog_shows_commands_but_never_runs_them():
    """[web-ui] 운영자 화면 표시 / 돌릴 명령 안내: 명령 글자가 있고 실행하는 API는 없다."""
    code = _operator_code()
    assert "uv run python scripts/enrich_books.py" in code
    assert "uv run python scripts/embed_books.py --incremental" in code
    assert "official_without_vector" in code and "without_vector" in code


def test_operator_empty_values_and_units():
    """[web-ui] 운영자 화면 표시 / 빈 값과 단위: 빈 값은 –, 비용은 $, 비율은 %, 지연은 초다."""
    code = _operator_code()
    assert 'const EMPTY = "–"' in code
    assert "`$${" in code and "%`" in code and "초`" in code
    for field in ("failure_rate", "available_rate", "latency_p50_ms", "latency_p95_ms", "cost_usd"):
        assert field in code


# 전국 인기 도서 갱신 버튼(add-national-popular-books)


def test_operator_popular_button_locks_while_running():
    """[web-ui] 전국 인기 도서 갱신 버튼 / 누르는 동안, 실패 문구:
    보내기 전에 잠그고 받는 중을 보이며, 끝나면 늘 푼다. 실패하면 서버 문구만 바꾼다."""
    body = _function(_operator_code(), "refreshPopular")
    before, after = body.split("api.operatorRefreshPopular()")
    assert "popularRefresh.disabled = true;" in before and "받는 중이에요" in before
    failed, finished = after.split("catch (error)")[1].split("finally")
    assert "popularMessage.textContent = error.detail || GENERIC_ERROR;" in failed
    assert "popularStatus" not in failed
    assert 'error.kind === "unauthorized"' in failed and "showLogin()" in failed
    assert "popularRefresh.disabled = false;" in finished
    # 버튼은 다시 그리는 서지 칸 밖에 있어 [새로 고침]이 잠금을 풀지 않는다
    html = OPERATOR_INDEX.read_text(encoding="utf-8")
    assert '<div id="catalog"></div>' in html and 'id="popular-refresh"' in html


def test_operator_popular_runs_only_on_click():
    """[web-ui] 전국 인기 도서 갱신 버튼 / 눌렀을 때만: 부르는 곳은 누른 처리 하나뿐이다."""
    code = _operator_code()
    assert code.count("operatorRefreshPopular") == 1
    assert len(re.findall(r"\brefreshPopular\b", code)) == 2  # 정의와 클릭 연결
    assert 'popularRefresh.addEventListener("click", refreshPopular);' in code


def test_operator_popular_line_by_age():
    """[web-ui] 전국 인기 도서 갱신 버튼 / 날짜에 따른 문구"""
    code = _operator_code()
    assert "const POPULAR_OLD_DAYS = 30;" in code
    line = _function(code, "popularLine")
    assert "if (!groups.length)" in line and "아직 받지 않았어요" in line
    assert "days_since > POPULAR_OLD_DAYS" in line and "갱신할 때예요" in line


# 운영자 화면 다듬기(polish-screens-feedback)


def test_operator_login_card_shares_staff_card():
    """[web-ui] 운영자 로그인 카드 / 같은 카드 규칙:
    두 화면이 같은 카드 클래스를 쓰고 운영자 CSS에 카드 규칙이 없다."""
    staff = LOGIN_INDEX.read_text(encoding="utf-8")
    operator = OPERATOR_INDEX.read_text(encoding="utf-8")
    for html in (staff, operator):
        assert "login-card" in _classes(_tag(html, "login-card"))
        card = _block_of(html, "login-card")
        assert (
            'class="login-brand"' in card
            and 'class="send"' in card
            and 'class="login-error"' in card
        )
    assert "운영자 로그인" in _text_of(_block_of(operator, "login-card"))
    base = dict(_css_rules(BASE_CSS))
    for selector in (".login-card", ".login-card input", ".login-card .send", ".login-brand"):
        assert selector in base, selector
    for path in (PUBLIC / "operator" / "operator.css", PUBLIC / "login" / "login.css"):
        for selector, _body in _css_rules(path):
            assert (
                "login-card" not in selector
                and "#login-form" not in selector
                and ".send" not in selector
            ), (
                path.name,
                selector,
            )
    op_css = _css(PUBLIC / "operator" / "operator.css")
    assert "box-shadow" not in op_css and not COLOR_LITERAL.search(op_css)
    # 로그인 칸은 관리자 글자 크기 밖에 있다(직원 로그인과 같은 크기)
    assert '<body class="operator">' in operator
    assert "admin" in _classes(_tag(operator, "board"))


def test_operator_table_headers_align_with_cells():
    """[web-ui] 운영자 현황판 표 정렬 / 머리와 칸의 맞춤:
    첫 열 밖의 머리와 값 칸이 같은 오른쪽 맞춤 클래스를 받는다."""
    maker = _function(_operator_code(), "table")
    assert 'el("th", { text: name, className: align(index) })' in maker
    assert 'el("td", { text: cell, className: align(index) })' in maker
    assert '(index === 0 ? "" : "num")' in maker
    rules = dict(_css_rules(PUBLIC / "operator" / "operator.css"))
    assert "text-align: right" in rules["table.grid th.num, table.grid td.num"]


def test_operator_agent_tables_fixed_layout():
    """[web-ui] 운영자 현황판 표 정렬 / 같은 머리의 표:
    에이전트 표는 고정 열 배치와 정한 첫 열 너비."""
    rules = dict(_css_rules(PUBLIC / "operator" / "operator.css"))
    assert "table-layout: fixed" in rules["table.agent-grid"]
    assert re.search(r"width:\s*\d+px", rules["table.agent-grid th:first-child"])
    code = _operator_code()
    assert 'table(GROUP_HEADERS, rows, "agent-grid")' in code


def test_operator_agent_library_picker():
    """[web-ui] 에이전트 칸의 기관 고르기 /
    처음 그린 에이전트 칸·기관 고르기·새로 고침 뒤·글자로만."""
    html = OPERATOR_INDEX.read_text(encoding="utf-8")
    assert 'aria-label="기관"' in _tag(html, "agent-library")
    code = _operator_code()
    picker = _function(code, "fillLibraryPicker")
    assert 'el("option", { text: "전체 기관"' in picker
    assert 'el("option", { text: lib.name, attrs: { value: String(lib.library_id) } })' in picker
    # 고른 기관이 새 응답에 없으면 전체로
    assert "? keep : ALL_LIBRARIES" in picker
    draw = code[code.index("function drawAgents(") :].split("\n}\n")[0]
    assert "agentsData.libraries.find(" in draw and "api." not in draw
    # 고르기는 다시 그리기만 하고 요청하지 않는다
    assert 'agentLibrary.addEventListener("change", drawAgents);' in code
    assert "innerHTML" not in code and "insertAdjacentHTML" not in code


# 대출·반납 창의 여러 권 처리(polish-screens-feedback)


def _loan_desk() -> str:
    return _code(LOAN_DESK_JS)


def test_loan_desk_exact_accession_only():
    """[web-ui] 대출·반납 창의 여러 권 처리 / 똑같은 등록번호만:
    사본 찾기에서 등록번호가 같은 사본만 고르고, 서명·등록번호·상태 밖의 사본 값을 넣지 않는다."""
    code = _loan_desk()
    exact = code[code.index("export function exactHolding(") :].split("\n}\n")[0]
    assert "item.accession_number === accession" in exact
    assert set(re.findall(r"holding\.(\w+)", exact)) == {"accession_number", "title", "status"}
    for field in (
        "purchase_price",
        "donor",
        "acquisition_type",
        "call_number",
        "shelf_location",
        "missing_fields",
    ):
        assert field not in code, field
    add = _function(code, "add")
    assert "api.holdings(accession, 0, FIND_LIMIT)" in add
    assert "DUPLICATE" in add and "NOT_FOUND" in add
    assert 'const DUPLICATE = "이미 목록에 있어요.";' in code
    assert 'const NOT_FOUND = "등록번호를 확인해 주세요.";' in code
    assert "innerHTML" not in code


def test_loan_desk_sends_one_by_one():
    """[web-ui] 대출·반납 창의 여러 권 처리 / 보내는 경로·한 번에 빌리기·한 번에 반납하기:
    기존 단건 API를 위에서부터 하나씩 await로 부르고 여러 권을 한 요청에 보내지 않는다."""
    code = _loan_desk()
    send = _function(code, "sendAll")
    assert "for (const row of [...rows])" in send
    assert "await api.borrow(row.accession, member.token)" in send
    assert "await api.returnBook(row.accession)" in send
    assert "Promise.all" not in code
    # 빌리기는 로그인 먼저(로그인 뒤 이어서 보냄), 반납은 로그인 없이
    assert 'if (mode === "borrow" && !member.loggedIn)' in send and "askLogin(sendAll);" in send
    # 주 버튼의 글자와 꺼짐
    render = _function(code, "render")
    assert "ui.submit.textContent = `${rows.length}권 ${MODES[mode].verb}`;" in render
    assert "ui.submit.disabled = busy || rows.length === 0;" in render


def test_loan_desk_result_texts():
    """[web-ui] 대출·반납 창의 처리 결과 / 한 번에 빌리기·일부 실패·보내다 회원 세션이 끝남."""
    code = _loan_desk()
    done = _function(code, "doneText")
    assert "반납일은 ${first}이에요." in done and "[...dues].sort()[0]" in done
    assert 'borrow: { verb: "빌리기", done: "빌렸어요" }' in code
    assert 'return: { verb: "반납하기", done: "반납했어요" }' in code
    send = _function(code, "sendAll")
    # 모두 되면 창을 닫고 화면 알림, 남으면 창 안에 문구
    assert "dialog.close();\n      onDone(doneText(sending, done, dues));" in send
    assert "`${done}권 처리했어요. ${LEFT_OVER}`" in send
    assert 'const LEFT_OVER = "남은 책을 확인해 주세요.";' in code
    # 실패한 줄에는 서버 문구, 회원 세션이 끝나면 멈추고 목록을 남긴 채 로그인
    assert "row.error = errorText(error);" in send
    member_lost = send[send.index('error.kind === "member_required"') :]
    assert "break;" in member_lost.split("}")[0]
    assert "onMemberLost();\n      askLogin(sendAll, loginAgain);" in send
    # 화면 알림은 main.js의 showNotice
    assert "onNotice: showNotice," in _code(LIBRARIAN_MAIN)


def test_loan_desk_tab_change_clears_rows():
    """[web-ui] 대출·반납 창의 여러 권 처리 / 탭 바꾸면 비움, 창 닫기(목록을 지움)."""
    code = _loan_desk()
    tabs = code[code.index("for (const tab of ui.tabButtons) {\n    tab.addEventListener") :].split(
        "\n  }\n"
    )[0]
    assert "mode = tab.dataset.mode;" in tabs and "rows = [];" in tabs
    clear = _function(code, "clear")
    assert "rows = [];" in clear and 'ui.input.value = "";' in clear
    assert (
        "createDialog({ dialog: ui.dialog, closeButton: ui.closeButton, onClose: clear })" in code
    )


def test_kiosk_dialogs_use_dialog_helper():
    """[web-ui] 작은 창의 공통 동작 / 창 요소·닫는 길(이용자):
    대출·반납·희망도서 창도 공통 창 도우미로 연다."""
    actions = _code(ACTIONS_JS)
    assert "dialog: ui.request.dialog," in actions and "createLoanDesk({" in actions
    open_request = _function(actions, "openRequest")
    assert "askLogin(openRequest);" in open_request and "requestDialog.open();" in open_request
    main = _code(LIBRARIAN_MAIN)
    for element_id in ("loan-dialog", "loan-close", "request-dialog", "request-close"):
        assert f'$("{element_id}")' in main, element_id


# 어린이 책 토글

SCOPE_JS = PUBLIC / "librarian" / "scope.js"
SCOPE_CHAT_JS = PUBLIC / "librarian" / "chat.js"


def _scope_fn(code: str, name: str) -> str:
    return code[code.index(f"function {name}(") :].split("\n}\n")[0]


def test_scope_toggle_starts_off_and_resets():
    """[web-ui] 어린이 책 토글 / 처음 상태, 새 대화: HTML은 꺼짐이고 비우는 길이 끈다."""
    html = (PUBLIC / "librarian" / "index.html").read_text(encoding="utf-8")
    assert re.search(r'id="scope-toggle"[^>]*aria-pressed="false"', html)
    code = _code(LIBRARIAN_MAIN)
    for name in ("resetAll", "resetChat"):
        assert "scope.reset();" in _scope_fn(code, name), name
    # 회원 로그아웃과 403은 위 두 함수를 거친다
    assert "resetAll(" in _scope_fn(code, "memberLogout")
    assert "resetChat();" in _scope_fn(code, "memberLost")
    assert "scope.setBusy(busy);" in code


def test_scope_toggle_is_memory_only_and_accessible():
    """[web-ui] 어린이 책 토글 / 저장하지 않음, 보조 기술, 켜고 보내기"""
    code = _code(SCOPE_JS)
    assert not re.search(r"localStorage|sessionStorage|indexedDB|document\.cookie", code)
    assert 'setAttribute("aria-pressed"' in code
    # 켜지면 선이 초록으로 바뀌고 굵어진다(색만으로 나타내지 않는다). 채움과 바탕색은 없다
    rules = dict(_css_rules(LIBRARIAN_CSS))
    off, on = rules[".scope-toggle svg"], rules['.scope-toggle[aria-pressed="true"] svg']
    width = re.compile(r"stroke-width:\s*([\d.]+)")
    assert float(width.search(on).group(1)) > float(width.search(off).group(1))
    assert "color: var(--muted)" in rules[".scope-toggle"]
    pressed = rules['.scope-toggle[aria-pressed="true"]']
    assert "color: var(--accent)" in pressed and "background" not in pressed
    assert "fill:" not in on
    assert 'export const SCOPE_NAME = "children";' in code
    assert "turnOn: () => set(true, false)" in code
    assert "apply: (name) => set(name === SCOPE_NAME, true)" in code
    assert "scope: ui.scope.name, scope_auto: ui.scope.auto" in _code(SCOPE_CHAT_JS)


def test_scope_toggle_is_icon_in_field():
    """[web-ui] 어린이 책 토글 / 입력칸 안의 아이콘 버튼: 보내기 앞, 이름 "어린이", 체크 없음."""
    html = INDEX.read_text(encoding="utf-8")
    field = _block_of(html, "composer-field")
    assert field.index('id="input"') < field.index('id="scope-toggle"') < field.index('id="send"')
    assert 'aria-label="어린이"' in _tag(html, "scope-toggle")
    block = _block_of(html, "scope-toggle")
    svg = re.search(r"<svg\b[^>]*>", block)
    assert svg and 'aria-hidden="true"' in svg.group(0) and 'fill="none"' in svg.group(0)
    assert "currentColor" in block and "http" not in block and "✓" not in block
    # 입력칸 아래 줄에는 개인정보 안내만 있다
    below = _block_of(html, "composer").split(field)[1]
    assert _text_of(below) == "이름, 전화번호 같은 개인정보는 적지 마세요."
    assert "<button" not in below


def test_scope_toggle_tooltip():
    """[web-ui] 어린이 책 토글 / 이름표: 마우스나 키보드 초점에서만 보이고 두 번 읽지 않는다."""
    html = INDEX.read_text(encoding="utf-8")
    block = _block_of(html, "scope-toggle")
    assert re.search(r'<span class="scope-tip" aria-hidden="true">어린이</span>', block)
    assert "title=" not in block
    rules = dict(_css_rules(LIBRARIAN_CSS))
    assert "visibility: hidden" in rules[".scope-tip"]
    assert "transition" not in rules[".scope-tip"]
    # 버튼이 자동완성 목록보다 위에 있어야 그 안의 이름표가 가려지지 않는다
    layer = re.compile(r"z-index:\s*(\d+)")
    over, under = (int(layer.search(rules[s]).group(1)) for s in (".scope-toggle", ".suggest"))
    assert over > under
    shown = next(b for s, b in rules.items() if ".scope-toggle:hover .scope-tip" in s)
    assert "visibility: visible" in shown
    assert any(".scope-toggle:focus-visible .scope-tip" in s for s in rules)


def test_scope_event_updates_toggle_with_notice():
    """[web-ui] 자동으로 바뀐 토글 알림 / 자동으로 켜짐, 자동으로 꺼짐"""
    code = SCOPE_CHAT_JS.read_text(encoding="utf-8")
    assert '"어린이 책에서 찾을게요."' in code and '"어린이 책을 빼고 찾을게요."' in code
    assert 'event.name === "scope"' in code
    assert "ui.scope.apply(name);" in code


def test_scope_suggest_button_sends_once():
    """[web-ui] 어린이 책에서 찾기 / 버튼 누르기, 안내가 없는 답"""
    code = _code(SCOPE_CHAT_JS)
    answer = code[code.index("function showAnswer(") :]
    block = answer[answer.index("answer.suggest_scope === SCOPE_NAME") :].split(
        "answer.suggest_book_request"
    )[0]
    assert "if (busy || again.disabled) return;" in block
    assert block.index("again.disabled = true;") < block.index("ui.scope.turnOn();")
    assert block.index("ui.scope.turnOn();") < block.index("sendText(text);")


def test_two_step_topic_follows_scope():
    """[web-ui] 두 단계 결과 / 토글과 아래 단"""
    assert "api.topic(query, signal, ui.scope.name)" in _code(SCOPE_CHAT_JS)
    api = (PUBLIC / "shared" / "api.js").read_text(encoding="utf-8")
    assert 'scope ? `&scope=${encodeURIComponent(scope)}` : ""' in api


# --- 전국 인기 출처 (add-national-popular-books) ---


@pytest.mark.skipif(shutil.which("node") is None, reason="node가 없으면 건너뜀")
def test_popular_source_line():
    """[web-ui] 전국 인기 출처 / 출처 한 줄, 출처가 없는 답 (문구)"""
    source = "국립중앙도서관 도서관 정보나루 (2026년 12월 기준)"
    answers = [{"popular_source": source}, {"popular_source": None}, {}]
    script = (
        f'import {{ popularSourceLine }} from "{SCOPE_CHAT_JS.as_uri()}";'
        f"console.log(JSON.stringify({json.dumps(answers)}.map(popularSourceLine)));"
    )
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True
    )
    assert json.loads(done.stdout) == [f"전국 인기 도서 출처: {source}", None, None]


def test_popular_source_once_under_cards():
    """[web-ui] 전국 인기 출처 / 출처 한 줄 (카드 바로 아래 한 번, 글자로만)"""
    code = _code(SCOPE_CHAT_JS)
    answer = code[code.index("function showAnswer(") :].split("function failed(")[0]
    assert answer.count("popularSourceLine(answer)") == 1
    cards = answer.index('cards(answer.recommendations, "recommend").strip')
    line = answer.index('if (source) reply.append(element("p", "reply-note", source));')
    assert cards < line < answer.index("answer.suggest_scope")
    assert "popular_source" not in _code(CARD_JS)
