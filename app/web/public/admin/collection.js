// [도서 목록] 탭: 도서명·저자·등록번호로 사본 찾기, 상태 바꾸기. 등록은 [도서 등록] 탭(registration.js)에서 한다.
// 변수 이름 holding은 사본(HoldingRead)에만 쓴다(테스트가 본다).
// 탭에 들어올 때마다 지난 찾기를 다시 읽는다.
import { api, GENERIC_ERROR } from "../shared/api.js";
import { button, el } from "../shared/dom.js";
import { emptyLine, registeredOn, skeletonTable } from "./ui.js";

const PAGE = 20;
const INVALID_INPUT = "입력한 값을 확인해 주세요.";
const NOT_FOUND = "찾은 책이 없어요.";
const EMPTY = "등록한 책이 없어요.";
const WITHDRAW_CONFIRM = "제적할까요? 추천과 권수에서 빠져요.";
const RETURN_CONFIRM = "이 책을 반납 처리할까요?";

// 서버의 사본 상태. 대출 중은 대출·반납으로만 바뀌므로 고르기에 없다(테스트가 서버 값과 맞춘다).
const STATUS_OPTIONS = {
  available: "대출 가능",
  lost: "분실",
  damaged: "훼손",
  withdrawn: "제적",
};
const ON_LOAN = "on_loan";
const COLUMNS = ["등록번호", "도서명", "저자", "청구기호", "등록일", "상태"];

function message(error) {
  if (error.detail) return error.detail;
  return error.kind === "invalid" ? INVALID_INPUT : GENERIC_ERROR;
}

// ui: index.html의 [도서 목록] 요소들, info(도서 정보 창), onUnauthorized()
export function createCollection(ui) {
  let lastQuery = ""; // 마지막으로 찾은 글자(비면 처음 목록: 최근 등록순). 탭에 돌아오면 다시 읽는다.
  let offset = 0;
  let view = 0; // 새로 찾으면 늘어난다. 늦게 온 응답을 버린다.
  let body = null; // 결과 표의 tbody

  function fail(error) {
    if (error.kind === "unauthorized") return ui.onUnauthorized();
    ui.error.textContent = message(error);
  }

  // 대출 중은 공통 대출 상태 배지와 [반납], 그 밖은 상태 고르기
  function statusCell(holding) {
    if (holding.status === ON_LOAN) {
      const badge = el("span", { className: "status loan-state", text: "대출 중" });
      const back = button("반납", () => returnHolding(holding, back), "btn btn-quiet");
      return el("td", { children: [badge, back] });
    }
    const select = el("select", { attrs: { "aria-label": `${holding.accession_number} 상태` } });
    for (const [value, label] of Object.entries(STATUS_OPTIONS)) {
      select.append(el("option", { text: label, attrs: { value } }));
    }
    select.value = holding.status;
    select.addEventListener("change", () => changeStatus(holding, select));
    return el("td", { children: [select] });
  }

  function holdingRow(holding) {
    const values = [
      holding.accession_number,
      holding.title,
      holding.author,
      holding.call_number,
      registeredOn(holding.created_at),
    ];
    const cells = values.map((value) => el("td", { text: value || "-" }));
    const row = el("tr", {
      className: "candidate-line",
      attrs: { tabindex: "0", "aria-haspopup": "dialog", "data-holding-id": String(holding.id) },
      children: [...cells, statusCell(holding)],
    });
    // 줄을 누르거나, 줄에 초점을 두고 Enter를 누르면 도서 정보 창을 연다. 상태 칸의 고르기와 [반납]은 빼고
    const open = () =>
      ui.info.open(holding, () => ui.table.querySelector(`tr[data-holding-id="${holding.id}"]`) || row);
    row.addEventListener("click", (event) => {
      if (!event.target.closest("select, button")) open();
    });
    row.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" || event.target !== row) return;
      event.preventDefault();
      open();
    });
    return row;
  }

  async function changeStatus(holding, select) {
    const next = select.value;
    if (next === "withdrawn" && !confirm(WITHDRAW_CONFIRM)) {
      select.value = holding.status;
      return;
    }
    ui.error.textContent = "";
    select.disabled = true;
    const row = select.closest("tr");
    try {
      const updated = await api.updateHolding(holding.id, next);
      row.replaceWith(holdingRow(updated));
    } catch (error) {
      select.value = holding.status;
      select.disabled = false;
      fail(error);
    }
  }

  async function returnHolding(holding, back) {
    if (!confirm(RETURN_CONFIRM)) return;
    ui.error.textContent = "";
    back.disabled = true;
    const row = back.closest("tr");
    try {
      await api.returnBook(holding.accession_number);
      row.replaceWith(holdingRow(await api.holdingGet(holding.id)));
    } catch (error) {
      back.disabled = false;
      fail(error);
    }
  }

  function showTable() {
    body = el("tbody", {});
    const head = el("thead", { children: [el("tr", { children: COLUMNS.map((name) => el("th", { text: name })) })] });
    ui.table.replaceChildren(el("table", { className: "grid", children: [head, body] }));
  }

  async function load() {
    const mine = view;
    ui.more.disabled = true;
    try {
      const page = await api.holdings(lastQuery, offset, PAGE);
      if (mine !== view) return;
      if (offset === 0) {
        if (!page.items.length) {
          ui.table.replaceChildren(emptyLine(lastQuery ? NOT_FOUND : EMPTY));
          ui.more.hidden = true;
          return;
        }
        showTable();
      }
      body.append(...page.items.map(holdingRow));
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

  function search(text) {
    view += 1;
    lastQuery = text;
    offset = 0;
    body = null;
    ui.error.textContent = "";
    ui.table.replaceChildren(skeletonTable(COLUMNS.length));
    ui.more.hidden = true;
    ui.all.hidden = !text; // [전체 보기]는 찾은 동안에만 있다
    load();
  }

  ui.searchForm.addEventListener("submit", (event) => {
    event.preventDefault();
    search(ui.q.value.trim());
  });
  ui.all.addEventListener("click", () => {
    ui.q.value = "";
    search("");
  });
  ui.more.addEventListener("click", load);

  return {
    show() {
      ui.info.close();
      search(lastQuery);
      ui.q.value = lastQuery;
    },
  };
}
