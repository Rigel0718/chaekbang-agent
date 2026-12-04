// 파일 등록([도서 목록]의 [도서 등록] 창 "파일" 칸, 두 운영 방식): 엑셀·CSV 목록으로 여러 권을 한 번에 등록한다.
// 파일 올리기 → 요약 한 줄·등록할 도서·확인할 행 → [등록](또는 미리 보기 삭제). 이미 등록된 등록번호의 행은 서버가 건너뛴다.
// "파일"을 고를 때마다 지난 기록을 다시 읽고, 창을 닫으면 파일 선택·열 고르기·요약을 비운다. 파일 내용은 화면이 읽지 않고 서버로 보내기만 한다.
// 변수 이름 record는 파일 등록 기록(HoldingImportRead), row는 그 행(HoldingImportRow)에만 쓴다(테스트가 본다).
import { api, GENERIC_ERROR } from "../shared/api.js";
import { button, el, when } from "../shared/dom.js";
import { alertBox, emptyLine, skeletonItems, skeletonTable } from "./ui.js";

const RECORD_LIMIT = 20;
const PAGE = 20;
const DELETE_CONFIRM = "이 미리 보기를 삭제할까요? 도서 목록은 바뀌지 않아요.";

// 서버의 표준 열 이름(`app/library/importing/columns.py`의 LABELS)과 같다.
const FIELD_LABELS = {
  accession_number: "등록번호",
  title: "도서명",
  author: "저자",
  isbn: "ISBN",
  publisher: "출판사",
  published_date: "발행일",
  call_number: "청구기호",
  separate_mark: "별치기호",
  shelf_location: "자료실",
  acquisition: "수입구분",
  price: "가격",
  donor: "기증처",
  kdc: "분류기호",
  addition_code: "부가기호",
};
const FLAG_LABELS = {
  invalid_isbn: "ISBN 형식 오류",
  purchased_without_isbn: "매입인데 ISBN 없음",
  purchased_without_price: "매입인데 가격 없음",
};
const STATUS_LABELS = { preview: "미리 보기", applied: "등록함" };
const ROW_COLUMNS = ["행", "등록번호", "도서명", "저자", "사유"];
const CREATED_COLUMNS = ["등록번호", "도서명", "저자"];
const NO_FILE = "고른 파일이 없어요";

function fileSize(bytes) {
  return `${Math.max(1, Math.round(bytes / 1024)).toLocaleString("ko-KR")}KB`;
}

