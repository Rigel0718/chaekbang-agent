// [대출·반납] 창(change polish-screens-feedback). 등록번호를 하나씩 적어 Enter로 목록에 쌓고,
// 맨 아래 [N권 빌리기]/[N권 반납하기] 한 번으로 모두 보낸다.
// - 줄 정보는 기존 사본 찾기(GET /holdings?q=)에서 등록번호가 똑같은 사본의 도서명·등록번호·상태만 쓴다
// - 보내기는 기존 단건 API(POST /loans, POST /loans/return)를 위에서부터 하나씩 차례로 부른다(병렬 아님:
//   빌릴 수 있는 권수 판단이 순서대로 되고, 실패한 줄을 정확히 남긴다). 최종 판단은 서버가 한다
// - 목록과 입력은 화면 메모리에만 있고 창을 닫거나 화면을 비우면 지운다
import { api, GENERIC_ERROR } from "../shared/api.js";
import { createDialog } from "../shared/dialog.js";
import { button, el } from "../shared/dom.js";

const MODES = {
  borrow: { verb: "빌리기", done: "빌렸어요" },
  return: { verb: "반납하기", done: "반납했어요" },
};
// 서버의 사본 상태 이름(대출 가능·대출 중은 공통 대출 상태 배지 색)
const STATUS_NAMES = {
  available: "대출 가능",
  on_loan: "대출 중",
  lost: "분실",
  damaged: "훼손",
  withdrawn: "제적",
};
const MISSING = "등록번호를 적어 주세요.";
const DUPLICATE = "이미 목록에 있어요.";
const NOT_FOUND = "등록번호를 확인해 주세요.";
const LEFT_OVER = "남은 책을 확인해 주세요.";
const INVALID = "입력한 값을 확인해 주세요.";
// 사본 찾기는 등록번호(같음)와 도서명·저자(포함)를 함께 찾는다. 똑같은 등록번호를 고를 만큼만 받는다
const FIND_LIMIT = 20;

// "2026-12-06" → "12월 6일"
export function dayLabel(iso) {
  const match = /^\d{4}-(\d{2})-(\d{2})$/.exec(iso || "");
  return match ? `${Number(match[1])}월 ${Number(match[2])}일` : "";
}

// 404(없는 등록번호)와 409(대출 중, 이미 반납, 권수 초과)의 서버 문구는 그대로 보인다
export function errorText(error) {
  if ((error.kind === "not_found" || error.kind === "conflict") && error.detail) return error.detail;
  if (error.kind === "invalid") return INVALID;
  return GENERIC_ERROR;
}

// 사본 찾기 응답에서 적은 등록번호와 똑같은 사본 하나. 화면에 넣는 값은 이 셋뿐이다
export function exactHolding(items, accession) {
  const holding = items.find((item) => item.accession_number === accession);
  if (!holding) return null;
  return { accession: holding.accession_number, title: holding.title, status: holding.status };
}

