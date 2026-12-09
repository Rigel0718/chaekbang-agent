// 이용자 화면의 작은 창 셋: 회원 로그인, [대출·반납](loan-desk.js), [희망도서 신청](change polish-screens-feedback).
// LLM을 거치지 않고 기존 REST로 바로 보낸다. 휴대폰 번호는 화면 메모리의 입력칸에만 있고, 로그인에 성공하거나
// 창을 닫거나 화면을 비우면 지운다(공용 PC). 서버가 준 문구는 글자로만 넣는다.
// 빌리기와 희망도서는 회원 로그인이 필요하다: 로그인 전이면 로그인 창을 열고, 성공하면 이어서 한다.
// (담기는 로그인 전에는 버튼이 없어 이어서 할 일이 없다.)
import { api } from "../shared/api.js";
import { createDialog } from "../shared/dialog.js";
import { attachPhoneInput } from "../shared/phone.js";
import { createLoanDesk, errorText } from "./loan-desk.js";

const LOGIN_AGAIN = "로그인이 끝났어요. 다시 로그인해 주세요.";
const MISSING = "빈칸을 채워 주세요.";
const REQUESTED = "신청했어요. 도서관에서 확인할게요.";

// ui: { loanButton, requestButton,
//       login: { dialog, form, closeButton, submit, result, phone },
//       loan: { dialog, closeButton, tabButtons, form, input, list, submit, result },
//       request: { dialog, closeButton, form, inputs: { title, author, isbn }, submit, result },
//       member, setBusy(bool), onUnauthorized(), onMemberLost(), onNotice(text) }
// member: { loggedIn, token, login(phone) }(member.js), onMemberLost(): 회원 세션이 끝난 것을 화면에 알림
export function createActions(ui) {
  let busy = false;
  // 로그인에 성공한 뒤 이어서 할 일 하나(함수). 로그인 창을 닫으면 버린다
  let pending = null;

  // 회원 로그인 창. 닫으면(Esc·[닫기]·화면 비우기) 번호와 기다리는 동작을 버린다.
  // 대출·반납·희망도서 창 위에 뜨고, 닫으면 아래 창이 그대로 보인다.
  const loginDialog = createDialog({
    dialog: ui.login.dialog,
    closeButton: ui.login.closeButton,
    onClose: resetLogin,
  });

  const requestDialog = createDialog({
    dialog: ui.request.dialog,
    closeButton: ui.request.closeButton,
    onClose: resetRequest,
  });

  const loanDesk = createLoanDesk({
    ui: ui.loan,
    member: ui.member,
    askLogin,
    setBusy: ui.setBusy,
    onUnauthorized: closeAllAnd(ui.onUnauthorized),
    onMemberLost: ui.onMemberLost,
    onDone: ui.onNotice,
    loginAgain: LOGIN_AGAIN,
  });

  function closeAllAnd(next) {
    return () => {
      resetEverything();
      next();
    };
  }

  function resetLogin() {
    pending = null;
    ui.login.phone.value = "";
    showText(ui.login.result, "");
  }

  function resetRequest() {
    for (const input of Object.values(ui.request.inputs)) input.value = "";
    showText(ui.request.result, "");
  }

  function showText(node, text, failed = false) {
    node.textContent = text;
    node.classList.toggle("failed", failed);
  }

  // 로그인 창을 연다. next: 성공하면 할 일(없으면 null)
  function askLogin(next, message = "") {
    loginDialog.open();
    pending = next;
    showText(ui.login.result, message);
  }

  // 희망도서 창: 로그인부터 받고 연다. 이미 적은 값은 지우지 않는다
  function openRequest() {
    if (!ui.member.loggedIn) {
      askLogin(openRequest);
      return;
    }
    requestDialog.open();
  }

  // 화면을 비울 때(무입력·이용 상한·로그아웃): 세 창을 모두 닫고 모든 입력을 지운다
  function resetEverything() {
    loginDialog.close();
    requestDialog.close();
    loanDesk.close();
    resetLogin();
    resetRequest();
  }

  function startBusy(submit) {
    busy = true;
    submit.disabled = true;
    ui.setBusy(true);
  }

  function endBusy(submit) {
    busy = false;
    submit.disabled = false;
    ui.setBusy(false);
  }

  // 로그인: 성공하면 번호를 지우고 창을 닫은 뒤 기다리는 동작을 잇는다. 실패하면 창 안에 문구
  async function sendLogin() {
    if (busy) return;
    const phone = ui.login.phone.value.trim();
    if (!phone) {
      showText(ui.login.result, MISSING, true);
      return;
    }
    startBusy(ui.login.submit);
    showText(ui.login.result, "");
    try {
      await ui.member.login(phone);
      ui.login.phone.value = "";
      const next = pending;
      loginDialog.close();
      if (next) next();
    } catch (error) {
      if (error.kind === "unauthorized") {
        resetEverything();
        ui.onUnauthorized();
      } else {
        showText(ui.login.result, errorText(error), true);
        // 보내는 동안 꺼진 [로그인]에서 초점이 빠졌으니 번호 칸으로 돌린다(창 안에 둔다)
        if (loginDialog.isOpen()) ui.login.phone.focus();
      }
    } finally {
      endBusy(ui.login.submit);
    }
  }

  // 희망도서 신청: 성공하면 모든 칸을 지우고 신청 문구를 창 안에 보인다
  async function sendRequest() {
    if (busy) return;
    if (!ui.member.loggedIn) {
      askLogin(sendRequest);
      return;
    }
    const values = Object.fromEntries(
      Object.entries(ui.request.inputs).map(([name, input]) => [name, input.value.trim()]),
    );
    if (!values.title) {
      showText(ui.request.result, MISSING, true);
      return;
    }
    startBusy(ui.request.submit);
    showText(ui.request.result, "");
    try {
      await api.requestBook({ title: values.title, author: values.author, isbn: values.isbn }, ui.member.token);
      for (const input of Object.values(ui.request.inputs)) input.value = "";
      showText(ui.request.result, REQUESTED);
      ui.request.inputs.title.focus();
    } catch (error) {
      if (error.kind === "unauthorized") {
        resetEverything();
        ui.onUnauthorized();
      } else if (error.kind === "member_required") {
        // 서버의 회원 세션이 끝났다. 키오스크는 그대로 두고 회원만 로그아웃해 로그인 창을 연다(적은 값은 남는다)
        ui.onMemberLost();
        askLogin(sendRequest, LOGIN_AGAIN);
      } else {
        showText(ui.request.result, errorText(error), true);
      }
    } finally {
      endBusy(ui.request.submit);
    }
  }

  attachPhoneInput(ui.login.phone);
  ui.login.form.addEventListener("submit", (event) => {
    event.preventDefault();
    sendLogin();
  });
  ui.request.form.addEventListener("submit", (event) => {
    event.preventDefault();
    sendRequest();
  });
  ui.loanButton.addEventListener("click", () => loanDesk.open());
  ui.requestButton.addEventListener("click", openRequest);

  return {
    openRequest,
    // 로그인 창을 연다(담은 책의 회원 세션 오류 뒤처럼 이어서 할 일이 없을 때).
    openLogin: () => askLogin(null),
    reset: resetEverything,
  };
}
