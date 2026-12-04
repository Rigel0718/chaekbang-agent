// 대출·반납·희망도서 입력칸과 회원 로그인 창. 칸 하나에 모드 셋(빌리기, 반납하기, 희망도서)이고,
// 회원 로그인은 화면 가운데의 작은 창이다(change polish-ui-dialogs).
// LLM을 거치지 않고 기존 REST로 바로 보낸다. 휴대폰 번호는 화면 메모리의 입력칸에만 있고, 로그인에 성공하거나
// 창을 닫거나 화면을 비우면 지운다(공용 PC). 서버가 준 문구는 글자로만 넣는다.
// 빌리기와 희망도서는 회원 로그인이 필요하다: 로그인 전이면 로그인 창을 열고, 성공하면 이어서 한다.
// (담기는 로그인 전에는 버튼이 없어 이어서 할 일이 없다.)
import { api, GENERIC_ERROR } from "../shared/api.js";
import { createDialog } from "../shared/dialog.js";
import { attachPhoneInput } from "../shared/phone.js";

// title: 칸 윗줄 왼쪽에 늘 보이는 제목(빌리기·반납하기는 탭과 함께 "대출·반납")
const MODES = {
  borrow: { group: "loan", title: "대출·반납", submit: "빌리기", fields: ["accession"] },
  return: { group: "loan", title: "대출·반납", submit: "반납하기", fields: ["accession"] },
  request: { group: "request", title: "희망도서 신청", submit: "신청하기", fields: ["title", "author", "isbn"] },
};
const REQUIRED = {
  borrow: ["accession"],
  return: ["accession"],
  request: ["title"],
};
// 제출할 때 로그인이 필요한 모드. 빌리기는 등록번호를 먼저 적을 수 있게 칸을 열고(반납하기와 같은 칸),
// 희망도서는 칸을 열 때부터 로그인을 먼저 받는다.
const NEEDS_LOGIN = new Set(["borrow", "request"]);
const LOGIN_FIRST = new Set(["request"]);
const LOGIN_AGAIN = "로그인이 끝났어요. 다시 로그인해 주세요.";
const MISSING = "빈칸을 채워 주세요.";
const INVALID = "입력한 값을 확인해 주세요.";
const REQUESTED = "신청했어요. 도서관에서 확인할게요.";

// "2026-12-06" → "12월 6일"
function dayLabel(iso) {
  const match = /^\d{4}-(\d{2})-(\d{2})$/.exec(iso || "");
  return match ? `${Number(match[1])}월 ${Number(match[2])}일` : "";
}

