// 회원 탭: 목록과 찾기·정렬, 등록(회원번호는 비우면 서버가 매김), 이름·휴대폰 번호 고치기, 삭제,
// 줄을 누르면 회원 한 명의 지금 이용(대출 중인 책, 처리 전 희망도서). 회원 값은 화면 메모리에만 두고
// 탭에 들어올 때마다 비우고 서버에서 다시 읽는다. 운영 방식은 main.js가 넘긴다.
import { api, GENERIC_ERROR } from "../shared/api.js";
import { button, el } from "../shared/dom.js";
import { attachPhoneInput, formatPhone } from "../shared/phone.js";
import { alertBox, emptyLine, skeletonItems, skeletonTable } from "./ui.js";

const PAGE = 20;
const INVALID_INPUT = "입력한 값을 확인해 주세요.";
const DELETE_CONFIRM = "이 회원을 삭제할까요?";
const NEED_PHONE = "휴대폰 번호를 넣어 주세요.";
const REGISTERED = (number) => `회원번호 ${number}로 등록했어요.`;
const NO_LOANS = "대출 중인 책이 없어요.";
const NO_REQUESTS = "처리 전 희망도서가 없어요.";
// 서버 정렬 값(MemberSort)과 이름. 연체 먼저는 자체 대출 기관만 고른다.
const SORTS = [
  ["number", "회원번호 순"],
  ["recent", "최근 등록 순"],
  ["overdue", "연체 먼저"],
];

function message(error) {
  if (error.detail) return error.detail;
  return error.kind === "invalid" ? INVALID_INPUT : GENERIC_ERROR;
}

function textInput(value, label, type = "text") {
  const input = el("input", { attrs: { type, "aria-label": label, autocomplete: "off" } });
  input.value = value;
  return input;
}

// 등록일(시각 값)은 그 지역 날짜로
function registeredOn(value) {
  return new Date(value).toLocaleDateString("ko-KR", { dateStyle: "medium" });
}

// 날짜만 있는 값(YYYY-MM-DD)은 그 지역 날짜로 읽어 "12월 4일"
function monthDay(value) {
  const date = /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(`${value}T00:00:00`) : new Date(value);
  return `${date.getMonth() + 1}월 ${date.getDate()}일`;
}

function lateBadge(text) {
  return el("span", { className: "status-badge is-late", text });
}

