// [도서 목록]의 "도서 정보" 창: 줄을 누르면 등록할 때 저장된 값을 읽기로 보인다. 고치지 않는다.
// 변수 이름 holding은 HoldingRead, owned는 LibraryBookRead에만 쓴다(테스트가 본다).
import { api, GENERIC_ERROR } from "../shared/api.js";
import { createDialog } from "../shared/dialog.js";
import { el, won } from "../shared/dom.js";
import { cover } from "./registration.js";
import { alertBox, fact, registeredOn, skeletonLines } from "./ui.js";

const STATUS_LABELS = {
  available: "대출 가능",
  on_loan: "대출 중",
  lost: "분실",
  damaged: "훼손",
  withdrawn: "제적",
};
const ACQUISITION_LABELS = { purchased: "매입", donated: "기증", unknown: "모름" };
const SOURCE_NAMES = { manual: "한 권씩 등록", imported: "파일로 등록" };
const AUDIENCE_LABELS = { children: "어린이", general: "일반" };
const SKELETON_LINES = 6;

// ui: { dialog, close, body }, onUnauthorized()
export function createHoldingInfo(ui) {
  let view = 0; // 창을 열고 닫으면 늘어난다. 늦게 온 응답을 버린다

  const entry = createDialog({
    dialog: ui.dialog,
    closeButton: ui.close,
    onClose() {
      view += 1;
      ui.body.replaceChildren();
    },
  });

  function section(title, children) {
    return el("section", { children: [el("h3", { text: title }), ...children] });
  }

  function facts(items) {
    return el("dl", { className: "facts", children: items });
  }

  function registeredPart(holding) {
    return section("등록 정보", [
      facts([
        fact("등록번호", holding.accession_number),
        fact("등록일", registeredOn(holding.created_at)),
        fact("상태", STATUS_LABELS[holding.status] || holding.status),
        fact("청구기호", holding.call_number),
        fact("자료실", holding.shelf_location),
        fact("입수 구분", ACQUISITION_LABELS[holding.acquisition_type] || holding.acquisition_type),
        fact("구입가", won(holding.purchase_price)),
        // 기증처는 사람 이름일 수 있어 있는지만 보인다
        fact("기증처", holding.donor ? "저장돼 있어요" : null),
        fact("등록 방법", SOURCE_NAMES[holding.source] || holding.source),
      ]),
    ]);
  }

  function bookPart(owned, audience) {
    const about = facts([
      fact("도서명", owned.subtitle ? `${owned.title}: ${owned.subtitle}` : owned.title),
      fact("저자", owned.author),
      fact("출판사", owned.publisher),
      fact("발행일", owned.published_date),
      fact("정가", won(owned.list_price)),
      fact("ISBN", owned.isbn),
      fact("분류기호", owned.kdc),
      fact("이용 대상", AUDIENCE_LABELS[audience] || audience),
    ]);
    const parts = [el("div", { className: "found", children: [cover(owned, owned.title), about] })];
    if (owned.description) parts.push(el("p", { className: "found-text", text: owned.description }));
    return section("책", parts);
  }

  // from: 닫을 때 초점을 돌려줄 줄을 찾는 함수
  async function open(holding, from) {
    view += 1;
    const mine = view;
    const place = section("책", skeletonLines(SKELETON_LINES));
    ui.body.replaceChildren(place, registeredPart(holding));
    entry.open(from);
    try {
      const [owned, target] = await Promise.all([
        api.libraryBook(holding.library_book_id),
        api.bookAudience(holding.library_book_id),
      ]);
      if (mine === view) place.replaceWith(bookPart(owned, target.audience));
    } catch (error) {
      if (mine !== view) return;
      if (error.kind === "unauthorized") return ui.onUnauthorized();
      place.replaceWith(alertBox(error.detail || GENERIC_ERROR));
    }
  }

  return { open, close: () => entry.close() };
}