// ui: { dialog, closeButton, tabButtons, form, input, list, submit, result }
// member: { loggedIn, token }, askLogin(next, message): 로그인 창을 열고 성공하면 next()
// setBusy(bool), onUnauthorized(), onMemberLost(), onDone(text): 모두 처리한 뒤 화면 알림
export function createLoanDesk({ ui, member, askLogin, setBusy, onUnauthorized, onMemberLost, onDone, loginAgain }) {
  let mode = "borrow";
  let rows = []; // { accession, title, status, error }
  let busy = false;

  const dialog = createDialog({ dialog: ui.dialog, closeButton: ui.closeButton, onClose: clear });

  function clear() {
    rows = [];
    ui.input.value = "";
    showResult("");
    render();
  }

  function showResult(text, failed = false) {
    ui.result.textContent = text;
    ui.result.classList.toggle("failed", failed);
  }

  function rowItem(row) {
    const badge = el("span", {
      className: row.status === "available" ? "status available" : "status",
      text: STATUS_NAMES[row.status] || row.status,
    });
    const info = el("div", {
      className: "loan-row-info",
      children: [
        el("span", { className: "loan-row-title", text: row.title }),
        el("span", { className: "loan-row-meta", children: [el("span", { text: row.accession }), badge] }),
      ],
    });
    const remove = button(
      "빼기",
      () => {
        if (busy) return;
        rows = rows.filter((item) => item !== row);
        showResult("");
        render();
        ui.input.focus();
      },
      "btn btn-quiet",
    );
    const children = [info, remove];
    if (row.error) children.push(el("p", { className: "loan-row-error", text: row.error }));
    return el("li", { className: row.error ? "loan-row failed" : "loan-row", children });
  }

  function render() {
    for (const tab of ui.tabButtons) tab.classList.toggle("active", tab.dataset.mode === mode);
    ui.list.replaceChildren(...rows.map(rowItem));
    ui.list.hidden = rows.length === 0;
    ui.submit.textContent = `${rows.length}권 ${MODES[mode].verb}`;
    ui.submit.disabled = busy || rows.length === 0;
    ui.input.disabled = busy;
  }

  function setBusyState(next) {
    busy = next;
    setBusy(next);
    render();
  }

  function open() {
    mode = "borrow";
    clear();
    dialog.open();
  }

  // Enter: 등록번호로 사본을 찾아 줄 하나를 더한다
  async function add() {
    if (busy) return;
    const accession = ui.input.value.trim();
    if (!accession) {
      showResult(MISSING, true);
      return;
    }
    if (rows.some((row) => row.accession === accession)) {
      showResult(DUPLICATE, true);
      return;
    }
    setBusyState(true);
    showResult("");
    try {
      const page = await api.holdings(accession, 0, FIND_LIMIT);
      const holding = exactHolding(page.items, accession);
      if (!holding) {
        showResult(NOT_FOUND, true);
        return;
      }
      if (rows.some((row) => row.accession === holding.accession)) {
        showResult(DUPLICATE, true);
        return;
      }
      rows.push({ ...holding, error: "" });
      ui.input.value = "";
    } catch (error) {
      if (error.kind === "unauthorized") {
        dialog.close();
        onUnauthorized();
        return;
      }
      showResult(errorText(error), true);
    } finally {
      if (busy) setBusyState(false);
      if (dialog.isOpen()) ui.input.focus();
    }
  }

  // 맨 아래 버튼: 쌓인 책을 위에서부터 하나씩 보낸다
  async function sendAll() {
    if (busy || rows.length === 0) return;
    showResult("");
    if (mode === "borrow" && !member.loggedIn) {
      askLogin(sendAll);
      return;
    }
    const sending = mode;
    const dues = [];
    let done = 0;
    let stopped = false;
    setBusyState(true);
    showResult("");
    for (const row of [...rows]) {
      try {
        if (sending === "borrow") {
          const loan = await api.borrow(row.accession, member.token);
          dues.push(loan.due_on);
        } else {
          await api.returnBook(row.accession);
        }
        rows = rows.filter((item) => item !== row);
        done += 1;
      } catch (error) {
        if (error.kind === "unauthorized") {
          setBusyState(false);
          dialog.close();
          onUnauthorized();
          return;
        }
        if (error.kind === "member_required") {
          // 회원 세션이 끝났다: 남은 책은 보내지 않고 목록을 남긴 채 다시 로그인을 받는다
          stopped = true;
          break;
        }
        row.error = errorText(error);
      }
    }
    setBusyState(false);
    if (stopped) {
      onMemberLost();
      askLogin(sendAll, loginAgain);
      return;
    }
    if (rows.length === 0) {
      dialog.close();
      onDone(doneText(sending, done, dues));
      return;
    }
    showResult(done > 0 ? `${done}권 처리했어요. ${LEFT_OVER}` : LEFT_OVER, true);
    ui.input.focus();
  }

  function doneText(sending, count, dues) {
    if (sending === "return") return `${count}권 ${MODES.return.done}.`;
    const first = dayLabel([...dues].sort()[0]);
    return first ? `${count}권 ${MODES.borrow.done}. 반납일은 ${first}이에요.` : `${count}권 ${MODES.borrow.done}.`;
  }

  for (const tab of ui.tabButtons) {
    tab.addEventListener("click", () => {
      if (busy || tab.dataset.mode === mode) return;
      mode = tab.dataset.mode;
      rows = [];
      showResult("");
      render();
      ui.input.focus();
    });
  }
  ui.form.addEventListener("submit", (event) => {
    event.preventDefault();
    add();
  });
  ui.submit.addEventListener("click", sendAll);
  render();

  return {
    open,
    close: () => dialog.close(),
  };
}
