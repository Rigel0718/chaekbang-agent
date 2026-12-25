// [AI 도우미]의 답 아래 카드 셋: 초안 승인 카드, 작업 확인 카드, 연체 문자 카드([오늘의 연체]도 쓴다).
// 결과 사건에는 종류와 id만 있어 카드가 기존 API로 내용을 읽는다. 회원 값은 읽지도 보이지도 않는다.
// 반려는 사유를 적어야 해서 카드에 두지 않는다([승인 목록]에서 한다).
import { api, GENERIC_ERROR } from "../shared/api.js";
import { button, el, won } from "../shared/dom.js";
import { APPROVE_CONFIRM, STATUS_LABELS } from "./approvals.js";
import { COUNT_WORDS, countText, EXCLUSION_WORDS, PRACTICE_NOTE } from "./message-words.js";
import { alertBox, skeletonLines } from "./ui.js";

const HOLDING_WORDS = { available: "대출 가능", on_loan: "대출 중", lost: "분실", damaged: "훼손", withdrawn: "제적" };
const ACTION_DONE = { lost: "분실로 바꿨어요.", damaged: "훼손으로 바꿨어요.", withdrawn: "제적했어요." };
const ACTION_STATES = {
  cancelled: "취소했어요. 책 상태는 그대로예요.",
  expired: "시간이 지나 확인할 수 없어요. 다시 부탁해 주세요.",
};
const CLOSES_LOAN = "대출 중인 책이라 반납 처리도 함께 해요.";
const PAST_BATCH = "만든 날이 지나 승인할 수 없어요. 새로 만들어 주세요.";
const DRAFT_DONE = { published: "게시했어요.", confirmed: "확정했어요." };
const DRAFT_NAMES = { curations: "큐레이션", purchases: "구매 요청서" };

function clock(iso) {
  return new Date(iso).toLocaleTimeString("ko-KR", { hour: "numeric", minute: "2-digit" });
}

// 카드 틀: 읽기 → 그리기, 동작 뒤 다시 읽기. 실패 문구는 카드 안에 보인다.
function card(load, draw, hooks) {
  const node = el("div", { className: "chat-card" });

  async function refresh(note = null) {
    node.replaceChildren(...skeletonLines(2));
    try {
      const value = await load();
      node.replaceChildren(...draw(value, act));
    } catch (error) {
      if (error.kind === "unauthorized") return hooks.onUnauthorized();
      node.replaceChildren(alertBox(error.detail || GENERIC_ERROR));
      return;
    }
    if (note) node.append(alertBox(note));
  }

  // 버튼을 모두 막고 부른 뒤 다시 읽는다. 실패하면 서버 문구를 함께 보인다.
  async function act(call) {
    for (const b of node.querySelectorAll("button")) b.disabled = true;
    try {
      await call();
      hooks.onDone();
      await refresh();
    } catch (error) {
      if (error.kind === "unauthorized") return hooks.onUnauthorized();
      await refresh(error.detail || GENERIC_ERROR);
    }
  }

  refresh();
  return node;
}

function lines(...texts) {
  return texts.filter(Boolean).map((text, i) => el("p", { className: i === 0 ? "chat-card-title" : "chat-card-line", text }));
}

function actions(...buttons) {
  return el("div", { className: "draft-actions", children: buttons });
}

// 작업 확인 카드: 도서명·등록번호, 지금 상태 → 바꿀 상태, [확인]·[취소]
export function actionCard(id, hooks) {
  return card(
    () => api.adminAction(id),
    (a, act) => {
      const change = `${HOLDING_WORDS[a.expected_status] || a.expected_status} → ${HOLDING_WORDS[a.target_status] || a.target_status}`;
      const out = lines(`${a.title} · 등록번호 ${a.accession_number}`, change, a.closes_loan ? CLOSES_LOAN : null);
      if (a.status === "proposed") {
        out.push(el("p", { className: "chat-card-line", text: `${clock(a.expires_at)}까지 확인할 수 있어요.` }));
        out.push(
          actions(
            button("확인", () => act(() => api.confirmAdminAction(id)), "primary"),
            button("취소", () => act(() => api.cancelAdminAction(id)), "btn btn-quiet"),
          ),
        );
      } else {
        const text = a.status === "executed" ? ACTION_DONE[a.target_status] : ACTION_STATES[a.status];
        out.push(el("p", { className: "chat-card-state", text: text || a.status }));
      }
      return out;
    },
    hooks,
  );
}

// 연체 문자 카드: 받을 건수, 빠진 건수, 양식 문장, [승인] 또는 [이어서 보내기]. 누구에게 가는지는 [오늘의 연체]에만 있다.
// hooks.onOpenOverdue가 있으면 [받을 사람 보기]를 둔다([오늘의 연체]의 창에는 없다).
export function messageCard(id, hooks) {
  return card(
    () => api.overdueMessage(id),
    (b, act) => {
      const excluded = countText(EXCLUSION_WORDS, b.excluded);
      const out = lines(
        `연체 문자 ${b.recipient_count}건`,
        excluded ? `빠진 대출: ${excluded}` : null,
        `문장: ${b.body}`,
        b.is_practice ? PRACTICE_NOTE : null,
      );
      if (b.status !== "pending_approval") {
        out.push(el("p", { className: "chat-card-state", text: countText(COUNT_WORDS, b.counts) }));
      } else if (!b.can_approve) {
        out.push(el("p", { className: "chat-card-line", text: PAST_BATCH }));
      }
      const buttons = [];
      if (b.can_approve) buttons.push(button("승인", () => act(() => api.approveOverdueMessage(id)), "primary"));
      if (b.can_resume) buttons.push(button("이어서 보내기", () => act(() => api.resumeOverdueMessage(id)), "primary"));
      if (hooks.onOpenOverdue) buttons.push(button("받을 사람 보기", hooks.onOpenOverdue, "btn btn-quiet"));
      if (buttons.length) out.push(actions(...buttons));
      return out;
    },
    hooks,
  );
}

function purchaseLine(row) {
  const estimate = row.estimate;
  if (!estimate) return null;
  if (estimate.unavailable) return "금액은 지금 조회할 수 없어요. [초안 보기]에서 다시 확인해 주세요.";
  const missing = estimate.missing_price_count > 0 ? ` · 가격 없는 항목 ${estimate.missing_price_count}건` : "";
  return `어림 금액 ${won(estimate.estimated_total)}${missing}`;
}

// 초안 승인 카드: 제목·권수(구매 요청서는 항목 수·어림 금액), [승인]·[초안 보기]
// kind는 승인 목록의 묶음 이름(curations | purchases)이다.
export function draftCard(kind, id, hooks) {
  return card(
    () => api.approvalGet(kind, id),
    (row, act) => {
      const size = kind === "curations" ? `${row.books.length}권` : `${row.items.length}종`;
      const out = lines(`${DRAFT_NAMES[kind]} "${row.title}" · ${size}`, kind === "purchases" ? purchaseLine(row) : null);
      const open = button("초안 보기", () => hooks.onOpenDraft(kind, id), "btn btn-quiet");
      if (row.status === "pending_approval") {
        const approve = button(
          "승인",
          () => {
            if (confirm(APPROVE_CONFIRM[kind])) act(() => api.approve(kind, id));
          },
          "primary",
        );
        out.push(actions(approve, open));
      } else {
        const text = DRAFT_DONE[row.status] || STATUS_LABELS[row.status] || row.status;
        out.push(el("p", { className: "chat-card-state", text }), actions(open));
      }
      return out;
    },
    hooks,
  );
}
