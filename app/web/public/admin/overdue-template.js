// [도서관 안내] 맨 아래 칸: 연체 안내 양식 고치기. 자체 대출 기관만 부른다(main.js).
// 저장하지 않은 기관은 서버가 기본 양식을 준다. 승인 없이 바로 저장하고 [오늘의 연체]가 그 양식을 쓴다.
import { api, GENERIC_ERROR } from "../shared/api.js";

const BODY_MAX = 300; // 서버 상한(BODY_LIMIT)과 같다
const EMPTY_ERROR = "연체 안내 양식을 적어 주세요.";
const SAVED = "저장했어요.";
const RESET_CONFIRM = "기본 양식으로 되돌릴까요? 지금 양식은 지워져요.";

// ui: { form, body, count, badge, reset, submit, error, saved, onUnauthorized() }
export function createOverdueTemplate(ui) {
  let view = 0;

  function fail(error) {
    if (error.kind === "unauthorized") return ui.onUnauthorized();
    ui.error.textContent = error.detail || GENERIC_ERROR;
  }

  function showCount() {
    ui.count.textContent = `${ui.body.value.length}/${BODY_MAX}`;
  }

  function fill(template) {
    ui.body.value = template.body;
    ui.badge.hidden = !template.is_default;
    ui.reset.disabled = template.is_default;
    ui.submit.disabled = false;
    showCount();
  }

  async function load() {
    view += 1;
    const mine = view;
    ui.submit.disabled = true;
    ui.reset.disabled = true;
    ui.error.textContent = "";
    try {
      const template = await api.overdueTemplate();
      if (mine !== view) return;
      fill(template);
    } catch (error) {
      if (mine !== view) return;
      fail(error);
    }
  }

  async function save() {
    ui.saved.textContent = "";
    const body = ui.body.value;
    if (!body.trim()) {
      ui.error.textContent = EMPTY_ERROR;
      return;
    }
    ui.error.textContent = "";
    ui.submit.disabled = true;
    try {
      const saved = await api.saveOverdueTemplate(body);
      fill(saved);
      ui.saved.textContent = SAVED;
    } catch (error) {
      ui.submit.disabled = false;
      fail(error); // 입력칸 값은 그대로 둔다
    }
  }

  async function reset() {
    if (!confirm(RESET_CONFIRM)) return;
    ui.saved.textContent = "";
    ui.error.textContent = "";
    ui.reset.disabled = true;
    try {
      await api.resetOverdueTemplate();
    } catch (error) {
      ui.reset.disabled = false;
      fail(error);
      return;
    }
    await load();
  }

  ui.body.addEventListener("input", showCount);
  ui.reset.addEventListener("click", reset);
  ui.form.addEventListener("submit", (event) => {
    event.preventDefault();
    save();
  });

  return {
    show() {
      ui.saved.textContent = "";
      load();
    },
  };
}
