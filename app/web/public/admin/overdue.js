// 오늘의 연체 탭: 연체 안내 양식(저장 안 했으면 기본 양식)으로 채운 안내 문안 목록(회원 값 포함). 탭에 들어올 때마다 비우고 서버에서 다시 읽는다.
import { api, GENERIC_ERROR } from "../shared/api.js";
import { el } from "../shared/dom.js";
import { formatPhone } from "../shared/phone.js";
import { alertBox, emptyLine, skeletonItems } from "./ui.js";

// ui: { summary, list, onUnauthorized() }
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
    return item;
  }

  async function load() {
    ui.list.replaceChildren(...skeletonItems());
    try {
      const data = await api.overdueToday();
      ui.summary.textContent = `${data.today} 기준 ${data.total}건`;
      ui.list.replaceChildren();
      if (data.lines.length === 0) ui.list.append(emptyLine("연체 중인 대출이 없어요.", "li"));
      ui.list.append(...data.lines.map(line));
    } catch (error) {
      if (error.kind === "unauthorized") return ui.onUnauthorized();
      ui.summary.textContent = "";
      ui.list.replaceChildren(alertBox(error.detail || GENERIC_ERROR, { tag: "li" }));
    }
  }

  function clear() {
    ui.summary.textContent = "";
    ui.list.replaceChildren();
  }

  return {
    show() {
      clear();
      load();
    },
  };
}
