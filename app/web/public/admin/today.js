// [오늘] 탭: 할 일 줄 셋과 오늘 운영. 탭에 들어올 때마다 서버에서 다시 읽는다.
// 회원 값이 든 응답(희망도서, 대출 목록)에서는 수와 신청 날짜만 읽는다(테스트가 본다).
// 오늘의 연체 목록은 승인한 양식이 있는지(409인지)만 본다.
// 운영 방식은 main.js가 한 번 읽어 넘긴다. 이 파일은 기관 정보의 운영 방식 필드를 읽지 않는다.
import { api, GENERIC_ERROR } from "../shared/api.js";
import { button, el } from "../shared/dom.js";
import { alertBox, skeletonItems } from "./ui.js";

const KIND_NAMES = { curations: "큐레이션", templates: "연체 안내 양식", purchases: "구매 요청서" };
const IMPORT_STATUS = { preview: "미리 보기", applied: "적용함" };
const WEEKDAYS = ["일", "월", "화", "수", "목", "금", "토"];
const DAY_MS = 24 * 60 * 60 * 1000;
const NO_HOURS = "운영 시간을 등록하지 않았어요.";
const CLOSED_TODAY = "오늘은 휴관이에요.";

// 날짜만 있는 값(YYYY-MM-DD)은 그 지역 날짜로 읽는다
function localDate(value) {
  return /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(`${value}T00:00:00`) : new Date(value);
}

function monthDay(value) {
  const date = localDate(value);
  return `${date.getMonth() + 1}월 ${date.getDate()}일`;
}

function dayHead(date) {
  return `${date.getMonth() + 1}월 ${date.getDate()}일 ${WEEKDAYS[date.getDay()]}요일`;
}

