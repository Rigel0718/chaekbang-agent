// 운영자 현황판. 로그인·로그아웃·내 정보와 현황 셋을 부른다.
// 데이터를 바꾸는 버튼은 [최신 인기 도서로 갱신] 하나이고, 눌렀을 때만 부른다.
// 토큰은 공통 도우미의 운영자 갈래(sessionStorage)에만 둔다. 직원 토큰은 읽지도 쓰지도 않는다.
import { api, useScreen, getToken, setToken, clearToken, GENERIC_ERROR } from "../shared/api.js";
import { el } from "../shared/dom.js";

useScreen("operator");

const EMPTY = "–";
const PROFILE_NAMES = { librarian: "AI 사서", admin: "AI 도우미" };
const STATUS_NAMES = {
  running: "진행 중",
  completed: "완료",
  repaired: "고쳐서 완료",
  fallback: "고정 답",
  refused: "거절",
  failed: "실패",
  cancelled: "멈춤",
};
const ENRICH_NAMES = { pending: "대기", enriched: "채움", not_found: "못 찾음", mismatch: "불일치" };
const POPULAR_NAMES = { all: "전체", children: "어린이" };
const POPULAR_OLD_DAYS = 30; // 이보다 오래됐으면 갱신할 때라고 알린다
const ENRICH_COMMAND = "uv run python scripts/enrich_books.py";
const EMBED_COMMAND = "uv run python scripts/embed_books.py --incremental";

const loginView = document.getElementById("login-view");
const board = document.getElementById("board");
const form = document.getElementById("login-form");
const loginId = document.getElementById("login-id");
const password = document.getElementById("login-password");
const submit = document.getElementById("login-submit");
const loginError = document.getElementById("login-error");
const period = document.getElementById("period");
const refresh = document.getElementById("refresh");
const logout = document.getElementById("logout");
const operatorId = document.getElementById("operator-id");
const boardError = document.getElementById("board-error");
const range = document.getElementById("range");
const librariesBox = document.getElementById("libraries");
const catalogBox = document.getElementById("catalog");
const popularStatus = document.getElementById("popular-status");
const popularRefresh = document.getElementById("popular-refresh");
const popularMessage = document.getElementById("popular-message");
const agentsBox = document.getElementById("agents");
const agentLibrary = document.getElementById("agent-library");
const ALL_LIBRARIES = "";
// 마지막으로 받은 에이전트 현황. 기관을 고르면 이것으로 다시 그린다(요청 없음)
let agentsData = null;

function count(value) {
  return value === null || value === undefined ? EMPTY : value.toLocaleString("ko-KR");
}

function percent(rate) {
  return rate === null || rate === undefined ? EMPTY : `${(rate * 100).toFixed(1)}%`;
}

function seconds(ms) {
  return ms === null || ms === undefined ? EMPTY : `${(ms / 1000).toFixed(1)}초`;
}

function dollars(value) {
  return value === null || value === undefined ? EMPTY : `$${Number(value).toFixed(3)}`;
}

function day(iso) {
  return iso ? iso.slice(0, 10) : EMPTY;
}

function moment(iso) {
  return iso ? new Date(iso).toLocaleString("ko-KR", { dateStyle: "medium", timeStyle: "short" }) : EMPTY;
}

// 첫 열은 이름(왼쪽), 나머지는 숫자(오른쪽)다. 머리 칸도 같은 맞춤 클래스를 받아 세로로 줄이 맞는다.
// className을 주면 표에 더한다(에이전트 표는 열 너비를 고정해 표끼리 경계가 맞는다).
function table(headers, rows, className = "") {
  const align = (index) => (index === 0 ? "" : "num");
  const head = el("tr", { children: headers.map((name, index) => el("th", { text: name, className: align(index) })) });
  const body = rows.map((cells) =>
    el("tr", { children: cells.map((cell, index) => el("td", { text: cell, className: align(index) })) }),
  );
  return el("table", {
    className: className ? `grid ${className}` : "grid",
    children: [el("thead", { children: [head] }), el("tbody", { children: body })],
  });
}

function showLogin() {
  board.hidden = true;
  loginView.hidden = false;
}

function showBoard() {
  loginView.hidden = true;
  board.hidden = false;
}

function showBoardError(error) {
  boardError.replaceChildren(
    el("div", { className: "alert alert-error", children: [el("p", { text: error.detail || GENERIC_ERROR })] }),
  );
}

