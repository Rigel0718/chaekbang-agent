// 관리자 화면의 상태 부품: 기다림 뼈대 줄, 알림 띠(오류·경고), 빈 결과 한 줄. 모양은 shared/base.css에 있다.
import { el } from "../shared/dom.js";

export const SKELETON_ROWS = 3;
// 뼈대는 읽기가 이보다 오래 걸릴 때만 보인다. 빠른 응답에서 탭을 바꿀 때마다 한 프레임 깜박이지 않게(change polish-screens-feedback)
export const SKELETON_DELAY_MS = 300;

function lines(count) {
  return Array.from({ length: count }, () => el("span", { className: "skeleton-line" }));
}

// 자리는 처음부터 차지하고(화면이 뛰지 않음) SKELETON_DELAY_MS 뒤에 보인다. 그 전에 결과로 바뀌면 끝내 보이지 않는다
function late(node) {
  node.style.visibility = "hidden";
  setTimeout(() => {
    node.style.visibility = "";
  }, SKELETON_DELAY_MS);
  return node;
}

// 줄 자리의 뼈대 글줄(오늘 운영 시간 등)
export function skeletonLines(count) {
  return lines(count).map(late);
}

// 목록(ul) 자리의 뼈대 줄. 움직이지 않는다.
export function skeletonItems() {
  return Array.from({ length: SKELETON_ROWS }, () =>
    late(el("li", { className: "row skeleton-row", attrs: { "aria-hidden": "true" }, children: lines(2) })),
  );
}

// 표 자리의 뼈대: 열 수만큼 칸이 있는 줄 셋
export function skeletonTable(columns) {
  const rows = Array.from({ length: SKELETON_ROWS }, () =>
    el("tr", { children: lines(columns).map((line) => el("td", { children: [line] })) }),
  );
  return late(
    el("table", { className: "grid skeleton-table", attrs: { "aria-hidden": "true" }, children: [el("tbody", { children: rows })] }),
  );
}

// 알림 띠: 오류(기본)나 경고. 다음 행동이 있으면 버튼 하나를 붙인다. 목록 안이면 tag를 "li"로.
export function alertBox(text, { warn = false, action = null, tag = "div" } = {}) {
  const box = el(tag, { className: warn ? "alert alert-warn" : "alert alert-error", attrs: { role: "alert" } });
  box.append(el("p", { text }));
  if (action) box.append(action);
  return box;
}

// 빈 결과 한 줄(지금 문구). 목록 안이면 tag를 "li"로.
export function emptyLine(text, tag = "p") {
  return el(tag, { className: "empty-note", text });
}

// 등록일(시각 값)은 그 지역 날짜로
export function registeredOn(value) {
  return new Date(value).toLocaleDateString("ko-KR", { dateStyle: "medium" });
}

// 창의 이름표와 값 한 줄. 값이 없으면 "-"
export function fact(label, value) {
  return el("div", { className: "fact", children: [el("dt", { text: label }), el("dd", { text: value || "-" })] });
}
