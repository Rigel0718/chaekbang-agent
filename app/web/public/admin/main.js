// 관리자 화면 조립. 열 때 관리자 토큰으로 역할을 확인하고, 아니면 로그인 화면으로 간다.
import { api, goLogin, requireRole } from "../shared/api.js";
import { createApprovals } from "./approvals.js";
import { createChat } from "./chat.js";
import { attachClassify } from "./classify.js";
import { createClosures } from "./closures.js";
import { createCollection } from "./collection.js";
import { createGuide } from "./guide.js";
import { createImports } from "./imports.js";
import { createMembers } from "./members.js";
import { createOverdue } from "./overdue.js";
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

// 연체 안내와 장서는 자체 대출 기관만, 장서 가져오기는 외부 대출 기관만 쓴다. 운영 방식은 여기서 한 번 읽는다.
// 기관 정보를 못 읽으면 모두 숨긴 채 둔다(서버 409가 방어선). 회원·도서관 안내는 두 방식 모두 보인다.
let overdueEnabled = false;
let collectionEnabled = false;
let importsEnabled = false;
let libraryMode = null; // [오늘]의 셋째 줄: "internal" | "external" | null(못 읽음)
async function loadLibrary() {
  try {
    const mode = (await api.library()).loan_mode;
    if (mode === "internal") {
      overdueEnabled = true;
      $("tab-overdue").hidden = false;
      $("group-templates").hidden = false;
      collectionEnabled = true;
      $("tab-collection").hidden = false;
      libraryMode = "internal";
    } else if (mode === "external") {
      importsEnabled = true;
      $("tab-imports").hidden = false;
      libraryMode = "external";
    }
  } catch (error) {
    if (error.kind === "unauthorized") onUnauthorized();
  }
}

// 승인 목록 묶음과 승인 대기 수를 세는 종류. 연체 안내 양식은 자체 대출 기관만 쓴다.
function enabledKinds() {
  return overdueEnabled ? ["curations", "templates", "purchases"] : ["curations", "purchases"];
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

await loadLibrary();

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
// [도서 분류]: 운영 방식에 따라 둘 중 하나만 보인다
for (const where of ["imports", "collection"]) {
  attachClassify({
    button: $(`classify-${where}`),
    result: $(`classify-${where}-result`),
    error: $(`classify-${where}-error`),
    onUnauthorized,
  });
}

const tabs = {
  today: createToday({
    date: $("today-date"),
    list: $("today-list"),
    hours: $("today-hours"),
    edit: $("today-guide"),
    chat: $("today-chat"),
    mode: () => libraryMode,
    enabledKinds,
    onPendingCount: setPendingCount,
    onUnauthorized,
  }),
  chat: createChat({
    panel: $("panel-chat"),
    empty: $("chat-empty"),
    examples: $("chat-examples"),
    exampleSet: () => (overdueEnabled ? "internal" : "other"),
    thread: $("chat-thread"),
    form: $("chat-form"),
    input: $("chat-input"),
    send: $("chat-send"),
    newChat: $("chat-new"),
    onDone: refreshPendingCount,
    onOpenDraft: openDraft,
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
    onOpenChat: () => {
      location.hash = "chat";
    },
    onUnauthorized,
  }),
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
  collection: createCollection({
    searchForm: $("collection-form"),
    q: $("collection-q"),
    all: $("collection-all"),
    error: $("collection-error"),
    table: $("collection-table"),
    more: $("collection-more"),
    open: $("register-open"),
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
    onUnauthorized,
  }),
  members: createMembers({
    searchForm: $("member-search"),
    q: $("member-q"),
    error: $("member-error"),
    table: $("member-table"),
    more: $("member-more"),
    open: $("member-open"),
    form: $("member-form"),
    number: $("member-number"),
    name: $("member-name"),
    phone: $("member-phone"),
    submit: $("member-submit"),
    close: $("member-close"),
    formError: $("member-form-error"),
    notice: $("member-notice"),
    sort: $("member-sort"),
    mode: () => libraryMode,
    onUnauthorized,
  }),
  // [도서관 안내]: 위 칸 안내 양식, 아래 칸 임시 휴관일. 두 칸은 따로 저장한다.
  guide: {
    show() {
      guideForm.show();
      closures.show();
    },
  },
};

let current = null;

function tabName() {
  const name = location.hash.slice(1);
  if (!(name in tabs)) return DEFAULT_TAB;
  if (name === "overdue" && !overdueEnabled) return DEFAULT_TAB;
  if (name === "imports" && !importsEnabled) return DEFAULT_TAB;
  if (name === "collection" && !collectionEnabled) return DEFAULT_TAB;
  return name;
}

function showTab() {
  const name = tabName();
  if (name === current) return;
  current = name;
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
