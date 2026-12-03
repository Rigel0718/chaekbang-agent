// 관리자 화면의 상태 부품: 기다림 뼈대 줄, 알림 띠(오류·경고), 빈 결과 한 줄. 모양은 shared/base.css에 있다.
import { el } from "../shared/dom.js";

export const SKELETON_ROWS = 3;

function lines(count) {
  return Array.from({ length: count }, () => el("span", { className: "skeleton-line" }));
}

// 목록(ul) 자리의 뼈대 줄. 움직이지 않는다.
export function skeletonItems() {
  return Array.from({ length: SKELETON_ROWS }, () =>
    el("li", { className: "row skeleton-row", attrs: { "aria-hidden": "true" }, children: lines(2) }),
  );
}

// 표 자리의 뼈대: 열 수만큼 칸이 있는 줄 셋
export function skeletonTable(columns) {
  const rows = Array.from({ length: SKELETON_ROWS }, () =>
    el("tr", { children: lines(columns).map((line) => el("td", { children: [line] })) }),
  );
  return el("table", { className: "grid skeleton-table", attrs: { "aria-hidden": "true" }, children: [el("tbody", { children: rows })] });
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