// ui: { panel, title, loanButton, requestButton, tabs, tabButtons, closeButton, form, inputs, labels,
//       submit, result, login: { dialog, form, closeButton, submit, result }, member, setBusy(bool),
//       onUnauthorized(), onMemberLost() }
// inputs: { phone, accession, title, author, isbn } 입력 요소(phone은 로그인 창), labels: 칸의 라벨 요소
// member: { loggedIn, token, login(phone) }(member.js), onMemberLost(): 회원 세션이 끝난 것을 화면에 알림
export function createActions(ui) {
  let mode = null;
  let busy = false;
  // 로그인에 성공한 뒤 이어서 할 일 하나: { reopen: 모드 }
  let pending = null;

  // 회원 로그인 창. 닫으면(Esc·[닫기]·화면 비우기) 번호와 기다리는 동작을 버린다
  const loginDialog = createDialog({
    dialog: ui.login.dialog,
    closeButton: ui.login.closeButton,
    onClose: resetLogin,
  });

  function resetLogin() {
    pending = null;
    ui.inputs.phone.value = "";
    showLoginResult("");
  }

  function showLoginResult(text, failed = false) {
    ui.login.result.textContent = text;
    ui.login.result.classList.toggle("failed", failed);
  }

  function showResult(text, failed = false) {
    ui.result.textContent = text;
    ui.result.classList.toggle("failed", failed);
  }

  function clearInputs(names = Object.keys(ui.inputs)) {
    for (const name of names) ui.inputs[name].value = "";
  }

  function render() {
    const current = MODES[mode];
    ui.title.textContent = current.title;
    ui.tabs.hidden = current.group !== "loan";
    for (const button of ui.tabButtons) {
      button.classList.toggle("active", button.dataset.mode === mode);
    }
    for (const name of Object.keys(ui.labels)) {
      ui.labels[name].hidden = !current.fields.includes(name);
    }
    ui.submit.textContent = current.submit;
  }

  // 로그인을 먼저 받는 모드를 로그인 전에 열면 로그인 창을 열고, 성공하면 그 모드로 연다.
  // 이미 적은 입력은 지우지 않는다(등록번호, 서명).
  function open(next) {
    if (LOGIN_FIRST.has(next) && !ui.member.loggedIn) {
      askLogin({ reopen: next });
      return;
    }
    mode = next;
    pending = null;
    ui.panel.hidden = false;
    showResult("");
    render();
    ui.inputs[MODES[mode].fields[0]].focus();
  }

  // 로그인 창을 연다. 칸(빌리기 등)은 창 밑에 그대로 있어 적은 등록번호가 남는다
  function askLogin(after, message = "") {
    loginDialog.open();
    pending = after;
    showLoginResult(message);
  }

  // 칸을 닫는다. 칸의 입력을 모두 지운다
  function close() {
    ui.panel.hidden = true;
    mode = null;
    clearInputs(["accession", "title", "author", "isbn"]);
    showResult("");
  }

  // 화면을 비울 때(무입력·이용 상한·로그아웃): 칸과 로그인 창을 함께 닫고 모든 입력을 지운다
  function resetEverything() {
    close();
    loginDialog.close();
    clearInputs();
  }

  function value(name) {
    return ui.inputs[name].value.trim();
  }

  // 로그인: 성공하면 번호를 지우고 창을 닫은 뒤 기다리는 동작을 잇는다. 실패하면 창 안에 문구
  async function sendLogin() {
    if (busy) return;
    if (!value("phone")) {
      showLoginResult(MISSING, true);
      return;
    }
    busy = true;
    ui.login.submit.disabled = true;
    ui.setBusy(true);
    showLoginResult("");
    try {
      await ui.member.login(value("phone"));
      ui.inputs.phone.value = "";
      const next = pending;
      loginDialog.close();
      if (next?.reopen) open(next.reopen);
    } catch (error) {
      if (error.kind === "unauthorized") {
        resetEverything();
        ui.onUnauthorized();
      } else {
        showLoginResult(errorText(error), true);
        // 보내는 동안 꺼진 [로그인]에서 초점이 빠졌으니 번호 칸으로 돌린다(창 안에 둔다)
        if (loginDialog.isOpen()) ui.inputs.phone.focus();
      }
    } finally {
      busy = false;
      ui.login.submit.disabled = false;
      ui.setBusy(false);
    }
  }

  async function send() {
    if (mode === "borrow") {
      const loan = await api.borrow(value("accession"), ui.member.token);
      clearInputs(["accession"]);
      const due = dayLabel(loan.due_on);
      return `『${loan.title}』을 빌렸어요.${due ? ` ${due}까지 반납해 주세요.` : ""}`;
    }
    if (mode === "return") {
      const loan = await api.returnBook(value("accession"));
      clearInputs(["accession"]);
      return `『${loan.title}』을 반납했어요.`;
    }
    await api.requestBook(
      { title: value("title"), author: value("author"), isbn: value("isbn") },
      ui.member.token,
    );
    clearInputs();
    return REQUESTED;
  }

  function errorText(error) {
    // 404(없는 회원·등록번호)와 409(대출 중, 중복 신청, 데스크 안내)의 서버 문구를 그대로 보인다
    if ((error.kind === "not_found" || error.kind === "conflict") && error.detail) {
      return error.detail;
    }
    if (error.kind === "invalid") return INVALID;
    return GENERIC_ERROR;
  }

  async function submit() {
    if (busy || mode === null) return;
    // 로그인 전에 빌리기·신청을 누르면 로그인부터 한다(이미 적은 값은 남는다)
    if (NEEDS_LOGIN.has(mode) && !ui.member.loggedIn) {
      askLogin({ reopen: mode });
      return;
    }
    if (REQUIRED[mode].some((name) => !value(name))) {
      showResult(MISSING, true);
      return;
    }
    busy = true;
    ui.submit.disabled = true;
    ui.setBusy(true);
    showResult("");
    try {
      showResult(await send());
      if (mode !== null) ui.inputs[MODES[mode].fields[0]].focus();
    } catch (error) {
      if (error.kind === "unauthorized") {
        close();
        ui.onUnauthorized();
      } else if (error.kind === "member_required") {
        // 서버의 회원 세션이 끝났다. 키오스크는 그대로 두고 회원만 로그아웃해 로그인 칸으로 돌아간다.
        const again = mode;
        ui.onMemberLost();
        askLogin(NEEDS_LOGIN.has(again) ? { reopen: again } : null, LOGIN_AGAIN);
      } else {
        showResult(errorText(error), true);
      }
    } finally {
      busy = false;
      ui.submit.disabled = false;
      ui.setBusy(false);
    }
  }

  attachPhoneInput(ui.inputs.phone);
  ui.login.form.addEventListener("submit", (event) => {
    event.preventDefault();
    sendLogin();
  });
  ui.loanButton.addEventListener("click", () => open("borrow"));
  ui.requestButton.addEventListener("click", () => open("request"));
  ui.closeButton.addEventListener("click", close);
  for (const button of ui.tabButtons) {
    button.addEventListener("click", () => {
      mode = button.dataset.mode;
      showResult("");
      render();
    });
  }
  ui.form.addEventListener("submit", (event) => {
    event.preventDefault();
    submit();
  });

  return {
    // 자체 대출 기관만 [대출·반납]을 보인다. 서버의 409가 최종 방어선이다.
    setLoanAvailable(available) {
      ui.loanButton.hidden = !available;
      if (!available && mode !== null && MODES[mode].group === "loan") close();
    },
    openRequest: () => open("request"),
    // 로그인 칸을 연다(담은 책의 회원 세션 오류 뒤처럼 이어서 할 일이 없을 때).
    openLogin: () => askLogin(null),
    reset: resetEverything,
  };
}
