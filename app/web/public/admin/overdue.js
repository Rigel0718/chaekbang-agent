// 오늘의 연체 탭: 연체 안내 양식(저장 안 했으면 기본 양식)으로 채운 안내 문안 목록(회원 값 포함). 탭에 들어올 때마다 비우고 서버에서 다시 읽는다.
// [문자 보내기]는 묶음을 만들고 창을 열 뿐이고, 보내는 것은 창(연체 문자 카드)의 [승인]이다.
import { api, GENERIC_ERROR } from "../shared/api.js";
import { createDialog } from "../shared/dialog.js";
import { el } from "../shared/dom.js";
import { formatPhone } from "../shared/phone.js";
import { messageCard } from "./cards.js";
import { COUNT_WORDS, EXCLUSION_NOTES } from "./message-words.js";
import { alertBox, emptyLine, skeletonItems } from "./ui.js";

// 날짜만 있는 값(YYYY-MM-DD)을 "12월 4일"로
function monthDay(value) {
  const [, month, day] = value.split("-").map(Number);
  return `${month}월 ${day}일`;
}

// ui: { summary, list, open, error, stopped, dialog, close, body, onUnauthorized() }
export function createOverdue(ui) {
  function line(notice) {
    const item = el("li", { className: "row member-row" });
    const lines = [
      `${notice.title} (등록번호 ${notice.accession_number})`,
      `회원번호 ${notice.member_number} · ${notice.name}${notice.phone ? ` · ${formatPhone(notice.phone)}` : ""}`,
      `반납 예정일 ${notice.due_on} · 연체 ${notice.overdue_days}일`,
    ];
    item.append(...lines.map((text, index) => el("p", { className: index === 0 ? "line row-title" : "line row-meta", text })));
    item.append(el("p", { className: "line", text: notice.message }));
    const marks = [];
    if (notice.last_message) {
      marks.push(`${monthDay(notice.last_message.sent_on)} 문자: ${COUNT_WORDS[notice.last_message.status]}`);
    }
    if (notice.exclusion) marks.push(EXCLUSION_NOTES[notice.exclusion]);
    if (marks.length) item.append(el("p", { className: "line row-meta", text: marks.join(" · ") }));
    return item;
  }

  async function load() {
    ui.list.replaceChildren(...skeletonItems());
    try {
      const [data, batches] = await Promise.all([api.overdueToday(), api.recentOverdueMessages()]);
      ui.summary.textContent = `${data.today} 기준 ${data.total}건`;
      ui.list.replaceChildren();
      if (data.lines.length === 0) ui.list.append(emptyLine("연체 중인 대출이 없어요.", "li"));
      ui.list.append(...data.lines.map(line));
      drawStopped(batches[0], data.lines.length > 0);
    } catch (error) {
      if (error.kind === "unauthorized") return ui.onUnauthorized();
      ui.summary.textContent = "";
      ui.list.replaceChildren(alertBox(error.detail || GENERIC_ERROR, { tag: "li" }));
    }
  }

  // 멈춘 묶음이 있으면 [문자 보내기] 대신 그 카드. 이어서 보낸 결과는 탭을 다시 열 때까지 카드에 남긴다
  function drawStopped(batch, hasLines) {
    if (batch && batch.can_resume && !ui.dialog.open && !ui.stopped.hasChildNodes()) {
      ui.stopped.replaceChildren(messageCard(batch.id, { onDone: load, onUnauthorized: ui.onUnauthorized }));
    }
    ui.open.hidden = !hasLines || ui.stopped.hasChildNodes();
  }

  async function prepare() {
    ui.error.textContent = "";
    ui.open.disabled = true;
    try {
      const batch = await api.createOverdueMessages();
      ui.body.replaceChildren(messageCard(batch.id, { onDone: load, onUnauthorized: ui.onUnauthorized }));
      dialog.open(ui.open);
    } catch (error) {
      if (error.kind === "unauthorized") return ui.onUnauthorized();
      ui.error.textContent = error.detail || GENERIC_ERROR;
    } finally {
      ui.open.disabled = false;
    }
  }

  // 창을 닫아도 묶음은 승인 대기로 남지만 승인하지 않으면 나가지 않는다. 보내다 멈췄으면 닫은 뒤 탭에 보인다
  const dialog = createDialog({
    dialog: ui.dialog,
    closeButton: ui.close,
    onClose() {
      const acted = ui.body.querySelector(".chat-card-state") !== null;
      ui.body.replaceChildren();
      if (acted) setTimeout(load); // 창이 닫힌 뒤에 다시 읽는다
    },
  });
  ui.open.addEventListener("click", prepare);

  function clear() {
    ui.summary.textContent = "";
    ui.error.textContent = "";
    ui.open.hidden = true;
    ui.stopped.replaceChildren();
    dialog.close();
    ui.list.replaceChildren();
  }

  return {
    show() {
      clear();
      load();
    },
  };
}
