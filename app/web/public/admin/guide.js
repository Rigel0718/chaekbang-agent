// [도서관 안내] 위 칸: 도서관 안내 고치기. 들어올 때마다 GET /library/guide로 양식 전체를 채우고,
// [저장]은 양식 전체를 PUT /library/guide로 보낸다. 서버가 전체를 바꾸므로(보내지 않은 운영 시간·항목은 지움)
// 부분 본문을 만들 길을 두지 않는다. 읽은 값의 변수 이름 guide·day·span·entry는 응답(GuideRead)에만 쓴다.
// 기본 정보의 대출 기간은 기관 정보(GET /library)의 default_loan_days다. 안내를 저장한 뒤 바뀌었을 때만
// PATCH /library에 그 값 하나를 보낸다(이름·운영 방식은 읽지도 보내지도 않는다).
import { api, GENERIC_ERROR } from "../shared/api.js";
import { button, el } from "../shared/dom.js";

// 서버 스키마(GuideUpdate)의 상한과 같다(테스트가 비교한다). 연락처 30자는 HTML의 maxlength에 있다.
const MAX_SPANS_PER_DAY = 4;
const MAX_ENTRIES = 50;
const TITLE_MAX = 50;
const BODY_MAX = 500;

const KINDS = [
  ["facility", "시설"],
  ["rule", "이용 규칙"],
  ["notice", "알림"],
];
const OFF_DAY = "쉬는 날";
const NEW_OPENS = "10:00";
const NEW_CLOSES = "18:00";
const SAVED = "저장했어요.";
const ORDER_ERROR = "여는 시각이 닫는 시각보다 앞이어야 해요.";
const OVERLAP_ERROR = "같은 요일의 운영 시간이 겹쳐요.";
const ENTRY_ERROR = "이용 안내의 제목과 내용을 채워 주세요.";
const LOAN_DAYS_ERROR = "대출 기간은 1 이상의 날수로 넣어 주세요.";
const GUIDE_ONLY_SAVED = "안내는 저장했어요.";
const LOAN_DAYS_FAILED = "대출 기간은 저장하지 못했어요. 잠시 뒤 다시 해 주세요.";

// 응답의 HH:MM:SS를 시각 칸의 HH:MM으로
function clock(value) {
  return value.slice(0, 5);
}

function timeInput(value, label) {
  const input = el("input", { attrs: { type: "time", required: "", "aria-label": label, autocomplete: "off" } });
  input.value = value;
  return input;
}