// ui: index.html의 회원 요소들, mode(), onUnauthorized()
export function createMembers(ui) {
  const internal = ui.mode() === "internal";
  const COLUMNS = internal
    ? ["회원번호", "이름", "휴대폰 번호", "대출 중", "등록일", ""]
    : ["회원번호", "이름", "휴대폰 번호", "등록일", ""];
  let query = "";
  let offset = 0;
  let view = 0; // 목록을 새로 읽으면 늘어난다. 늦게 온 응답을 버린다.
  let body = null;
  let opened = null; // 펼친 회원 한 명: { id, detail }
  let activityView = 0; // 펼칠 때마다 늘어난다. 늦게 온 지금 이용 응답을 버린다.

  ui.sort.replaceChildren(
    ...SORTS.filter(([value]) => value !== "overdue" || internal).map(([value, label]) =>
      el("option", { text: label, attrs: { value } }),
    ),
  );

  function fail(error, target = ui.error) {
    if (error.kind === "unauthorized") return ui.onUnauthorized();
    target.textContent = message(error);
  }

  function cells(values) {
    return values.map((value) => el("td", { text: value || "-" }));
  }

  function loanCell(member) {
    const cell = el("td", { text: `${member.active_loans}권` });
    if (member.overdue_loans > 0) cell.append(" ", lateBadge(`연체 ${member.overdue_loans}`));
    return cell;
  }

  function closeActivity() {
    if (!opened) return;
    opened.detail.remove();
    opened.row.classList.remove("is-open");
    opened.row.setAttribute("aria-expanded", "false");
    opened = null;
    activityView += 1;
  }

  function section(title, items, empty) {
    const list = el("ul", { className: "activity-list" });
    list.append(...(items.length ? items : [emptyLine(empty, "li")]));
    return el("div", { className: "activity-part", children: [el("h3", { text: title }), list] });
  }

  function drawActivity(activity, box) {
    const parts = [];
    if (internal) {
      const loans = activity.loans.map((loan) => {
        const line = el("li", {
          className: "activity-line",
          text: `${loan.title} · ${loan.accession_number} · 반납 예정일 ${monthDay(loan.due_on)}`,
        });
        if (loan.overdue_days > 0) line.append(" ", lateBadge(`연체 ${loan.overdue_days}일`));
        return line;
      });
      parts.push(section(`대출 중 ${activity.loans.length}권`, loans, NO_LOANS));
    }
    const requests = activity.book_requests.map((request) => {
      const by = request.author ? ` · ${request.author}` : "";
      return el("li", { className: "activity-line", text: `${request.title}${by} · 신청 ${monthDay(request.created_at)}` });
    });
    parts.push(section(`처리 전 희망도서 ${activity.book_requests.length}건`, requests, NO_REQUESTS));
    box.replaceChildren(...parts);
  }

  async function openActivity(member, row) {
    const opening = !opened || opened.id !== member.id;
    closeActivity();
    if (!opening) return;
    const box = el("div", { className: "activity", children: [el("ul", { className: "list", children: skeletonItems() })] });
    const detail = el("tr", { className: "activity-row", children: [el("td", { attrs: { colspan: String(COLUMNS.length) }, children: [box] })] });
    row.after(detail);
    row.classList.add("is-open");
    row.setAttribute("aria-expanded", "true");
    opened = { id: member.id, row, detail };
    const mine = activityView;
    try {
      const activity = await api.memberActivity(member.id);
      if (mine !== activityView) return;
      drawActivity(activity, box);
    } catch (error) {
      if (mine !== activityView) return;
      if (error.kind === "unauthorized") return ui.onUnauthorized();
      box.replaceChildren(alertBox(message(error)));
    }
  }

  function startEdit(member, row) {
    if (opened && opened.id === member.id) closeActivity();
    row.replaceWith(editRow(member));
  }

  function viewRow(member) {
    const row = el("tr", { className: "member-line", attrs: { tabindex: "0", "aria-expanded": "false" } });
    const actions = el("div", {
      className: "cell-actions",
      children: [
        button("수정", () => startEdit(member, row), "btn btn-quiet"),
        button("삭제", () => remove(member), "btn btn-quiet danger"),
      ],
    });
    row.append(...cells([member.member_number, member.name, formatPhone(member.phone)]));
    if (internal) row.append(loanCell(member));
    row.append(el("td", { text: registeredOn(member.created_at) }), el("td", { children: [actions] }));
    // 행동 버튼 밖을 누르거나, 줄에 초점을 두고 Enter를 누르면 펼치고 접는다
    row.addEventListener("click", (event) => {
      if (event.target.closest("button")) return;
      openActivity(member, row);
    });
    row.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" || event.target !== row) return;
      event.preventDefault();
      openActivity(member, row);
    });
    return row;
  }

  function editRow(member) {
    const name = textInput(member.name, "이름");
    const phone = textInput(formatPhone(member.phone), "휴대폰 번호", "tel");
    attachPhoneInput(phone);
    const row = el("tr", {});
    const save = button("저장", () => saveRow(member, name, phone, save), "primary");
    const actions = el("div", {
      className: "cell-actions",
      children: [save, button("취소", () => row.replaceWith(viewRow(member)), "btn btn-quiet")],
    });
    row.append(el("td", { text: member.member_number }), el("td", { children: [name] }), el("td", { children: [phone] }));
    if (internal) row.append(loanCell(member));
    row.append(el("td", { text: registeredOn(member.created_at) }), el("td", { children: [actions] }));
    return row;
  }

  async function saveRow(member, name, phone, save) {
    ui.error.textContent = "";
    if (!name.value.trim()) {
      ui.error.textContent = "이름을 넣어 주세요.";
      return;
    }
    // 번호는 지울 수 없다. 번호가 없던 기존 회원만 비운 채 이름을 고친다(번호를 보내지 않는다).
    if (member.phone && !phone.value.trim()) {
      ui.error.textContent = NEED_PHONE;
      return;
    }
    const payload = { name: name.value.trim() };
    if (phone.value.trim()) payload.phone = phone.value.trim();
    save.disabled = true;
    try {
      await api.updateMember(member.id, payload);
      reload();
    } catch (error) {
      save.disabled = false;
      fail(error);
    }
  }

  async function remove(member) {
    if (!confirm(DELETE_CONFIRM)) return;
    ui.error.textContent = "";
    try {
      await api.deleteMember(member.id);
      reload();
    } catch (error) {
      fail(error);
    }
  }

  async function load() {
    const mine = view;
    ui.more.disabled = true;
    try {
      const page = await api.members(query, offset, PAGE, ui.sort.value);
      if (mine !== view) return;
      if (offset === 0) {
        if (!page.items.length) {
          const text = query ? "찾은 회원이 없어요." : "등록한 회원이 없어요.";
          ui.table.replaceChildren(emptyLine(text));
          ui.more.hidden = true;
          return;
        }
        body = el("tbody", {});
        const head = el("thead", { children: [el("tr", { children: COLUMNS.map((name) => el("th", { text: name })) })] });
        ui.table.replaceChildren(el("table", { className: "grid member-grid", children: [head, body] }));
      }
      body.append(...page.items.map(viewRow));
      offset += page.items.length;
      ui.more.hidden = offset >= page.total;
    } catch (error) {
      if (mine !== view) return;
      if (offset === 0) ui.table.replaceChildren(); // 뼈대를 지우고 오류 띠만
      fail(error);
    } finally {
      ui.more.disabled = false;
    }
  }

  function reload() {
    view += 1;
    offset = 0;
    body = null;
    opened = null;
    activityView += 1;
    ui.table.replaceChildren(skeletonTable(COLUMNS.length));
    ui.more.hidden = true;
    load();
  }

  function resetForm(hidden) {
    ui.form.reset();
    ui.formError.textContent = "";
    ui.submit.disabled = false;
    ui.form.hidden = hidden;
  }

  // 등록 성공 줄: 다음 다시 읽기(찾기·정렬·탭 들어오기) 때 지운다
  function registered(number) {
    ui.notice.textContent = REGISTERED(number);
  }

  async function create() {
    const memberNumber = ui.number.value.trim();
    const name = ui.name.value.trim();
    const phone = ui.phone.value.trim();
    if (!name || !phone) {
      ui.formError.textContent = "이름과 휴대폰 번호를 넣어 주세요.";
      return;
    }
    ui.formError.textContent = "";
    ui.submit.disabled = true;
    try {
      const payload = { name, phone };
      if (memberNumber) payload.member_number = memberNumber;
      const created = await api.createMember(payload);
      resetForm(true);
      // 새 회원이 첫 줄에 오게 찾기를 비우고 최근 등록 순으로 다시 읽는다
      query = "";
      ui.q.value = "";
      ui.sort.value = "recent";
      ui.error.textContent = "";
      reload();
      registered(created.member_number);
    } catch (error) {
      ui.submit.disabled = false;
      fail(error, ui.formError);
    }
  }

  ui.searchForm.addEventListener("submit", (event) => {
    event.preventDefault();
    query = ui.q.value.trim();
    ui.error.textContent = "";
    ui.notice.textContent = "";
    reload();
  });
  ui.sort.addEventListener("change", () => {
    ui.error.textContent = "";
    ui.notice.textContent = "";
    reload();
  });
  attachPhoneInput(ui.phone);
  ui.more.addEventListener("click", load);
  ui.open.addEventListener("click", () => {
    resetForm(false);
    ui.number.focus();
  });
  ui.close.addEventListener("click", () => resetForm(true));
  ui.form.addEventListener("submit", (event) => {
    event.preventDefault();
    create();
  });

  return {
    show() {
      query = "";
      ui.q.value = "";
      ui.sort.value = "number";
      ui.error.textContent = "";
      ui.notice.textContent = "";
      resetForm(true);
      ui.table.replaceChildren();
      reload();
    },
  };
}
