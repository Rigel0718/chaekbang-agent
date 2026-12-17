// [도서 등록] 탭: 책을 등록 후보로 더하고(한 권·파일), [도서 정보 확인]으로 외부 도서 정보를 찾고, [등록]한다.
// 후보는 서버에 남는다. 묶음(확인 전·등록할 수 있는·확인이 필요한)과 이유는 서버가 계산하고 화면은 문구만 붙인다.
// 정보 확인은 서버가 한 번에 10권까지 하므로 남은 수가 0이 될 때까지 이어서 부른다. 탭을 떠나거나 로그아웃하면
// stop()이 다음 요청을 막는다. 변수 이름 candidate는 CandidateRead, found는 FoundBookRead에만 쓴다(테스트가 본다).
import { api, GENERIC_ERROR } from "../shared/api.js";
import { coverNode } from "../shared/card.js";
import { createDialog } from "../shared/dialog.js";
import { button, el, won } from "../shared/dom.js";
import { alertBox, emptyLine, fact, registeredOn, skeletonTable } from "./ui.js";

const PAGE = 20;
const MAX_PAGE = 100; // 서버의 한 번 상한(Pagination)
const NO_FILE = "고른 파일이 없어요";
const INVALID_INPUT = "입력한 값을 확인해 주세요.";
const NEED_TITLE_OR_ISBN = "도서명이나 ISBN을 넣어 주세요.";
const DELETE_CONFIRM = "이 책을 삭제할까요? 도서 목록은 바뀌지 않아요.";
const LOOKUP_AGAIN = "바꾸면 도서 정보를 다시 확인해야 해요.";

// 서버의 이유 값(Reason)과 같다.
const REASON_LABELS = {
  several_books: "같은 제목의 책이 여러 권이에요",
  title_mismatch: "찾은 책의 제목이 달라요",
  not_found: "도서 정보를 찾지 못했어요",
  unavailable: "지금 확인할 수 없었어요",
  no_title: "도서명이 없어요",
  no_author: "저자가 없어요",
  accession_number_taken: "이미 등록된 등록번호예요",
  no_price: "매입한 책인데 구입가가 없어요",
};
// 이유마다 등록할 수 있게 하려면 할 일. 창 맨 위에 보인다.
const REASON_TODOS = {
  several_books: "아래에서 맞는 책의 [이 책이에요]를 눌러 주세요.",
  title_mismatch: "찾은 책이 맞으면 [이 책이에요]를 눌러 주세요. 아니면 ISBN을 고쳐 저장하거나 [입력한 정보로 등록할게요]를 눌러 주세요.",
  not_found: "도서 정보를 찾지 못했어요. 아래 값을 확인하고 [입력한 정보로 등록할게요]를 눌러 주세요.",
  unavailable: "지금 확인할 수 없었어요. [다시 확인]을 누른 뒤 [도서 정보 확인]을 다시 해 주세요.",
  no_title: "도서명을 적어 주세요.",
  no_author: "저자를 적어 주세요.",
  accession_number_taken: "이미 등록된 등록번호예요. 다른 번호를 적거나 칸을 비워 주세요. 비우면 자동으로 정해져요.",
  no_price: "구입가를 적거나 입수 구분을 바꿔 주세요.",
};
const READY_NOTE = "등록할 수 있는 책이에요. 창을 닫고 [등록]을 누르면 도서 목록에 들어가요.";
const AUTO_NOTE = "등록번호를 비워 두면 흐리게 보이는 번호로 등록돼요. 등록일은 [등록]을 누른 날이에요.";
const SOURCE_LABELS = { yes24: "YES24", kakao: "카카오", data4library: "도서관 정보나루" };
// 서버의 중단 사유(StopReason)와 같다.
const STOP_LABELS = {
  rate_limited: "오늘 확인할 수 있는 횟수를 다 썼어요.",
  auth_failed: "외부 도서 정보에 접속하지 못했어요. 서버 관리자에게 알려 주세요.",
  upstream_unavailable: "외부 도서 정보가 응답하지 않아요.",
};
const RESUME = "나중에 [도서 정보 확인]을 다시 누르면 남은 책부터 이어서 확인해요.";