function drawLibraries(data) {
  range.textContent = `${data.start_date} ~ ${data.end_date}`;
  if (!data.libraries.length) {
    librariesBox.replaceChildren(el("p", { className: "muted", text: "기관이 없어요." }));
    return;
  }
  const headers = ["기관", "만든 날", "관리자", "키오스크", "책", "회원", "대출", "연체", "실행", "마지막 실행", "마지막 대출"];
  const rows = data.libraries.map((lib) => [
    lib.name,
    day(lib.created_at),
    count(lib.admin_accounts),
    count(lib.kiosk_accounts),
    count(lib.holdings),
    count(lib.members),
    count(lib.loans),
    count(lib.overdue_loans),
    count(lib.runs),
    moment(lib.last_run_at),
    lib.last_loan_on || EMPTY,
  ]);
  librariesBox.replaceChildren(table(headers, rows));
}

function hint(command, text) {
  return el("div", { className: "hint", children: [el("span", { text }), el("code", { text: command })] });
}

// 저장된 전국 인기 순위 한 줄. 두 묶음은 늘 함께 바뀌어 받은 날짜가 같다.
function popularLine(groups) {
  if (!groups.length) return "전국 인기 도서: 아직 받지 않았어요.";
  const counts = groups.map((group) => `${POPULAR_NAMES[group.age_group]} ${count(group.count)}권`).join(", ");
  const line = `전국 인기 도서: ${counts} · ${groups[0].received_on}에 받음`;
  return groups[0].days_since > POPULAR_OLD_DAYS
    ? `${line} (${groups[0].days_since}일 지났어요. 갱신할 때예요)`
    : line;
}

// 20초 안팎 걸린다. 버튼은 #catalog 밖에 있어 [새로 고침]으로 다시 그려도 잠긴 채로 있다.
async function refreshPopular() {
  popularRefresh.disabled = true;
  popularMessage.textContent = "받는 중이에요. 1분쯤 걸릴 수 있어요.";
  try {
    popularStatus.textContent = popularLine(await api.operatorRefreshPopular());
    popularMessage.textContent = "새로 받았어요.";
  } catch (error) {
    popularMessage.textContent = error.detail || GENERIC_ERROR;
    if (error.kind === "unauthorized") {
      clearToken();
      showLogin();
    }
  } finally {
    popularRefresh.disabled = false;
  }
}

function drawCatalog(data) {
  popularStatus.textContent = popularLine(data.popular_books);
  const notes = [];
  const pending = data.libraries.reduce((sum, lib) => sum + (lib.enrichment.pending || 0), 0);
  const missing =
    data.official_without_vector + data.libraries.reduce((sum, lib) => sum + lib.without_vector, 0);
  if (pending > 0) notes.push(hint(ENRICH_COMMAND, `서지 채움을 기다리는 책이 ${pending}권 있어요. 운영자 PC에서 돌려 주세요.`));
  if (missing > 0) notes.push(hint(EMBED_COMMAND, `벡터가 없는 책이 ${missing}권 있어요. 운영자 PC에서 돌려 주세요.`));
  const headers = ["기관", "기관 도서", ...Object.values(ENRICH_NAMES), "벡터 없음"];
  const rows = data.libraries.map((lib) => [
    lib.name,
    count(lib.library_books),
    ...Object.keys(ENRICH_NAMES).map((key) => count(lib.enrichment[key] ?? 0)),
    count(lib.without_vector),
  ]);
  catalogBox.replaceChildren(
    el("p", { text: `공식 서지 ${count(data.official_books)}권, 벡터 없음 ${count(data.official_without_vector)}권` }),
    ...notes,
    table(headers, rows),
  );
}

function groupRow(label, group) {
  const failures = `${count(group.failure_count)} (${percent(group.failure_rate)})`;
  const cost = group.unpriced_run_count
    ? `${dollars(group.cost_usd)} (가격 없음 ${group.unpriced_run_count})`
    : dollars(group.cost_usd);
  return [
    label,
    count(group.run_count),
    failures,
    count(group.error_run_count),
    seconds(group.latency_p50_ms),
    seconds(group.latency_p95_ms),
    count(group.tokens.input),
    count(group.tokens.output),
    cost,
  ];
}

