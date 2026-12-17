// 관리자 화면 조립. 열 때 관리자 토큰으로 역할을 확인하고, 아니면 로그인 화면으로 간다.
import { api, goLogin, requireRole } from "../shared/api.js";
import { createApprovals } from "./approvals.js";
import { createChat } from "./chat.js";
import { attachClassify } from "./classify.js";
import { createClosures } from "./closures.js";
import { createCollection } from "./collection.js";
import { createHoldingInfo } from "./holding-info.js";
import { createGuide } from "./guide.js";
import { createImports } from "./imports.js";
import { createMembers } from "./members.js";
import { createOverdue } from "./overdue.js";
import { createOverdueTemplate } from "./overdue-template.js";
import { createRegistration } from "./registration.js";
import { createRequests } from "./requests.js";
import { createToday } from "./today.js";

const me = await requireRole("admin");

const $ = (id) => document.getElementById(id);
const DEFAULT_TAB = "today";

$("org").textContent = me.library_name;
$("login-id").textContent = me.login_id;

// 쓰는 중에 401이면 토큰을 지우고 로그인 화면으로 간다
function onUnauthorized() {
  goLogin();
}

// 승인 목록 묶음과 승인 대기 수를 세는 종류
function enabledKinds() {
  return ["curations", "purchases"];
}

// [승인 목록] 탭 배지. [오늘]이 센 수도 여기로 온다.
function setPendingCount(count) {
  const badge = $("pending-count");
  badge.textContent = String(count);
  badge.hidden = count === 0;
}

async function refreshPendingCount() {
  try {
    const lists = await Promise.all(enabledKinds().map((kind) => api.approvalPending(kind)));
    setPendingCount(lists.reduce((sum, list) => sum + list.length, 0));
  } catch (error) {
    if (error.kind === "unauthorized") onUnauthorized();
  }
}

// 운영 대화의 [초안 보기]: 승인 목록 탭에서 그 초안을 펼친다. 운영 대화 내용은 숨긴 채 남는다
function openDraft(kind, id) {
  tabs.approvals.reveal(kind, id);
  if (current === "approvals") tabs.approvals.show();
  else location.hash = "approvals";
}

const guideForm = createGuide({
  form: $("guide-form"),
  contact: $("guide-phone"),
  loanLimit: $("guide-loan-limit"),
  loanDays: $("guide-loan-days"),
  holidays: $("guide-holidays"),
  due: $("guide-due"),
  hours: $("guide-hours"),
  entries: $("guide-entries"),
  addEntry: $("guide-entry-add"),
  error: $("guide-error"),
  submit: $("guide-submit"),
  saved: $("guide-saved"),
  onUnauthorized,
});
const closures = createClosures({
  form: $("closure-form"),
  date: $("closure-date"),
  reason: $("closure-reason"),
  submit: $("closure-submit"),
  error: $("closure-error"),
  table: $("closure-table"),
  onUnauthorized,
});
const overdueTemplate = createOverdueTemplate({
  form: $("overdue-template-form"),
  body: $("overdue-template-body"),
  count: $("overdue-template-count"),
  badge: $("overdue-template-default"),
  reset: $("overdue-template-reset"),
  submit: $("overdue-template-submit"),
  error: $("overdue-template-error"),
  saved: $("overdue-template-saved"),
  onUnauthorized,
});
// [도서 분류]: [도서 목록] 칸 머리 한 곳
attachClassify({
  button: $("classify-collection"),
  result: $("classify-collection-result"),
  error: $("classify-collection-error"),
  onUnauthorized,
});

