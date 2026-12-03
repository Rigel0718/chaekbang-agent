// 희망도서 탭: 처리 전 신청 목록(회원번호 포함). 탭에 들어올 때마다 목록을 비우고 서버에서 다시 읽는다.
import { api, GENERIC_ERROR } from "../shared/api.js";
import { button, el, when } from "../shared/dom.js";
import { alertBox, emptyLine, skeletonItems } from "./ui.js";

const PAGE = 20;

// ui: { list, more, onUnauthorized() }
export function createRequests(ui) {
  let offset = 0;

  function row(request) {
    // 줄: 왼쪽 글 묶음, 오른쪽 [처리 완료](보조 버튼). 실패 띠는 줄 아래에 붙는다.
    const item = el("li", { className: "row req-row" });
    const close = button("처리 완료", async () => {
      if (!confirm("처리 완료로 둘까요? 이 목록에서 사라져요.")) return;
      close.disabled = true;
      try {
        await api.closeBookRequest(request.id);
        item.remove();
      } catch (error) {
        close.disabled = false;
        if (error.kind === "unauthorized") return ui.onUnauthorized();
        item.append(alertBox(error.detail || GENERIC_ERROR));
      }
    });
    const lines = [
      request.title,
      request.author ? `저자 ${request.author}` : null,
      request.isbn ? `ISBN ${request.isbn}` : null,
      `회원번호 ${request.member_number || "(삭제된 회원)"} · ${when(request.created_at)}`,
    ].filter(Boolean);
    const what = el("div", {
      className: "req-what",
      children: lines.map((text, index) => el("p", { className: index === 0 ? "line row-title" : "line row-meta", text })),
    });
    item.append(what, close);
    return item;
  }

  async function loadMore() {
    const first = offset === 0; // 첫 쪽이면 뼈대 줄을 결과로 바꾼다
    ui.more.disabled = true;
    try {
      const page = await api.bookRequests(offset, PAGE);
      if (first) ui.list.replaceChildren();
      if (first && page.items.length === 0) {
        ui.list.append(emptyLine("처리 전 희망도서가 없어요.", "li"));
      }
      ui.list.append(...page.items.map(row));
      offset += page.items.length;
      ui.more.hidden = offset >= page.total;
    } catch (error) {
      if (error.kind === "unauthorized") return ui.onUnauthorized();
      if (first) ui.list.replaceChildren();
      ui.list.append(alertBox(error.detail || GENERIC_ERROR, { tag: "li" }));
    } finally {
      ui.more.disabled = false;
    }
  }

  ui.more.addEventListener("click", loadMore);

  return {
    show() {
      offset = 0;
      ui.list.replaceChildren();
      ui.list.append(...skeletonItems());
      ui.more.hidden = true;
      loadMore();
    },
  };
}