const GROUP_HEADERS = ["", "실행", "실패", "오류 있는 실행", "중앙값", "p95", "입력 토큰", "출력 토큰", "추정 비용"];

function statusLine(group) {
  return Object.entries(STATUS_NAMES)
    .map(([key, name]) => `${name} ${count(group.status_counts[key] ?? 0)}`)
    .join(" · ");
}

function extraLine(group) {
  if (group.recommendation) {
    return `추천 노출 ${count(group.recommendation.shown_count)}번, 대출 가능 ${percent(group.recommendation.available_rate)}`;
  }
  if (group.unsupported_counts) {
    const parts = Object.entries(group.unsupported_counts).map(([kind, n]) => `${kind} ${count(n)}`);
    return `못 하는 분석: ${parts.length ? parts.join(", ") : EMPTY}`;
  }
  return "";
}

function agentTable(rows) {
  return el("div", { className: "table-wrap", children: [table(GROUP_HEADERS, rows, "agent-grid")] });
}

function groupRows(groups) {
  return groups.map((group) => groupRow(PROFILE_NAMES[group.profile] || group.profile, group));
}

// 기관 고르기 목록을 응답의 기관 순서로 다시 채운다. 고른 기관이 새 응답에 없으면 "전체 기관"으로 돌아간다.
function fillLibraryPicker(libraries) {
  const keep = agentLibrary.value;
  agentLibrary.replaceChildren(
    el("option", { text: "전체 기관", attrs: { value: ALL_LIBRARIES } }),
    ...libraries.map((lib) => el("option", { text: lib.name, attrs: { value: String(lib.library_id) } })),
  );
  agentLibrary.value = libraries.some((lib) => String(lib.library_id) === keep) ? keep : ALL_LIBRARIES;
}

// "전체" 표와 프로필별 한 줄은 늘 보이고, 기관 표는 고른 기관 하나만 보인다.
function drawAgents() {
  if (!agentsData) return;
  const blocks = [el("h3", { text: "전체" }), agentTable(groupRows(agentsData.profiles))];
  for (const group of agentsData.profiles) {
    blocks.push(
      el("p", {
        className: "muted",
        text: `${PROFILE_NAMES[group.profile] || group.profile}: ${statusLine(group)} / ${extraLine(group)}`,
      }),
    );
  }
  const chosen = agentsData.libraries.find((lib) => String(lib.library_id) === agentLibrary.value);
  if (chosen) blocks.push(el("h3", { text: chosen.name }), agentTable(groupRows(chosen.profiles)));
  agentsBox.replaceChildren(...blocks);
}

function setAgents(data) {
  agentsData = data;
  fillLibraryPicker(data.libraries);
  drawAgents();
}

async function load() {
  boardError.replaceChildren();
  try {
    const [libraries, catalog, agents] = await Promise.all([
      api.operatorLibraries(period.value),
      api.operatorCatalog(),
      api.operatorAgents(period.value),
    ]);
    drawLibraries(libraries);
    drawCatalog(catalog);
    setAgents(agents);
  } catch (error) {
    if (error.kind === "unauthorized") {
      clearToken();
      showLogin();
      return;
    }
    showBoardError(error);
  }
}

async function open() {
  if (!getToken()) return showLogin();
  try {
    const me = await api.operatorMe();
    operatorId.textContent = me.login_id;
  } catch (error) {
    if (error.kind === "unauthorized") {
      clearToken();
      return showLogin();
    }
    showLogin();
    loginError.textContent = error.detail || GENERIC_ERROR;
    loginError.hidden = false;
    return;
  }
  showBoard();
  await load();
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  loginError.hidden = true;
  submit.disabled = true;
  try {
    const result = await api.operatorLogin(loginId.value.trim(), password.value);
    setToken(result.token);
    password.value = "";
    await open();
  } catch (error) {
    loginError.textContent = error.detail || GENERIC_ERROR;
    loginError.hidden = false;
  } finally {
    submit.disabled = false;
  }
});

period.addEventListener("change", load);
agentLibrary.addEventListener("change", drawAgents);
refresh.addEventListener("click", load);
popularRefresh.addEventListener("click", refreshPopular);
logout.addEventListener("click", async () => {
  try {
    await api.operatorLogout();
  } catch {
    // 서버에서 끊지 못해도 이 화면의 토큰은 지운다
  }
  clearToken();
  operatorId.textContent = "";
  showLogin();
});

open();