const COLUMNS = {
  waiting: ["도서명", "저자", "출판사", "ISBN", "등록번호"],
  ready: ["표지", "도서명", "저자", "출판사", "등록번호"],
  review: ["도서명", "저자", "등록번호", "이유"],
};
const EMPTY = {
  waiting: "정보를 확인할 책이 없어요.",
  ready: "등록할 수 있는 책이 없어요.",
  review: "확인이 필요한 책이 없어요.",
};
const START = "등록할 책을 추가해 주세요.";

// 창의 입력 칸: [필드, 이름, 종류]. 기증처는 값을 받지 않으므로 따로 만든다.
const FIELDS = [
  ["title", "도서명", "text"],
  ["author", "저자", "text"],
  ["isbn", "ISBN", "text"],
  ["accession_number", "등록번호", "text"],
  ["publisher", "출판사", "text"],
  ["published_date", "발행일", "date"],
  ["call_number", "청구기호", "text"],
  ["kdc", "분류기호", "text"],
  ["separate_mark", "별치기호", "text"],
  ["addition_code", "부가기호", "text"],
  ["shelf_location", "자료실", "text"],
  ["price", "구입가", "number"],
];
// 입력 칸과 찾은 정보(FoundBookRead)의 이름이 다른 것
const FOUND_NAMES = { addition_code: "addition_symbol" };
// 찾은 정보가 있으면 입력한 값보다 먼저 쓰이는 칸. 고쳐도 소용이 없어 읽기로만 보인다
const FOUND_FIRST = ["publisher", "published_date", "kdc"];
const ACQUISITIONS = [
  ["", "모름"],
  ["purchased", "매입"],
  ["donated", "기증"],
];

function message(error) {
  if (error.detail) return error.detail;
  return error.kind === "invalid" ? INVALID_INPUT : GENERIC_ERROR;
}

function sourceName(value) {
  return SOURCE_LABELS[value] || value;
}

// 표지와 그 출처. cover_url과 cover_source가 있는 값이면 된다(도서 정보 창도 쓴다)
export function cover(found, title) {
  const parts = [coverNode({ cover_url: found ? found.cover_url : null, title })];
  if (found && found.cover_source) {
    parts.push(el("span", { className: "cover-from", text: `출처 ${sourceName(found.cover_source)}` }));
  }
  return el("div", { children: parts });
}

function shownTitle(candidate) {
  return (candidate.found && candidate.found.title) || candidate.title;
}

function shownAuthor(candidate) {
  return (candidate.found && candidate.found.author) || candidate.author;
}

