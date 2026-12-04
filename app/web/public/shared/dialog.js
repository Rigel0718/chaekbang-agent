// 작은 창(관리자 [책 등록]·[회원 등록], 이용자 회원 로그인). change polish-ui-dialogs
// - 브라우저 기본 <dialog>의 showModal: 뒤 화면을 막고, Esc는 cancel 사건이 된다. Tab은 양 끝에서 돌려 창 안에 둔다
// - 닫는 길은 [닫기]와 Esc 둘이고 같은 close를 지난다. 바깥(어두운 곳)을 눌러서는 닫지 않는다
// - 닫으면 onClose(그 창의 입력·오류 지우기)를 부르고, 창을 연 버튼으로 초점을 돌린다

// dialog: <dialog> 요소, closeButton: 창 머리의 [닫기], onClose(): 닫을 때 정리
export function createDialog({ dialog, closeButton, onClose = () => {} }) {
  let opener = null;

  function focusFirst() {
    const first = dialog.querySelector("[autofocus], input:not([type=hidden]), select, textarea");
    (first || closeButton).focus();
  }

  // from: 연 버튼, 또는 닫을 때 초점을 줄 요소를 찾는 함수(연 줄을 다시 그리는 표)
  function open(from = document.activeElement) {
    if (dialog.open) return;
    opener = from instanceof HTMLElement || typeof from === "function" ? from : null;
    dialog.showModal();
    focusFirst();
  }

  function close() {
    if (!dialog.open) return;
    onClose();
    dialog.close();
    const back = typeof opener === "function" ? opener() : opener;
    opener = null;
    // 연 버튼이 그사이 숨었으면(로그인 뒤 [회원 로그인] 등) 돌리지 않는다
    if (back && back.isConnected && back.offsetParent !== null) back.focus();
  }

  // 마지막 칸에서 Tab, 첫 칸에서 Shift+Tab은 반대 끝으로 돌린다(브라우저 주소 칸으로 나가지 않게)
  const FOCUSABLE = "button, input:not([type=hidden]), select, textarea, [href], [tabindex]:not([tabindex='-1'])";
  dialog.addEventListener("keydown", (event) => {
    if (event.key !== "Tab") return;
    const items = [...dialog.querySelectorAll(FOCUSABLE)].filter(
      (node) => !node.disabled && node.getClientRects().length > 0,
    );
    if (items.length === 0) return;
    const first = items[0];
    const last = items[items.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });

  closeButton.addEventListener("click", close);
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault(); // 브라우저가 따로 닫지 않게 하고 같은 길로 닫는다
    close();
  });

  return { open, close, isOpen: () => dialog.open };
}