// ui: { form, contact, loanLimit, loanDays, holidays, due, hours, entries, addEntry, error, submit, saved, onUnauthorized() }
export function createGuide(ui) {
  let view = 0; // 들어올 때마다 늘어난다. 늦게 온 응답을 버린다.
  let dayRows = []; // { weekday, label, list, add, parts: [{ row, opens, closes }] }
  let entryRows = []; // { row, kind, title, body }
  let savedLoanDays = null; // 서버에 있는 대출 기간(읽은 값, 저장하면 새 값)

  function fail(error) {
    if (error.kind === "unauthorized") return ui.onUnauthorized();
    ui.error.textContent = error.detail || GENERIC_ERROR;
  }

  // 요일 줄의 구간 목록을 다시 그린다. 구간이 없으면 "쉬는 날", 하루 상한이면 [시간 추가]를 끈다.
  function drawDay(row) {
    if (row.parts.length) row.list.replaceChildren(...row.parts.map((part) => part.row));
    else row.list.replaceChildren(el("p", { className: "muted guide-off", text: OFF_DAY }));
    row.add.disabled = row.parts.length >= MAX_SPANS_PER_DAY;
  }

  function addPart(row, opens, closes) {
    const part = {
      opens: timeInput(opens, `${row.label}요일 여는 시각`),
      closes: timeInput(closes, `${row.label}요일 닫는 시각`),
    };
    const remove = button(
      "삭제",
      () => {
        row.parts = row.parts.filter((other) => other !== part);
        drawDay(row);
      },
      "btn btn-quiet danger",
    );
    part.row = el("div", { className: "guide-span", children: [part.opens, el("span", { text: "–" }), part.closes, remove] });
    row.parts.push(part);
  }

  function dayRow(day) {
    const row = { weekday: day.weekday, label: day.weekday_label, parts: [] };
    row.list = el("div", { className: "guide-spans" });
    row.add = button("시간 추가", () => {
      const last = row.parts[row.parts.length - 1];
      addPart(row, last ? last.closes.value : NEW_OPENS, NEW_CLOSES);
      drawDay(row);
    });
    for (const span of day.spans) addPart(row, clock(span.opens_at), clock(span.closes_at));
    drawDay(row);
    const name = el("span", { className: "guide-day-name", text: `${day.weekday_label}요일` });
    return { row, node: el("div", { className: "guide-day", children: [name, row.list, row.add] }) };
  }

  function syncEntryAdd() {
    ui.addEntry.disabled = entryRows.length >= MAX_ENTRIES;
  }

  function addEntryRow(kind, title, body) {
    const item = {
      kind: el("select", { attrs: { "aria-label": "종류" }, children: KINDS.map(([value, text]) => el("option", { text, attrs: { value } })) }),
      title: el("input", { attrs: { type: "text", maxlength: String(TITLE_MAX), placeholder: "제목", "aria-label": "제목", autocomplete: "off" } }),
      body: el("textarea", { attrs: { maxlength: String(BODY_MAX), rows: "2", placeholder: "내용", "aria-label": "내용", autocomplete: "off" } }),
    };
    item.kind.value = kind;
    item.title.value = title;
    item.body.value = body;
    const remove = button(
      "삭제",
      () => {
        entryRows = entryRows.filter((other) => other !== item);
        item.row.remove();
        syncEntryAdd();
      },
      "btn btn-quiet danger",
    );
    item.row = el("div", { className: "guide-entry", children: [item.kind, item.title, remove, item.body] });
    entryRows.push(item);
    ui.entries.append(item.row);
    syncEntryAdd();
  }

  // 읽은 안내(또는 저장 응답)로 양식 전체를 채운다
  function fill(guide) {
    ui.contact.value = guide.contact_phone ?? "";
    ui.loanLimit.value = guide.loan_limit ?? "";
    ui.holidays.value = String(guide.closed_on_public_holidays);
    ui.due.value = guide.due_on_closed_day;
    const days = guide.weekly_hours.map(dayRow);
    dayRows = days.map((made) => made.row);
    ui.hours.replaceChildren(...days.map((made) => made.node));
    entryRows = [];
    ui.entries.replaceChildren();
    for (const entry of guide.entries) addEntryRow(entry.kind, entry.title, entry.body);
    syncEntryAdd();
  }

  // 양식 전체로 GuideUpdate 본문을 만든다. 운영 시간과 항목은 늘 모두 보낸다.
  function formBody() {
    return {
      contact_phone: ui.contact.value.trim() || null,
      loan_limit: ui.loanLimit.value.trim() ? Number(ui.loanLimit.value) : null,
      closed_on_public_holidays: ui.holidays.value === "true",
      due_on_closed_day: ui.due.value,
      hours: dayRows.flatMap((row) =>
        row.parts.map((part) => ({ weekday: row.weekday, opens_at: part.opens.value, closes_at: part.closes.value })),
      ),
      entries: entryRows.map((item) => ({ kind: item.kind.value, title: item.title.value.trim(), body: item.body.value.trim() })),
    };
  }

  // 보내기 전 세 확인. 걸리면 해요체 문구, 없으면 null. 시각은 HH:MM 글자라 글자 비교가 시각 비교다.
  function check(body) {
    if (body.hours.some((item) => item.opens_at >= item.closes_at)) return ORDER_ERROR;
    for (const row of dayRows) {
      const sorted = body.hours.filter((item) => item.weekday === row.weekday).sort((a, b) => (a.opens_at < b.opens_at ? -1 : 1));
      if (sorted.some((item, i) => i > 0 && sorted[i - 1].closes_at > item.opens_at)) return OVERLAP_ERROR;
    }
    if (body.entries.some((item) => !item.title || !item.body)) return ENTRY_ERROR;
    return null;
  }

  async function save() {
    ui.saved.textContent = "";
    const body = formBody();
    const problem = check(body);
    if (problem) {
      ui.error.textContent = problem;
      return;
    }
    const loanDays = Number(ui.loanDays.value);
    if (!(Number.isInteger(loanDays) && loanDays >= 1)) {
      ui.error.textContent = LOAN_DAYS_ERROR;
      return;
    }
    ui.error.textContent = "";
    ui.submit.disabled = true;
    // 안내 먼저. 실패하면 대출 기간은 보내지 않는다.
    try {
      const saved = await api.updateGuide(body);
      fill(saved);
    } catch (error) {
      ui.submit.disabled = false;
      fail(error);
      return;
    }
    if (loanDays !== savedLoanDays) {
      try {
        await api.updateLibrary({ default_loan_days: loanDays });
        savedLoanDays = loanDays;
      } catch (error) {
        ui.submit.disabled = false;
        if (error.kind === "unauthorized") return ui.onUnauthorized();
        // 안내만 저장됐다. 대출 기간 칸 값은 그대로 둔다.
        ui.saved.textContent = GUIDE_ONLY_SAVED;
        ui.error.textContent = LOAN_DAYS_FAILED;
        return;
      }
    }
    ui.submit.disabled = false;
    ui.saved.textContent = SAVED;
  }

  // 읽어 채우기 전에는 [저장]·[항목 추가]를 끈다(빈 양식이 안내를 지우지 않게)
  async function load() {
    view += 1;
    const mine = view;
    ui.submit.disabled = true;
    ui.addEntry.disabled = true;
    ui.error.textContent = "";
    ui.saved.textContent = "";
    dayRows = [];
    entryRows = [];
    ui.loanDays.value = "";
    ui.entries.replaceChildren();
    ui.hours.replaceChildren(el("span", { className: "skeleton-line" }), el("span", { className: "skeleton-line" }));
    try {
      const [guide, library] = await Promise.all([api.guide(), api.library()]);
      if (mine !== view) return;
      fill(guide);
      savedLoanDays = library.default_loan_days;
      ui.loanDays.value = String(savedLoanDays);
      ui.submit.disabled = false;
    } catch (error) {
      if (mine !== view) return;
      ui.hours.replaceChildren();
      fail(error);
    }
  }

  ui.addEntry.addEventListener("click", () => {
    addEntryRow(KINDS[0][0], "", "");
    entryRows[entryRows.length - 1].title.focus();
  });
  ui.form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!ui.submit.disabled) save();
  });

  return { show: load };
}