// ui: index.html의 도서 등록 요소들, onUnauthorized()
export function createRegistration(ui) {
  const NAMES = Object.keys(ui.groups);
  const shown = { waiting: 0, ready: 0, review: 0 }; // 표마다 보인 줄 수
  let counts = { waiting: 0, ready: 0, review: 0 };
  let view = 0; // 표를 새로 읽으면 늘어난다. 늦게 온 응답을 버린다.
  let running = false; // 정보 확인 요청이 이어지는 동안
  let stopping = false; // 탭을 떠났거나 로그아웃했다
  let cameBack = false; // 보낸 확인 요청이 끝나기 전에 탭으로 돌아왔다
  let registering = false;
  let adding = false;
  let current = null; // 창에 보이는 후보

  function fail(error, target) {
    if (error.kind === "unauthorized") return ui.onUnauthorized();
    target.textContent = message(error);
  }

  function syncButtons() {
    const busy = running || registering;
    ui.lookup.disabled = busy || counts.waiting === 0;
    ui.register.disabled = busy || counts.ready === 0;
    ui.clear.disabled = busy;
    ui.clear.hidden = NAMES.every((name) => counts[name] === 0);
    ui.submit.disabled = adding;
    ui.fileSubmit.disabled = adding || !ui.file.files[0];
  }

  function cells(name, candidate) {
    const title = el("td", { text: shownTitle(candidate) || "-" });
    const author = el("td", { text: shownAuthor(candidate) || "-" });
    // 등록번호가 비었으면 등록할 때 받을 번호를 흐리게 보인다
    const accession = candidate.accession_number
      ? el("td", { text: candidate.accession_number })
      : el("td", { className: "expected-number", text: candidate.expected_accession_number });
    const found = candidate.found;
    const publisher = el("td", { text: (found && found.publisher) || candidate.publisher || "-" });
    if (name === "waiting") return [title, author, publisher, el("td", { text: candidate.isbn || "-" }), accession];
    if (name === "review") {
      const reasons = candidate.reasons.map((reason) => REASON_LABELS[reason] || reason);
      return [title, author, accession, el("td", { text: reasons.join(", ") })];
    }
    return [
      el("td", { className: "candidate-cover", children: [cover(found, shownTitle(candidate))] }),
      title,
      author,
      publisher,
      accession,
    ];
  }

  function line(name, candidate) {
    const row = el("tr", {
      className: "candidate-line",
      attrs: { tabindex: "0", "aria-haspopup": "dialog", "data-candidate-id": String(candidate.id) },
      children: cells(name, candidate),
    });
    row.addEventListener("click", () => openCandidate(candidate, row));
    row.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" || event.target !== row) return;
      event.preventDefault();
      openCandidate(candidate, row);
    });
    return row;
  }

  function drawCounts() {
    for (const name of NAMES) ui.groups[name].count.textContent = `${counts[name]}권`;
    syncButtons();
  }

  function drawTable(name, page) {
    const group = ui.groups[name];
    shown[name] = page.items.length;
    group.more.hidden = shown[name] >= page.total;
    if (!page.items.length) {
      const none = NAMES.every((other) => counts[other] === 0);
      group.table.replaceChildren(emptyLine(none && name === "waiting" ? START : EMPTY[name]));
      return;
    }
    const head = el("thead", {
      children: [el("tr", { children: COLUMNS[name].map((text) => el("th", { text })) })],
    });
    const body = el("tbody", { children: page.items.map((candidate) => line(name, candidate)) });
    group.table.replaceChildren(el("table", { className: "grid candidate-grid", children: [head, body] }));
  }

  // 표 셋과 권수를 다시 읽는다. 펼쳐 둔 줄 수는 남긴다. 실패하면 false
  async function refresh() {
    view += 1;
    const mine = view;
    ui.listError.textContent = "";
    try {
      const pages = await Promise.all(
        NAMES.map((name) => api.candidates(name, Math.min(Math.max(shown[name], PAGE), MAX_PAGE), 0)),
      );
      if (mine !== view) return true;
      counts = pages[0].counts;
      drawCounts();
      NAMES.forEach((name, index) => drawTable(name, pages[index]));
      return true;
    } catch (error) {
      if (mine !== view) return false;
      for (const name of NAMES) {
        if (shown[name] === 0) ui.groups[name].table.replaceChildren(); // 뼈대를 지우고 오류 띠만
      }
      fail(error, ui.listError);
      return false;
    }
  }

  async function loadMore(name) {
    const group = ui.groups[name];
    const mine = view;
    group.more.disabled = true;
    try {
      const page = await api.candidates(name, PAGE, shown[name]);
      if (mine !== view) return;
      group.table.querySelector("tbody").append(...page.items.map((candidate) => line(name, candidate)));
      shown[name] += page.items.length;
      group.more.hidden = !page.items.length || shown[name] >= page.total;
    } catch (error) {
      if (mine === view) fail(error, ui.listError);
    } finally {
      group.more.disabled = false;
    }
  }

  // 도서 추가

  function clearMessages() {
    ui.addError.textContent = "";
    ui.notice.textContent = "";
  }

  function syncFile() {
    const file = ui.file.files[0];
    ui.fileName.textContent = file ? file.name : NO_FILE;
    ui.fileForm.classList.toggle("has-file", Boolean(file));
    syncButtons();
  }

  async function add(send) {
    if (adding) return;
    adding = true;
    clearMessages();
    syncButtons();
    try {
      await send();
      await refresh();
    } catch (error) {
      fail(error, ui.addError);
    } finally {
      adding = false;
      syncButtons();
    }
  }

  function addOne() {
    const payload = {};
    if (ui.isbn.value.trim()) payload.isbn = ui.isbn.value.trim();
    if (ui.title.value.trim()) payload.title = ui.title.value.trim();
    if (ui.author.value.trim()) payload.author = ui.author.value.trim();
    if (ui.publisher.value.trim()) payload.publisher = ui.publisher.value.trim();
    if (ui.accession.value.trim()) payload.accession_number = ui.accession.value.trim();
    if (!payload.isbn && !payload.title) {
      clearMessages();
      ui.addError.textContent = NEED_TITLE_OR_ISBN;
      return;
    }
    add(async () => {
      await api.addCandidate(payload);
      ui.form.reset();
      ui.isbn.focus();
    });
  }

  function fileLine(result) {
    const skips = [];
    if (result.owned) skips.push(`이미 등록된 ${result.owned}권`);
    if (result.duplicated) skips.push(`등록번호가 겹친 ${result.duplicated}권`);
    if (result.unreadable) skips.push(`읽지 못한 ${result.unreadable}줄`);
    const text = `${result.added}권을 추가했어요.`;
    return skips.length ? `${text} 뺀 것: ${skips.join(", ")}.` : text;
  }

  function addFile() {
    const file = ui.file.files[0];
    if (!file) return;
    add(async () => {
      const result = await api.addCandidateFile(file);
      ui.fileForm.reset(); // 같은 파일을 두 번 올리지 않게
      syncFile();
      ui.notice.textContent = fileLine(result);
    });
  }

  // 도서 정보 확인

  async function lookUp() {
    if (running || registering || counts.waiting === 0) return;
    running = true;
    stopping = false;
    ui.stopped.replaceChildren();
    clearMessages();
    syncButtons();
    let done = 0;
    ui.progress.textContent = `${counts.waiting}권 중 0권 확인했어요`;
    try {
      while (!stopping) {
        const result = await api.lookUpCandidates();
        done += result.processed;
        if (stopping) break;
        ui.progress.textContent = `${done + result.remaining}권 중 ${done}권 확인했어요`;
        await refresh();
        if (result.stopped_reason) {
          const reason = STOP_LABELS[result.stopped_reason] || GENERIC_ERROR;
          ui.stopped.replaceChildren(alertBox(`${reason} ${RESUME}`, { warn: true }));
          break;
        }
        if (result.remaining === 0 || result.processed === 0) break;
      }
    } catch (error) {
      if (error.kind === "unauthorized") return ui.onUnauthorized();
      if (!stopping) ui.stopped.replaceChildren(alertBox(message(error)));
    } finally {
      running = false;
      if (stopping) ui.progress.textContent = "";
      syncButtons();
      if (cameBack) refresh(); // 떠난 사이 끝난 확인 결과를 보인다
      cameBack = false;
    }
  }

  // 등록과 모두 삭제

  async function register() {
    const total = counts.ready;
    if (running || registering || total === 0) return;
    if (!confirm(`${total}권을 등록할까요?`)) return;
    registering = true;
    clearMessages();
    syncButtons();
    try {
      const result = await api.registerCandidates();
      ui.progress.textContent = "";
      const read = await refresh();
      const left = counts.waiting + counts.review;
      const rest = read && left ? ` 남은 책은 ${left}권이에요.` : "";
      ui.notice.textContent = `${result.registered}권을 등록했어요.${rest}`;
    } catch (error) {
      fail(error, ui.listError);
    } finally {
      registering = false;
      syncButtons();
    }
  }

  async function clearAll() {
    const total = counts.waiting + counts.ready + counts.review;
    if (!confirm(`${total}권을 모두 삭제할까요? 도서 목록은 바뀌지 않아요.`)) return;
    clearMessages();
    ui.stopped.replaceChildren();
    ui.progress.textContent = "";
    try {
      await api.deleteCandidates();
      await refresh();
    } catch (error) {
      fail(error, ui.listError);
    }
  }

  // 등록 후보 창

  function foundPart(found) {
    const title = found.subtitle ? `${found.title}: ${found.subtitle}` : found.title;
    const facts = el("dl", {
      className: "facts",
      children: [
        fact("도서명", title),
        fact("저자", found.author),
        fact("출판사", found.publisher),
        fact("발행일", found.published_date),
        fact("정가", won(found.list_price)),
        fact("출처", sourceName(found.source)),
      ],
    });
    const parts = [
      el("h3", { text: "찾은 정보" }),
      el("div", { className: "found", children: [cover(found, found.title), facts] }),
    ];
    if (found.description) parts.push(el("p", { className: "found-text", text: found.description }));
    return el("section", { children: parts });
  }

  function choicePart(candidate) {
    const items = candidate.choices.map((found) => {
      const about = [found.author, found.publisher, found.published_date].filter(Boolean).join(" · ");
      return el("div", {
        className: "choice",
        children: [
          cover(found, found.title),
          el("div", {
            className: "choice-what",
            children: [el("p", { text: found.title }), el("p", { className: "muted", text: about })],
          }),
          button("이 책이에요", () => choose(candidate, found.isbn)),
        ],
      });
    });
    return el("section", { children: [el("h3", { text: "어떤 책인가요?" }), ...items] });
  }

  function foundValue(candidate, field) {
    if (!candidate.found || field === "price") return null; // 정가는 구입가가 아니다
    return candidate.found[FOUND_NAMES[field] || field];
  }

  // 화면에 보인 처음 값: 입력한 값, 없으면 찾은 값. 바뀐 칸만 보내려고 같은 함수로 견준다
  function shownValue(candidate, field) {
    if (field === "acquisition_type") {
      return candidate.acquisition_type === "unknown" ? "" : candidate.acquisition_type || "";
    }
    const found = foundValue(candidate, field);
    const value = (FOUND_FIRST.includes(field) && found) || (candidate[field] ?? found);
    return value === null || value === undefined ? "" : String(value);
  }

  function inputPart(candidate) {
    const inputs = {};
    const form = el("form", { className: "entry-form", attrs: { autocomplete: "off", novalidate: "" } });
    for (const [field, label, type] of FIELDS) {
      const input = el("input", { attrs: { type, autocomplete: "off" } });
      if (type === "number") {
        input.setAttribute("min", "0");
        input.setAttribute("step", "1");
        const listPrice = candidate.found && candidate.found.list_price;
        if (listPrice) input.setAttribute("placeholder", `정가 ${won(listPrice)}`);
      }
      if (field === "accession_number" && candidate.expected_accession_number) {
        input.setAttribute("placeholder", candidate.expected_accession_number);
      }
      input.readOnly = FOUND_FIRST.includes(field) && Boolean(foundValue(candidate, field));
      inputs[field] = input;
      form.append(el("label", { children: [`${label} `, input] }));
      if (field === "isbn") form.append(el("p", { className: "entry-wide muted", text: `도서명·저자·ISBN을 ${LOOKUP_AGAIN}` }));
    }
    const select = el("select", {
      children: ACQUISITIONS.map(([value, text]) => el("option", { text, attrs: { value } })),
    });
    inputs.acquisition_type = select;
    form.append(el("label", { children: ["입수 구분 ", select] }));
    for (const [field, input] of Object.entries(inputs)) {
      input.value = shownValue(candidate, field);
    }
    const donor = el("input", { attrs: { type: "text", autocomplete: "off" } });
    form.append(el("label", { children: ["기증처 ", donor] }));
    // 등록일은 서버가 등록할 때 남긴다. 보내지 않는다
    const today = el("input", { attrs: { type: "text", placeholder: registeredOn(Date.now()), readonly: "" } });
    form.append(el("label", { children: ["등록일 ", today] }));
    form.append(el("p", { className: "entry-wide muted", text: AUTO_NOTE }));
    if (candidate.has_donor) {
      form.append(el("p", { className: "entry-wide muted", text: "기증처가 저장돼 있어요. 새로 적을 때만 바뀌어요." }));
    }

    // 바뀐 칸만 담는다. 비운 칸은 null이고, 기증처는 적었을 때만 보낸다
    function changes() {
      const payload = {};
      for (const [field, input] of Object.entries(inputs)) {
        const value = input.value.trim();
        if (value === shownValue(candidate, field)) continue;
        payload[field] = value === "" ? null : field === "price" ? Number(value) : value;
      }
      if (donor.value.trim()) payload.donor = donor.value.trim();
      return payload;
    }
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      save(candidate, changes());
    });
    return { form, changes };
  }

  let unsaved = () => ({}); // 창에서 바꾼 칸. 책을 고를 때 함께 보낸다

  function drawCandidate(candidate) {
    current = candidate;
    ui.dialogError.textContent = "";
    const parts = [];
    if (candidate.reasons.length) {
      const todos = candidate.reasons.map((reason) => el("li", { text: REASON_TODOS[reason] || reason }));
      parts.push(el("ul", { className: "candidate-todo", children: todos }));
    } else if (candidate.group === "ready") {
      parts.push(el("p", { className: "candidate-ready", text: READY_NOTE }));
    }
    if (candidate.choices.length) parts.push(choicePart(candidate));
    if (candidate.found) parts.push(foundPart(candidate.found));
    const { form, changes } = inputPart(candidate);
    unsaved = changes;
    parts.push(el("section", { children: [el("h3", { text: "등록할 정보" }), form] }));
    const actions = [button("삭제", () => remove(candidate), "btn btn-quiet danger")];
    if (candidate.lookup_status === "unavailable") actions.push(button("다시 확인", () => retry(candidate)));
    if (candidate.lookup_status === "not_found" || candidate.lookup_status === "choose") {
      actions.push(button("입력한 정보로 등록할게요", () => choose(candidate, null)));
    }
    const submit = button("저장", () => form.requestSubmit(), "primary");
    actions.push(submit);
    parts.push(el("div", { className: "candidate-buttons", children: actions }));
    ui.body.replaceChildren(...parts);
  }

  function openCandidate(candidate, row) {
    drawCandidate(candidate);
    // 저장하면 표를 다시 그리므로, 닫을 때 그 책의 지금 줄을 찾아 초점을 준다
    const id = String(candidate.id);
    const find = () => document.querySelector(`tr[data-candidate-id="${CSS.escape(id)}"]`);
    entry.open(() => find() || row);
  }

  // 창의 동작 하나: 도는 동안 버튼을 끄고, 실패는 창 안에 보인다
  async function act(candidate, work) {
    const buttons = [...ui.body.querySelectorAll("button")];
    for (const node of buttons) node.disabled = true;
    ui.dialogError.textContent = "";
    try {
      await work();
    } catch (error) {
      for (const node of buttons) node.disabled = false;
      if (error.kind === "unauthorized") return ui.onUnauthorized();
      if (current === candidate) ui.dialogError.textContent = message(error);
    }
  }

  function closeIf(candidate) {
    if (current === candidate) entry.close();
  }

  function save(candidate, payload) {
    if (!Object.keys(payload).length) return closeIf(candidate);
    act(candidate, async () => {
      await api.updateCandidate(candidate.id, payload);
      await refresh();
      closeIf(candidate);
    });
  }

  function choose(candidate, isbn) {
    act(candidate, async () => {
      const updated = await api.chooseCandidate(candidate.id, isbn, unsaved());
      refresh();
      if (current === candidate) drawCandidate(updated);
    });
  }

  function retry(candidate) {
    act(candidate, async () => {
      await api.retryCandidate(candidate.id);
      await refresh();
      closeIf(candidate);
    });
  }

  function remove(candidate) {
    if (!confirm(DELETE_CONFIRM)) return;
    act(candidate, async () => {
      await api.deleteCandidate(candidate.id);
      await refresh();
      closeIf(candidate);
    });
  }

  const entry = createDialog({
    dialog: ui.dialog,
    closeButton: ui.close,
    onClose() {
      current = null;
      unsaved = () => ({});
      ui.body.replaceChildren();
      ui.dialogError.textContent = "";
    },
  });

  ui.form.addEventListener("submit", (event) => {
    event.preventDefault();
    addOne();
  });
  ui.fileForm.addEventListener("submit", (event) => {
    event.preventDefault();
    addFile();
  });
  ui.file.addEventListener("change", syncFile);
  ui.lookup.addEventListener("click", lookUp);
  ui.register.addEventListener("click", register);
  ui.clear.addEventListener("click", clearAll);
  for (const name of NAMES) ui.groups[name].more.addEventListener("click", () => loadMore(name));

  return {
    show() {
      clearMessages();
      ui.stopped.replaceChildren();
      if (running) cameBack = true;
      else ui.progress.textContent = "";
      for (const name of NAMES) {
        shown[name] = 0;
        ui.groups[name].more.hidden = true;
        ui.groups[name].table.replaceChildren(skeletonTable(COLUMNS[name].length));
      }
      refresh();
    },
    // 탭을 떠나거나 로그아웃할 때: 보낸 요청은 서버가 마치고, 다음 요청은 보내지 않는다
    stop() {
      stopping = true;
    },
  };
}
