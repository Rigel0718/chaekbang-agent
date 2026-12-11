// [어린이 책] 토글. 상태는 여기 메모리 한 곳이고 대화 요청과 주제 검색에 싣는다(서버·브라우저에 저장하지 않는다).
// 이용자가 누른 것(auto 아님)과 서버가 `scope` 사건으로 바꾼 것(auto)을 나눈다.
export const SCOPE_NAME = "children";

export function createScope(button) {
  let on = false;
  let auto = false;

  function set(next, byServer) {
    on = next;
    auto = next && byServer;
    button.setAttribute("aria-pressed", on ? "true" : "false");
  }

  button.addEventListener("click", () => set(!on, false));

  return {
    // 요청에 싣는 값: 켜졌으면 범위 이름, 아니면 null
    get name() {
      return on ? SCOPE_NAME : null;
    },
    get auto() {
      return auto;
    },
    turnOn: () => set(true, false),
    apply: (name) => set(name === SCOPE_NAME, true),
    reset: () => set(false, false),
    setBusy(busy) {
      button.disabled = busy;
    },
  };
}
