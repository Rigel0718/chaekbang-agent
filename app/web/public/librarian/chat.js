// 대화 한 턴의 흐름: 찾은 책 카드(found) → 진행 문구(status) → 답과 추천 카드(answer) → done.
// 검색 카드 줄은 서버 세션에 남지 않는다. 사서의 문맥에 넣는 것은 자동완성에서 고른 책(sendSelected)뿐이다.
// 카드의 [비슷한 책 찾기]는 LLM 없이 비슷한 책 경로를 불러 대화 줄에 결과 블록을 더한다.
import { api, GENERIC_ERROR } from "../shared/api.js";
import { createCard } from "../shared/card.js";
import { readEvents } from "../shared/sse.js";
import { SCOPE_NAME } from "./scope.js";

const WAITING = "살펴보는 중…";
const BOOK_REQUEST_NOTE = "찾는 책이 없다면 희망도서를 신청해 주세요.";
const BOOK_REQUEST_BUTTON = "희망도서 신청";
const POPULAR_SOURCE_LABEL = "전국 인기 도서 출처: ";
const ASK_BUTTON = "AI 사서에게 묻기";
const SCOPE_BUTTON = "어린이 책에서 찾기";
const SCOPE_ON_NOTE = "어린이 책에서 찾을게요.";
const SCOPE_OFF_NOTE = "어린이 책을 빼고 찾을게요.";
const TOP_TITLE = "이 책을 찾으시나요?";
const SEARCH_EMPTY = "찾은 책이 없어요.";
const SIMILAR_EMPTY = "비슷한 책이 없어요.";
// 두 단계 결과의 위 단에 보이는 책 수(찾기 결과의 앞쪽). 나머지는 자동완성의 "모두 찾기"로 본다.
export const TWO_STEP_TOP_COUNT = 2;
// 찾기·주제 검색·모두 찾기를 기다리는 동안 보이는 카드 뼈대 수(움직이지 않는다)
export const SKELETON_COUNT = 2;
// 빈 대화의 예시 질문. 누르면 찾기 없이 AI 사서 대화로 바로 보낸다(main.js가 버튼을 만든다).
export const EXAMPLE_QUESTIONS = [
  "초등학생이 읽을 만한 책 추천해 주세요",
  "마음이 편해지는 소설 있어요?",
  "그림책 추천해 주세요",
  "이달의 추천 책 알려 주세요",
];
// 빈 대화의 "이달의 추천": 가장 최근 게시본 하나의 앞 3권
const PICKS_COUNT = 3;

const RIEUL = 8; // 종성 ㄹ의 번호

// 마지막 글자의 종성 번호. 받침이 없거나 한글이 아니면 0
function finalOf(text) {
  const code = text.charCodeAt(text.length - 1);
  return code >= 0xac00 && code <= 0xd7a3 ? (code - 0xac00) % 28 : 0;
}

// 마지막 글자가 받침 있는 한글이면 `과`, 아니면 `와`
function andJosa(text) {
  return finalOf(text) ? "과" : "와";
}

// 받침이 있으면 `으로`, 없거나 ㄹ이면 `로`
function byJosa(text) {
  const final = finalOf(text);
  return final && final !== RIEUL ? "으로" : "로";
}

// 전국 인기로 고른 책이 있는 답의 출처 한 줄. 없으면 null
export function popularSourceLine(answer) {
  return answer.popular_source ? `${POPULAR_SOURCE_LABEL}${answer.popular_source}` : null;
}

// 찾기 결과 맨 위의 제목. 이용자가 친 말 그대로다
export function searchTitle(query) {
  return `'${query}' 검색 결과`;
}

// 첫 책이 오타 유사로 맞았을 때의 한 줄. 그대로 맞은 책이 있으면 첫 책이 그 책이라 null이다
export function similarNote(books) {
  const similar = books.length > 0 ? books[0].similar_text : null;
  return similar ? `비슷한 '${similar}'${byJosa(similar)} 찾았어요.` : null;
}

// "'질의'와/과 관련된 책"
function relatedTitle(query) {
  return `'${query}'${andJosa(query)} 관련된 책`;
}

