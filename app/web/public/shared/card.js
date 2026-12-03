// 책 카드 하나를 검색 결과·찾은 책·추천·비슷한 책에 모두 쓴다.
// 책 값은 book 변수의 속성으로만 읽는다(필드 계약 테스트가 이 형태를 모은다).
// 서버 값은 textContent로만 넣는다. 주소는 safeUrl을 거친다.
// 비슷한 책은 카드 안에 펼치지 않는다. [비슷한 책 찾기]를 누르면 대화가 대화 줄에 결과를 더한다(chat.js).

export function basketLabel(inBasket) {
  return inBasket ? "담김" : "담기";
}

// http·https 주소만 쓴다. 그 밖의 주소(javascript: 등)는 null이다.
export function safeUrl(url) {
  if (typeof url !== "string") return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : null;
  } catch {
    return null;
  }
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

export function formatSynced(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return date.toLocaleString("ko-KR", {
    month: "long",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

// 저자 · 출판사 줄. 출판사만 이름표를 붙인다(저자 값에는 "글", "옮김" 같은 역할이 이미 있다).
// 출판사가 없으면 저자만, 둘 다 없으면 빈 글자다. 카드와 담은 책 줄이 같이 쓴다.
export function metaLine(book) {
  const parts = [];
  if (book.author) parts.push(book.author);
  if (book.publisher) parts.push(`출판사 ${book.publisher}`);
  return parts.join(" · ");
}

export function statusText(book) {
  if (book.available_count > 0) return `대출 가능 ${book.available_count}권`;
  if (book.on_loan_count > 0) return "모두 대출 중";
  return "대출 가능한 책이 없어요";
}

function coverNode(book) {
  const box = element("div", "cover");
  const url = safeUrl(book.cover_url);
  const placeholder = () => {
    box.replaceChildren();
    box.classList.add("cover-empty");
    box.append(element("span", "cover-letter", (book.title || "?").slice(0, 1)));
  };
  if (!url) {
    placeholder();
    return box;
  }
  const img = element("img");
  img.alt = `${book.title} 표지`;
  img.loading = "lazy";
  img.referrerPolicy = "no-referrer";
  img.addEventListener("error", placeholder);
  img.src = url;
  box.append(img);
  return box;
}

function sourceLine(book) {
  const line = element("p", "source");
  if (!book.cover_source) return line;
  const link = safeUrl(book.product_url);
  line.append("표지: ");
  if (link) {
    const anchor = element("a", null, book.cover_source);
    anchor.target = "_blank";
    anchor.rel = "noopener noreferrer";
    anchor.href = link;
    line.append(anchor);
  } else {
    line.append(book.cover_source);
  }
  return line;
}

function extraLine(book, kind) {
  if (kind === "recommend" && book.reason) return element("p", "extra reason", book.reason);
  if (kind === "similar" && book.basis_text && book.basis_text.length > 0) {
    return element("p", "extra basis", book.basis_text.join(" · "));
  }
  return null;
}

// options: { onSimilar(book), basket: { has(id), toggle(book) } }
// kind: summary | recommend | similar. 모든 카드에 같은 버튼 둘이 있다.
export function createCard(book, kind, options) {
  const card = element("article", `card card-${kind}`);
  card.dataset.id = String(book.library_book_id);

  const main = element("div", "card-main");
  const info = element("div", "info");
  info.append(element("h3", "title", book.title));
  const meta = metaLine(book);
  if (meta) info.append(element("p", "meta", meta));
  const status = element("p", "status", statusText(book));
  if (book.available_count > 0) status.classList.add("available");
  info.append(status);
  const synced = book.status_synced_at ? formatSynced(book.status_synced_at) : null;
  if (synced) info.append(element("p", "synced", `대출 상태 ${synced} 기준`));
  const shelf = [book.shelf_location, book.call_number].filter(Boolean).join(" · ");
  if (shelf) info.append(element("p", "shelf", `서가 ${shelf}`));
  const extra = extraLine(book, kind);
  if (extra) info.append(extra);
  main.append(coverNode(book), info);

  const actions = element("div", "actions");
  const similar = element("button", "btn btn-similar", "비슷한 책 찾기");
  similar.type = "button";
  similar.addEventListener("click", () => options.onSimilar(book));
  const basket = element("button", "btn btn-basket", basketLabel(options.basket.has(book.library_book_id)));
  basket.type = "button";
  basket.dataset.id = String(book.library_book_id);
  basket.addEventListener("click", () => options.basket.toggle(book));
  actions.append(similar, basket);

  card.append(main, sourceLine(book), actions);
  return card;
}
