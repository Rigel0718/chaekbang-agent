// [도서 분류] 버튼: [책 가져오기]와 [책 목록] 칸 머리에 같은 버튼을 둔다. 이름은 특정 분류에 묶지 않고,
// 지금 하는 분류는 어린이 도서 구분 하나(POST /children/refresh)다. 직접 정한 구분은 바꾸지 않고
// 다시 눌러도 결과가 같아 확인창은 두지 않는다. 응답(RefreshResult)에서는 updated만 읽는다.
import { api, GENERIC_ERROR } from "../shared/api.js";

const NO_CHANGE = "바뀐 책이 없어요.";

// ui: { button, result, error, onUnauthorized() }
export function attachClassify(ui) {
  ui.button.addEventListener("click", async () => {
    ui.button.disabled = true;
    ui.result.textContent = "";
    ui.error.textContent = "";
    try {
      const refreshed = await api.refreshChildren();
      ui.result.textContent = refreshed.updated > 0 ? `${refreshed.updated}권의 분류가 바뀌었어요.` : NO_CHANGE;
    } catch (error) {
      if (error.kind === "unauthorized") return ui.onUnauthorized();
      ui.error.textContent = error.detail || GENERIC_ERROR;
    } finally {
      ui.button.disabled = false;
    }
  });
}