// "『제목』과/와 비슷한 책"
function similarTitle(title) {
  return `『${title}』${andJosa(title)} 비슷한 책`;
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// AI 사서 답을 기다리는 점 세 개. 움직임은 CSS의 이 요소에만 있다(움직임 줄이기면 멈춘다).
function dots() {
  const box = element("span", "dots");
  box.setAttribute("aria-hidden", "true");
  for (let i = 0; i < 3; i += 1) box.append(element("span"));
  return box;
}

// 찾기를 기다리는 책 카드 뼈대(표지 자리와 줄 셋). 움직이지 않는다.
function skeletons() {
  const box = element("div", "cards skeletons");
  box.setAttribute("aria-hidden", "true");
  for (let i = 0; i < SKELETON_COUNT; i += 1) {
    const card = element("div", "skeleton");
    card.append(element("span", "skeleton-cover"));
    const lines = element("span", "skeleton-lines");
    lines.append(element("span"), element("span"), element("span"));
    card.append(lines);
    box.append(card);
  }
  return box;
}

// 찾기 결과 블록. 친 말 제목은 결과를 기다리는 동안에도 보인다
function searchBlock(query) {
  const block = element("section", "results");
  block.append(element("h2", "search-title", searchTitle(query)));
  return block;
}

// 오타 유사로 찾았으면 제목 아래에 실제로 맞은 말을 알린다
function addSimilarNote(block, books) {
  const note = similarNote(books);
  if (note) block.append(element("p", "search-similar", note));
}

// 대화 줄 안의 오류 띠. 보조 기술이 바로 읽는다.
function alertBox(text) {
  const box = element("div", "alert alert-error", text);
  box.setAttribute("role", "alert");
  return box;
}

// ui: { thread, column, emptyState, picks, picksBody, basket, scope, setBusy(bool), restoreInput(text),
//       onUnauthorized(), onRequestBook(), onSessionLost() }
// column: 빈 대화일 때 is-empty 클래스가 붙는 대화 칸, picks: 빈 대화의 "이달의 추천" 줄(제목 포함), picksBody: 그 안의 내용 자리
export function createChat(ui) {
  let sessionId = null;
  let busy = false;
  let controller = null;
  // 두 단계 검색: 도서명·저자 찾기 요청 중이면 searching, 아래 단의 주제 검색 요청은 pending에 둔다
  let searching = false;
  let searchController = null;
  const pending = new Set();

  const cardOptions = {
    onSimilar: (book) => showSimilar(book),
    basket: ui.basket,
  };

  // 대화 줄에 무엇이든 더하면 시작 거리를 숨기고 입력칸은 아래에 붙는다(숨기는 곳은 여기 하나)
  function add(node) {
    ui.emptyState.hidden = true;
    ui.column.classList.remove("is-empty");
    ui.thread.append(node);
    node.scrollIntoView({ block: "nearest" });
  }

  function cards(books, kind) {
    const strip = element("div", "cards");
    const nodes = books.map((book) => createCard(book, kind, cardOptions));
    strip.append(...nodes);
    return { strip, nodes };
  }

  function showFound(reply, status, books) {
    if (books.length === 0) return;
    const { strip } = cards(books, "summary");
    reply.insertBefore(strip, status);
    // 찾은 책이 한 권이면 그 카드 아래에 비슷한 책 결과를 저절로 더한다(카드 안에 펼치지 않는다)
    if (books.length === 1) reply.insertBefore(similarBlock(books[0], true), status);
    strip.scrollIntoView({ block: "nearest" });
  }

  // 서버가 책 범위를 바꿨다: 토글을 맞추고 답 자리에 한 줄로 알린다
  function showScope(reply, status, name) {
    ui.scope.apply(name);
    const note = name === SCOPE_NAME ? SCOPE_ON_NOTE : SCOPE_OFF_NOTE;
    reply.insertBefore(element("p", "reply-note", note), status);
  }

  // 비슷한 책 결과 블록: 기다리는 동안 뼈대, 오면 카드, 0권이면 한 줄, 실패하면 오류 띠.
  // LLM과 서버 대화 세션은 쓰지 않는다. 기다리는 요청은 [새 대화]·비우기(reset)가 끊는다.
  function similarBlock(book, titled) {
    const block = element("section", "results similar-results");
    if (titled) block.append(element("p", "results-title", similarTitle(book.title)));
    const waiting = skeletons();
    block.append(waiting);
    const mine = new AbortController();
    pending.add(mine);
    api
      .similar(book.library_book_id, mine.signal)
      .then((books) => {
        waiting.remove();
        block.append(
          books.length === 0 ? element("p", "results-note", SIMILAR_EMPTY) : cards(books, "similar").strip,
        );
        block.scrollIntoView({ block: "nearest" });
      })
      .catch((error) => {
        if (error.name === "AbortError") return;
        waiting.remove();
        if (error.kind === "unauthorized") return ui.onUnauthorized();
        block.append(alertBox(GENERIC_ERROR));
      })
      .finally(() => pending.delete(mine));
    return block;
  }

  // 카드의 [비슷한 책 찾기]: 대화 줄 끝에 이용자 말풍선과 결과 블록을 더한다
  function showSimilar(book) {
    add(element("div", "bubble bubble-user", similarTitle(book.title)));
    add(similarBlock(book, false));
  }

  // text는 그 답을 받은 이용자 글이다(고른 책만 보낸 턴은 답이 없다)
  function showAnswer(reply, status, answer, text) {
    status.remove();
    reply.append(element("div", "bubble bubble-librarian", answer.message));
    if (answer.recommendations.length > 0) {
      reply.append(cards(answer.recommendations, "recommend").strip);
    }
    const source = popularSourceLine(answer);
    if (source) reply.append(element("p", "reply-note", source));
    if (answer.suggest_scope === SCOPE_NAME && text !== undefined) {
      const again = element("button", "btn", SCOPE_BUTTON);
      again.type = "button";
      again.addEventListener("click", () => {
        if (busy || again.disabled) return;
        again.disabled = true;
        ui.scope.turnOn();
        sendText(text);
      });
      reply.append(again);
    }
    if (answer.suggest_book_request) {
      reply.append(element("p", "reply-note", BOOK_REQUEST_NOTE));
      const button = element("button", "btn", BOOK_REQUEST_BUTTON);
      button.type = "button";
      button.addEventListener("click", () => ui.onRequestBook());
      reply.append(button);
    }
    reply.scrollIntoView({ block: "nearest" });
  }

  // 실패를 대화 줄에 오류 띠로 그렸으면 참이다. 끊음(AbortError)·401·404는 띠 없이 거짓이다.
  function failed(error, target) {
    if (error.name === "AbortError") return false;
    if (error.kind === "unauthorized") {
      ui.onUnauthorized();
      return false;
    }
    if (error.kind === "not_found") {
      ui.onSessionLost();
      return false;
    }
    // 409(답하는 중, 턴 한도)와 429(일일 상한)는 서버 문구를 그대로 보인다
    const shown = (error.kind === "conflict" || error.kind === "limit") && error.detail;
    target.append(alertBox(shown || GENERIC_ERROR));
    return true;
  }

  async function runTurn(body, userText) {
    if (busy) return false;
    busy = true;
    ui.setBusy(true);
    add(element("div", "bubble bubble-user", userText));
    const reply = element("div", "reply");
    const status = element("p", "reply-status");
    const statusText = element("span", "reply-status-text", WAITING);
    status.append(dots(), statusText);
    reply.append(status);
    add(reply);
    controller = new AbortController();
    // 실패하면 보낸 글을 입력칸에 되돌린다. 고른 책(본문에 message 없음)은 되돌리지 않는다.
    const restorable = body.message !== undefined;
    let finished = false;
    let answered = false;
    try {
      const sent = { ...body, scope: ui.scope.name, scope_auto: ui.scope.auto };
      const response = await api.openMessages(
        sessionId ? { ...sent, session_id: sessionId } : sent,
        controller.signal,
      );
      for await (const event of readEvents(response)) {
        if (event.name === "session") sessionId = event.data.session_id;
        else if (event.name === "scope") showScope(reply, status, event.data.scope);
        else if (event.name === "found") showFound(reply, status, event.data.books);
        else if (event.name === "status") statusText.textContent = event.data.text;
        else if (event.name === "answer") {
          answered = true;
          showAnswer(reply, status, event.data, body.message);
        } else if (event.name === "done") finished = true;
      }
      status.remove();
      if (!finished || (restorable && !answered)) {
        reply.append(alertBox(GENERIC_ERROR));
        if (restorable) ui.restoreInput(userText);
      }
    } catch (error) {
      status.remove();
      if (failed(error, reply) && restorable) ui.restoreInput(userText);
    } finally {
      busy = false;
      controller = null;
      ui.setBusy(false);
    }
    return true;
  }

  function sendText(text) {
    return runTurn({ message: text }, text);
  }

  // 자동완성이나 카드에서 고른 책: LLM 없이 그 책의 카드만 나온다
  function sendSelected(id, title) {
    return runTurn({ selected_library_book_id: id }, `『${title}』`);
  }

  // "모두 찾기": 기다리는 동안 뼈대, 0권이면 한 줄과 다음 행동 버튼 둘(보조 버튼)
  async function showSearch(query) {
    const block = searchBlock(query);
    const waiting = skeletons();
    block.append(waiting);
    add(block);
    try {
      const books = await api.search(query);
      waiting.remove();
      if (books.length === 0) {
        const next = element("div", "results-next");
        const ask = element("button", "btn", ASK_BUTTON);
        ask.type = "button";
        ask.addEventListener("click", () => {
          if (busy || ask.disabled) return;
          ask.disabled = true;
          sendText(query);
        });
        const request = element("button", "btn", BOOK_REQUEST_BUTTON);
        request.type = "button";
        request.addEventListener("click", () => ui.onRequestBook());
        next.append(ask, request);
        block.append(element("p", "results-note", SEARCH_EMPTY), next);
      } else {
        addSimilarNote(block, books);
        block.append(cards(books, "summary").strip);
      }
    } catch (error) {
      waiting.remove();
      failed(error, block);
    }
    return true;
  }

  // 아래 단: 주제 검색 결과에서 위 단의 책을 뺀다. 비거나 실패하면 아래 단을 제목째 지운다.
  async function fillLower(lower, query, shown, signal) {
    let books;
    try {
      books = await api.topic(query, signal, ui.scope.name);
    } catch (error) {
      if (error.name === "AbortError") return;
      if (error.kind === "unauthorized") return ui.onUnauthorized();
      lower.remove();
      return;
    }
    const rest = books.filter((book) => !shown.has(book.library_book_id));
    if (rest.length === 0) {
      lower.remove();
      return;
    }
    lower.replaceChildren(element("p", "results-title", relatedTitle(query)), cards(rest, "summary").strip);
  }

  // 두 단계 결과: 친 말 제목이 있는 블록에 위 단은 바로, 아래 단은 주제 검색이 오면 채운다.
  // 주제 검색과 묻기에는 비슷한 말이 아니라 친 말을 보낸다. 서버 세션은 건드리지 않는다.
  function showTwoStep(block, query, found) {
    const top = found.slice(0, TWO_STEP_TOP_COUNT);
    const lower = element("div", "two-step-lower");
    lower.append(skeletons());
    const ask = element("button", "btn two-step-ask", ASK_BUTTON);
    ask.type = "button";
    ask.addEventListener("click", () => {
      if (busy || ask.disabled) return;
      ask.disabled = true;
      sendText(query);
    });
    addSimilarNote(block, found);
    block.append(element("p", "results-title", TOP_TITLE), cards(top, "summary").strip, lower, ask);
    block.scrollIntoView({ block: "nearest" });
    const mine = new AbortController();
    pending.add(mine);
    fillLower(lower, query, new Set(top.map((book) => book.library_book_id)), mine.signal).finally(() =>
      pending.delete(mine),
    );
  }

  // Enter: 도서명·저자 찾기를 먼저 부른다. 1권 이상이면 두 단계 결과, 0권이거나 실패하면(401은 로그인 화면) 대화로 보낸다.
  async function submitText(text) {
    if (searching) return;
    searching = true;
    const mine = new AbortController();
    searchController = mine;
    const block = searchBlock(text);
    const waiting = skeletons();
    block.append(waiting);
    add(block);
    let found = null;
    try {
      found = await api.search(text, mine.signal);
    } catch (error) {
      if (error.name === "AbortError") return;
      if (error.kind === "unauthorized") {
        block.remove();
        return ui.onUnauthorized();
      }
    } finally {
      if (searchController === mine) {
        searchController = null;
        searching = false;
      }
    }
    if (mine.signal.aborted) return;
    // 0권·실패면 제목째 지우고 대화로 넘어간다(친 말은 말풍선이 보인다). 찾았으면 같은 블록을 채운다.
    if (!found || found.length === 0) {
      block.remove();
      return sendText(text);
    }
    waiting.remove();
    showTwoStep(block, text, found);
  }

  function reset() {
    if (searchController) searchController.abort();
    searchController = null;
    searching = false;
    for (const request of pending) request.abort();
    pending.clear();
    if (controller) controller.abort();
    if (sessionId) api.endSession(sessionId).catch(() => {});
    sessionId = null;
    ui.thread.replaceChildren();
    ui.emptyState.hidden = false;
    ui.column.classList.add("is-empty");
  }

  // 빈 대화의 "이달의 추천": 게시본 제목·소개와 앞 3권을 대화의 추천 카드와 같은 카드로.
  // 게시본이 없거나(null) 책이 없으면 줄을 제목째 숨긴다. 문구는 없다.
  function showPicks(curation) {
    const books = curation ? curation.books.slice(0, PICKS_COUNT) : [];
    if (books.length === 0) {
      ui.picks.hidden = true;
      ui.picksBody.replaceChildren();
      return;
    }
    const nodes = [element("p", "picks-name", curation.title)];
    if (curation.intro) nodes.push(element("p", "picks-intro", curation.intro));
    nodes.push(cards(books, "recommend").strip);
    ui.picksBody.replaceChildren(...nodes);
    ui.picks.hidden = false;
  }

  return {
    sendText,
    sendSelected,
    showSearch,
    submitText,
    showPicks,
    reset,
    get busy() {
      return busy;
    },
    get searching() {
      return searching;
    },
  };
}