// ui: { form, file, fileName, submit, columns, error, summary, list, onUnauthorized() }
export function createImports(ui) {
  let latestId = null; // 가장 최근 기록. [등록]은 이 기록이 미리 보기일 때만 있다.
  let view = 0; // 화면을 비우거나 다른 기록을 열면 늘어난다. 늦게 온 응답을 버린다.
  let openId = null; // 요약을 연 기록. 목록에서 표시한다.
  let busy = false;

  // 고른 파일 이름·크기와 [올리기] 꺼짐. 파일 선택이 바뀌거나 비워질 때 부른다.
  function syncFile() {
    const file = ui.file.files[0];
    ui.fileName.textContent = file ? `${file.name} · ${fileSize(file.size)}` : NO_FILE;
    ui.form.classList.toggle("has-file", Boolean(file));
    ui.submit.disabled = busy || !file;
  }

  function setBusy(value) {
    busy = value;
    ui.submit.disabled = value || !ui.file.files[0];
    ui.file.disabled = value;
    for (const node of ui.summary.querySelectorAll("[data-action]")) node.disabled = value;
    for (const node of ui.columns.querySelectorAll("button")) node.disabled = value;
  }

  function fail(error) {
    if (error.kind === "unauthorized") return ui.onUnauthorized();
    ui.error.textContent = error.detail || GENERIC_ERROR;
  }

  function clearColumns() {
    ui.columns.replaceChildren();
  }

  function markOpen() {
    for (const item of ui.list.querySelectorAll("[data-record]")) {
      const open = item.dataset.record === String(openId);
      item.classList.toggle("is-open", open);
      item.firstChild.setAttribute("aria-current", String(open));
    }
  }

  function clearView() {
    view += 1;
    openId = null;
    markOpen();
    ui.error.textContent = "";
    ui.summary.replaceChildren();
  }

  // 필수 열을 찾지 못했을 때: 못 찾은 열마다 파일의 머리글에서 고른다. mapping은 앞에서 고른 값을 이어 간다.
  function showColumnPicker(missing, headers, mapping) {
    const fields = missing.map((label) => Object.keys(FIELD_LABELS).find((field) => FIELD_LABELS[field] === label));
    const selects = [];
    clearColumns();
    for (const field of fields.filter(Boolean)) {
      const select = el("select", { attrs: { "aria-label": `${FIELD_LABELS[field]} 열` } });
      select.append(el("option", { text: "머리글 고르기", attrs: { value: "" } }));
      select.append(...headers.map((header) => el("option", { text: header, attrs: { value: header } })));
      selects.push([field, select]);
      ui.columns.append(el("label", { className: "column-pick", children: [el("span", { text: `${FIELD_LABELS[field]} 열` }), select] }));
    }
    ui.columns.append(
      button("다시 올리기", () => {
        if (selects.some(([, select]) => !select.value)) return;
        const chosen = { ...mapping };
        for (const [field, select] of selects) chosen[field] = select.value;
        upload(chosen);
      }, "primary"),
    );
  }

  async function upload(mapping) {
    const file = ui.file.files[0];
    if (!file || busy) return;
    clearView();
    const mine = view;
    setBusy(true);
    try {
      const record = await api.importUpload(file, mapping);
      if (mine !== view) return;
      // 같은 파일을 다시 올려 기록이 또 생기지 않게 파일 선택을 비운다(열 고르기가 필요한 422는 남긴다)
      ui.form.reset();
      syncFile();
      clearColumns();
      await loadList();
      await openRecord(record.id);
    } catch (error) {
      if (mine !== view) return;
      const missing = error.body && error.body.missing;
      const headers = error.body && error.body.headers;
      // 머리글이 없으면(빈 파일 등) 고를 것이 없어 서버 문구만 보인다
      if (error.kind === "invalid" && missing && headers && headers.length) showColumnPicker(missing, headers, mapping);
      else clearColumns();
      fail(error);
    } finally {
      setBusy(false);
    }
  }

  // 요약 한 줄. 예전 기록(결과에 existing이 없음)은 없는 값을 0으로 본다
  function summaryLine(record) {
    const summary = record.summary;
    const create = summary.create || 0;
    const existing = summary.existing || 0;
    const skipped = summary.skipped || 0;
    const done = record.status === "applied";
    let text = done ? `${create}권을 등록했어요.` : `${create}권을 등록해요.`;
    const skips = [];
    if (existing) skips.push(`이미 등록된 등록번호 ${existing}권`);
    if (skipped) skips.push(`읽지 못한 행 ${skipped}행`);
    if (skips.length) text += ` ${skips.join("과 ")}은 ${done ? "건너뛰었어요." : "건너뛰어요."}`;
    return text;
  }

  function renderSummary(record) {
    const summary = record.summary;
    const box = el("div", { className: "row detail-box" });
    box.append(el("p", { className: "row-title", text: `${record.filename} · ${STATUS_LABELS[record.status] || record.status}` }));
    box.append(el("p", { text: summaryLine(record) }));
    // 예전 기록의 상태 열(status)처럼 지금 읽지 않는 필드는 빼고 보인다
    const mapped = Object.entries(record.column_mapping)
      .filter(([field]) => FIELD_LABELS[field])
      .map(([field, header]) => `${FIELD_LABELS[field]} ← ${header}`)
      .join(", ");
    box.append(el("p", { className: "row-meta", text: `인식한 열: ${mapped}` }));

    // 등록할 도서(등록한 기록은 등록한 도서): create 행만 20줄씩
    if (summary.create) {
      const created = el("div", {});
      box.append(el("p", { className: "row-meta", text: record.status === "applied" ? "등록한 도서" : "등록할 도서" }), created);
      openCreated(record.id, created);
    }

    const filters = [];
    if (summary.skipped) filters.push([`건너뜀 ${summary.skipped}`, { outcome: "skipped" }]);
    for (const [flag, label] of Object.entries(FLAG_LABELS)) {
      if (summary.flags && summary.flags[flag]) filters.push([`${label} ${summary.flags[flag]}`, { flag }]);
    }
    const rows = el("div", {});
    if (filters.length) {
      const buttons = el("div", { className: "detail-actions" });
      buttons.append(el("span", { className: "row-meta", text: "확인할 행" }));
      for (const [label, filter] of filters) buttons.append(button(label, () => openRows(record.id, filter, rows)));
      box.append(buttons, rows);
    }
    if (record.status === "preview") {
      const actions = el("div", { className: "detail-actions" });
      if (record.status === "preview" && record.id === latestId) {
        actions.append(button("등록", () => applyRecord(record.id, summary.create || 0), "primary"));
      }
      actions.append(button("삭제", () => deleteRecord(record.id), "btn btn-quiet danger"));
      for (const node of actions.children) node.setAttribute("data-action", "");
      box.append(actions);
    }
    ui.summary.replaceChildren(box);
  }

  async function openRecord(id) {
    clearView();
    const mine = view;
    try {
      const record = await api.importGet(id);
      if (mine !== view) return;
      openId = record.id;
      markOpen();
      renderSummary(record);
    } catch (error) {
      if (mine === view) fail(error);
    }
  }

  function rowReason(row) {
    return row.skip_reason || row.flags.map((flag) => FLAG_LABELS[flag] || flag).join(", ");
  }

  function rowCells(row) {
    const values = [String(row.row_no), row.accession_number, row.title, row.author, rowReason(row)];
    return el("tr", {
      children: values.map((value, index) => el("td", { text: value || "-", attrs: { "data-label": ROW_COLUMNS[index] } })),
    });
  }

  // 등록할 도서: create 행의 등록번호·도서명·저자를 20줄씩 보인다
  async function openCreated(id, host) {
    const body = el("tbody", {});
    const head = el("thead", { children: [el("tr", { children: CREATED_COLUMNS.map((name) => el("th", { text: name })) })] });
    const table = el("table", { className: "items", children: [head, body] });
    const more = button("더 보기", () => load());
    more.hidden = true;
    host.replaceChildren(skeletonTable(CREATED_COLUMNS.length));
    const mine = view;
    let offset = 0;

    async function load() {
      more.disabled = true;
      try {
        const page = await api.importRows(id, { outcome: "create" }, offset, PAGE);
        if (mine !== view) return; // 다른 기록을 열었다
        if (offset === 0) host.replaceChildren(table, more);
        body.append(
          ...page.items.map((row) =>
            el("tr", {
              children: [row.accession_number, row.title, row.author].map((value, index) =>
                el("td", { text: value || "-", attrs: { "data-label": CREATED_COLUMNS[index] } }),
              ),
            }),
          ),
        );
        offset += page.items.length;
        more.hidden = offset >= page.total;
      } catch (error) {
        if (mine !== view) return;
        if (offset === 0) host.replaceChildren();
        fail(error);
      } finally {
        more.disabled = false;
      }
    }

    await load();
  }

  // 확인할 행: 고른 종류의 행을 20줄씩 보인다
  async function openRows(id, filter, host) {
    const body = el("tbody", {});
    const head = el("thead", { children: [el("tr", { children: ROW_COLUMNS.map((name) => el("th", { text: name })) })] });
    const more = button("더 보기", () => load());
    more.hidden = true;
    host.replaceChildren(el("table", { className: "items", children: [head, body] }), more);
    const table = host.firstChild;
    let offset = 0;

    async function load() {
      more.disabled = true;
      try {
        const page = await api.importRows(id, filter, offset, PAGE);
        if (host.firstChild !== table) return; // 다른 종류를 눌렀다
        body.append(...page.items.map(rowCells));
        offset += page.items.length;
        more.hidden = offset >= page.total;
      } catch (error) {
        fail(error);
      } finally {
        more.disabled = false;
      }
    }

    await load();
  }

  async function applyRecord(id, count) {
    if (busy || !confirm(`${count}권을 등록할까요?`)) return;
    ui.error.textContent = "";
    const mine = view;
    setBusy(true);
    try {
      await api.importApply(id);
      // 성공은 알리지 않고 목록과 요약을 다시 읽는다
      await loadList();
      if (mine === view) await openRecord(id);
    } catch (error) {
      if (mine === view) fail(error);
    } finally {
      setBusy(false);
    }
  }

  async function deleteRecord(id) {
    if (busy || !confirm(DELETE_CONFIRM)) return;
    ui.error.textContent = "";
    const mine = view;
    setBusy(true);
    try {
      await api.importDelete(id);
      if (mine === view) clearView();
      await loadList();
    } catch (error) {
      if (mine === view) fail(error);
    } finally {
      setBusy(false);
    }
  }

  function recordItem(record) {
    const summary = record.summary;
    const head = button("", () => openRecord(record.id), "row-head");
    head.append(
      el("span", {
        children: [
          el("span", { className: "row-title", text: record.filename }),
          el("br"),
          el("span", {
            className: "row-meta",
            text: `${when(record.created_at)} · 등록 ${summary.create || 0} · 이미 등록됨 ${summary.existing || 0} · 건너뜀 ${summary.skipped || 0}`,
          }),
        ],
      }),
      el("span", { className: "status-badge", text: STATUS_LABELS[record.status] || record.status }),
    );
    const kind = record.status === "applied" ? "record-applied" : "record-preview";
    return el("li", { className: `row ${kind}`, attrs: { "data-record": String(record.id) }, children: [head] });
  }

  async function loadList() {
    try {
      const page = await api.importList(RECORD_LIMIT);
      latestId = page.items.length ? page.items[0].id : null;
      ui.list.replaceChildren(
        ...(page.items.length
          ? page.items.map(recordItem)
          : [emptyLine("아직 파일로 등록한 적이 없어요.", "li")]),
      );
      markOpen();
    } catch (error) {
      if (error.kind === "unauthorized") return ui.onUnauthorized();
      latestId = null;
      ui.list.replaceChildren(alertBox(error.detail || GENERIC_ERROR, { tag: "li" }));
    }
  }

  ui.form.addEventListener("submit", (event) => {
    event.preventDefault();
    upload();
  });
  // 파일을 새로 고르면 앞 파일의 열 고르기를 지운다
  ui.file.addEventListener("change", () => {
    clearColumns();
    ui.error.textContent = "";
    syncFile();
  });

  // 창을 닫을 때: 열어 둔 것을 모두 비운다(늦게 온 응답은 view로 버린다)
  function reset() {
    clearView();
    clearColumns();
    ui.form.reset();
    syncFile();
    latestId = null;
    ui.list.replaceChildren();
  }

  return {
    // "파일"을 고를 때
    show() {
      reset();
      ui.list.replaceChildren(...skeletonItems());
      loadList();
    },
    reset,
  };
}