// 오늘부터 며칠 전인지(브라우저 날짜로 센다)
function daysAgo(value) {
  const start = (date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  return Math.max(0, Math.round((start(new Date()) - start(localDate(value))) / DAY_MS));
}

function clock(value) {
  return value.slice(0, 5);
}

// ui: { date, list, hours, edit, chat, mode(), enabledKinds(), onPendingCount(n), onUnauthorized() }
export function createToday(ui) {
  let view = 0; // 들어올 때마다 늘어난다. 늦게 온 응답을 버린다.

  function go(tab) {
    location.hash = tab;
  }

  // 할 일 줄 하나. count가 0이면 흐린 빈 문구, null이면 숫자가 아닌 줄(채운 버튼 후보가 아님)
  function todoRow({ count, number, title, sub, empty, tab, label }) {
    const done = count === 0;
    const action = button(label, () => go(tab));
    const what = el("div", { className: "todo-what", children: [el("p", { className: "todo-title", text: done ? empty : title })] });
    if (sub && !done) what.append(el("p", { className: "todo-sub", text: sub }));
    const shown = number !== undefined ? number : String(count);
    const item = el("li", {
      className: done ? "todo-row is-done" : "todo-row",
      children: [el("span", { className: number !== undefined ? "todo-n todo-n-text" : "todo-n", text: shown }), what, action],
    });
    return { count, item, action };
  }

  function noteRow(box) {
    return { count: null, item: el("li", { className: "todo-row todo-note", children: [box] }), action: null };
  }

  async function approvalsRow() {
    const kinds = ui.enabledKinds();
    const lists = await Promise.all(kinds.map((kind) => api.approvalPending(kind)));
    const counts = kinds.map((kind, i) => [kind, lists[i].length]);
    const total = counts.reduce((sum, [, n]) => sum + n, 0);
    ui.onPendingCount(total);
    const sub = counts
      .filter(([, n]) => n > 0)
      .map(([kind, n]) => `${KIND_NAMES[kind]} ${n}`)
      .join(" · ");
    return todoRow({ count: total, title: "승인할 초안", sub, empty: "승인할 초안이 없어요.", tab: "approvals", label: "승인 목록" });
  }

  async function requestsRow() {
    const requests = await api.bookRequests(0, 1);
    const latest = requests.items.length ? requests.items[0].created_at : null;
    return todoRow({
      count: requests.total,
      title: "처리 전 희망도서",
      sub: latest ? `최근 신청 ${monthDay(latest)}` : "",
      empty: "처리 전 희망도서가 없어요.",
      tab: "requests",
      label: "희망도서",
    });
  }

  // 승인한 연체 안내 양식이 없으면(409) 서버 문구와 [AI 도우미]의 경고 줄. 있거나 다른 실패면 줄 없음.
  async function templateNote() {
    try {
      await api.overdueToday();
      return null;
    } catch (error) {
      if (error.kind === "unauthorized") throw error;
      if (error.kind !== "conflict") return null; // 연체 수는 이미 보였다
      const chat = button("AI 도우미", () => go("chat"));
      return noteRow(alertBox(error.detail || GENERIC_ERROR, { warn: true, action: chat }));
    }
  }

  // 연체 수는 대출 목록의 total(양식과 상관없이). 연체가 있을 때만 양식을 확인해 경고 줄을 따로 더한다.
  async function overdueRow() {
    const loans = await api.overdueLoanCount();
    const row = todoRow({ count: loans.total, title: "오늘 연체", empty: "연체 중인 대출이 없어요.", tab: "overdue", label: "오늘의 연체" });
    if (loans.total > 0) {
      const note = await templateNote();
      if (note) return [row, note];
    }
    return row;
  }

  async function importsRow() {
    const imports = await api.importList(1);
    const record = imports.items[0];
    if (!record) {
      return todoRow({ count: null, number: "", title: "아직 가져온 파일이 없어요.", tab: "collection", label: "도서 목록" });
    }
    const at = record.applied_at || record.created_at;
    const days = daysAgo(at);
    return todoRow({
      count: null,
      number: days === 0 ? "오늘" : `${days}일 전`,
      title: `마지막 가져오기 ${monthDay(at)}`,
      sub: `${record.filename} · ${IMPORT_STATUS[record.status] || record.status}`,
      tab: "collection",
      label: "도서 목록",
    });
  }

  function thirdRow() {
    const mode = ui.mode();
    if (mode === "internal") return overdueRow();
    if (mode === "external") return importsRow();
    return null; // 기관 정보를 읽지 못했다
  }

  // 수가 1 이상인 첫 줄의 버튼만 채운 버튼이다
  function markPrimary(rows) {
    const first = rows.find((row) => row.action && row.count !== null && row.count > 0);
    for (const row of rows) {
      if (row.action) row.action.className = row === first ? "primary" : "btn";
    }
  }

  function showHours(guide) {
    const today = guide.today;
    ui.date.textContent = dayHead(localDate(today.date));
    if (!guide.registered || today.status === "unknown") {
      ui.hours.replaceChildren(el("p", { className: "muted", text: NO_HOURS }));
      return;
    }
    const nodes = [];
    if (today.status === "open") {
      const hours = el("p", { className: "hours-now", text: today.spans.map((span) => `${clock(span.opens_at)}–${clock(span.closes_at)}`).join(", ") });
      if (today.open_now) hours.append(" ", el("span", { className: "status available", text: "운영 중" }));
      nodes.push(hours);
    } else {
      nodes.push(el("p", { className: "hours-now", text: CLOSED_TODAY }));
      if (today.closed_reason) nodes.push(el("p", { className: "muted", text: today.closed_reason }));
    }
    const week = guide.next_days.map((day, index) => {
      const classes = ["day"];
      if (index === 0) classes.push("is-today");
      if (day.status === "closed") classes.push("is-closed");
      return el("span", { className: classes.join(" "), text: WEEKDAYS[localDate(day.date).getDay()], attrs: { title: day.label } });
    });
    nodes.push(el("div", { className: "week", children: week }));
    const closed = guide.next_days.filter((day) => day.status === "closed");
    if (closed.length) nodes.push(el("p", { className: "muted", text: `휴관: ${closed.map((day) => day.label).join(", ")}` }));
    ui.hours.replaceChildren(...nodes);
  }

  async function load() {
    view += 1;
    const mine = view;
    ui.date.textContent = dayHead(new Date());
    ui.list.replaceChildren(...skeletonItems());
    ui.hours.replaceChildren(el("span", { className: "skeleton-line" }), el("span", { className: "skeleton-line" }));
    const jobs = [approvalsRow(), requestsRow(), thirdRow()].filter(Boolean);
    const [results, guide] = await Promise.all([Promise.allSettled(jobs), Promise.allSettled([api.guide()])]);
    if (mine !== view) return;
    const failures = [...results, ...guide].filter((result) => result.status === "rejected");
    if (failures.some((result) => result.reason.kind === "unauthorized")) return ui.onUnauthorized();
    // 연체 줄은 경고 줄과 함께 둘일 수 있다
    const rows = results.flatMap((result) =>
      result.status === "fulfilled" ? result.value : noteRow(alertBox(result.reason.detail || GENERIC_ERROR)),
    );
    markPrimary(rows);
    ui.list.replaceChildren(...rows.map((row) => row.item));
    if (guide[0].status === "fulfilled") showHours(guide[0].value);
    else ui.hours.replaceChildren(alertBox(guide[0].reason.detail || GENERIC_ERROR));
  }

  ui.chat.addEventListener("click", () => go("chat"));
  ui.edit.addEventListener("click", () => go("guide"));

  return { show: load };
}