const tabs = {
  today: createToday({
    date: $("today-date"),
    list: $("today-list"),
    hours: $("today-hours"),
    edit: $("today-guide"),
    chat: $("today-chat"),
    enabledKinds,
    onPendingCount: setPendingCount,
    onUnauthorized,
  }),
  chat: createChat({
    panel: $("panel-chat"),
    empty: $("chat-empty"),
    examples: $("chat-examples"),
    thread: $("chat-thread"),
    form: $("chat-form"),
    input: $("chat-input"),
    send: $("chat-send"),
    newChat: $("chat-new"),
    onDone: refreshPendingCount,
    onOpenDraft: openDraft,
    onOpenOverdue() {
      location.hash = "overdue";
    },
    onUnauthorized,
  }),
  approvals: createApprovals({
    root: $("panel-approvals"),
    note: $("approvals-note"),
    enabledKinds,
    pendingButton: $("view-pending"),
    allButton: $("view-all"),
    onChanged: refreshPendingCount,
    onUnauthorized,
  }),
  requests: createRequests({
    list: $("list-requests"),
    more: $("more-requests"),
    onUnauthorized,
  }),
  overdue: createOverdue({
    summary: $("overdue-summary"),
    list: $("list-overdue"),
    open: $("message-open"),
    error: $("message-error"),
    stopped: $("message-stopped"),
    dialog: $("message-dialog"),
    close: $("message-close"),
    body: $("message-body"),
    onUnauthorized,
  }),
  registration: createRegistration({
    form: $("candidate-form"),
    isbn: $("candidate-isbn"),
    title: $("candidate-title"),
    author: $("candidate-author"),
    publisher: $("candidate-publisher"),
    accession: $("candidate-accession"),
    submit: $("candidate-submit"),
    fileForm: $("candidate-file-form"),
    file: $("candidate-file"),
    fileName: $("candidate-file-name"),
    fileSubmit: $("candidate-file-submit"),
    addError: $("candidate-add-error"),
    notice: $("candidate-notice"),
    listError: $("candidate-list-error"),
    lookup: $("candidate-lookup"),
    progress: $("lookup-progress"),
    stopped: $("lookup-stopped"),
    register: $("candidate-register"),
    clear: $("candidate-clear"),
    groups: {
      waiting: { count: $("waiting-count"), table: $("waiting-table"), more: $("waiting-more") },
      ready: { count: $("ready-count"), table: $("ready-table"), more: $("ready-more") },
      review: { count: $("review-count"), table: $("review-table"), more: $("review-more") },
    },
    dialog: $("candidate-dialog"),
    close: $("candidate-close"),
    body: $("candidate-body"),
    dialogError: $("candidate-dialog-error"),
    onUnauthorized,
  }),
  collection: createCollection({
    searchForm: $("collection-form"),
    q: $("collection-q"),
    all: $("collection-all"),
    error: $("collection-error"),
    table: $("collection-table"),
    more: $("collection-more"),
    // 줄을 누르면 뜨는 "도서 정보" 창(읽기만)
    info: createHoldingInfo({
      dialog: $("holding-info-dialog"),
      close: $("holding-info-close"),
      body: $("holding-info-body"),
      onUnauthorized,
    }),
    open: $("register-open"),
    dialog: $("register-dialog"),
    form: $("register-form"),
    isbn: $("register-isbn"),
    found: $("register-found"),
    titleField: $("register-title-field"),
    title: $("register-title"),
    authorField: $("register-author-field"),
    author: $("register-author"),
    accession: $("register-accession"),
    call: $("register-call"),
    acquisition: $("register-acquisition"),
    priceField: $("register-price-field"),
    price: $("register-price"),
    donorField: $("register-donor-field"),
    donor: $("register-donor"),
    submit: $("register-submit"),
    close: $("register-close"),
    formError: $("register-error"),
    pickSingle: $("register-pick-single"),
    pickFile: $("register-pick-file"),
    single: $("register-single"),
    file: $("register-file"),
    // [도서 등록] 창의 "파일" 칸. "파일"을 고를 때마다 지난 파일 등록을 읽는다
    imports: createImports({
      form: $("import-form"),
      file: $("import-file"),
      fileName: $("import-file-name"),
      submit: $("import-submit"),
      columns: $("import-columns"),
      error: $("import-error"),
      summary: $("import-summary"),
      list: $("list-imports"),
      onUnauthorized,
    }),
    onUnauthorized,
  }),
  members: createMembers({
    searchForm: $("member-search"),
    q: $("member-q"),
    error: $("member-error"),
    table: $("member-table"),
    more: $("member-more"),
    open: $("member-open"),
    dialog: $("member-dialog"),
    form: $("member-form"),
    number: $("member-number"),
    name: $("member-name"),
    phone: $("member-phone"),
    submit: $("member-submit"),
    close: $("member-close"),
    formError: $("member-form-error"),
    notice: $("member-notice"),
    sort: $("member-sort"),
    infoDialog: $("member-info-dialog"),
    infoClose: $("member-info-close"),
    infoBody: $("member-info-body"),
    infoError: $("member-info-error"),
    infoActivity: $("member-info-activity"),
    onUnauthorized,
  }),
  // [도서관 안내]: 위 칸 안내 양식, 그 아래 임시 휴관일, 맨 아래 연체 안내 양식.
  // 칸마다 따로 저장한다.
  guide: {
    show() {
      guideForm.show();
      closures.show();
      overdueTemplate.show();
    },
  },
};

let current = null;

function tabName() {
  const name = location.hash.slice(1);
  if (!(name in tabs)) return DEFAULT_TAB;
  return name;
}

function showTab() {
  const name = tabName();
  if (name === current) return;
  current = name;
  tabs.registration.stop(); // 탭을 떠나면 도서 정보 확인을 더 보내지 않는다
  for (const button of document.querySelectorAll(".tab")) {
    button.setAttribute("aria-selected", String(button.dataset.tab === name));
  }
  for (const panel of document.querySelectorAll(".panel")) panel.hidden = panel.dataset.panel !== name;
  tabs[name].show();
}

for (const button of document.querySelectorAll(".tab")) {
  button.addEventListener("click", () => {
    location.hash = button.dataset.tab;
  });
}
window.addEventListener("hashchange", showTab);

$("logout").addEventListener("click", async () => {
  tabs.registration.stop();
  try {
    await api.logout();
  } catch {
    // 이미 끊긴 토큰이어도 이 화면의 토큰은 지운다
  }
  goLogin();
});

// 뒤로 가기 캐시에서 돌아오면 회원 값이 든 화면을 비우고 토큰을 다시 확인한다
window.addEventListener("pageshow", async (event) => {
  if (!event.persisted) return;
  document.body.hidden = true;
  await requireRole("admin");
  document.body.hidden = false;
  current = null;
  showTab();
});

showTab();
refreshPendingCount();
