// [도서 등록] 탭의 추천 준비 칸: 벡터가 없는 책(주제로 찾기·비슷한 책에 덜 나온다)의 벡터를 서버가 만들게 한다.
// 서버가 한 번에 5권까지 하므로 남은 수가 0이 될 때까지 하나씩 이어서 부른다. 등록은 이미 끝난 뒤라
// 임베딩 서버가 꺼져 있어도 오류 띠를 내지 않고 [이어서 준비]를 둔다. 탭을 떠나면 stop()이 다음 요청을 막는다.
import { api } from "../shared/api.js";

const WHY = "준비를 마치면 추천에 더 잘 나와요.";
const STOP_LABELS = {
  unavailable: "등록은 끝났어요. 지금은 추천 준비를 할 수 없으니 나중에 이어서 해 주세요.",
  wrong_model: "등록은 끝났어요. 추천 준비 설정이 맞지 않으니 서버 관리자에게 알려 주세요.",
};

// ui: box(칸), text, resume([이어서 준비]), onUnauthorized()
export function createVectors(ui) {
  let open = false; // [도서 등록] 탭이 보이는 동안
  let running = false; // 요청이 이어지는 동안
  let stopping = false; // 탭을 떠났거나 로그아웃했다
  let again = false; // 도는 동안 책을 더 등록했다
  let view = 0; // 늦게 온 남은 수 응답을 버린다

  function hide() {
    ui.box.hidden = true;
    ui.text.textContent = "";
  }

  function draw(text, resumable) {
    ui.text.textContent = text;
    ui.resume.hidden = !resumable;
    ui.box.hidden = false;
  }

  function drawPaused(remaining, note) {
    const left = remaining === null ? "" : `추천 준비가 안 된 책이 ${remaining}권 있어요. `;
    draw(`${left}${note}`, true);
  }

  async function readStatus() {
    view += 1;
    const mine = view;
    try {
      const { remaining } = await api.vectorStatus();
      if (mine !== view || running) return;
      if (remaining === 0) hide();
      else drawPaused(remaining, WHY);
    } catch (error) {
      if (error.kind === "unauthorized") ui.onUnauthorized();
      else if (mine === view && !running) hide(); // 등록에 필요한 값이 아니라 조용히 넘긴다
    }
  }

  async function start() {
    if (!open) return; // 등록하는 사이 탭을 떠났다. 돌아오면 남은 수가 보인다
    stopping = false;
    if (running) {
      again = true;
      return;
    }
    running = true;
    view += 1;
    let done = 0;
    let remaining = null;
    draw("추천을 준비하고 있어요.", false);
    try {
      while (!stopping) {
        again = false;
        const result = await api.buildVectors();
        done += result.built;
        remaining = result.remaining;
        if (stopping) break;
        if (result.stopped_reason) {
          drawPaused(remaining, STOP_LABELS[result.stopped_reason] || STOP_LABELS.unavailable);
          break;
        }
        draw(`추천 준비: ${done + remaining}권 중 ${done}권 준비했어요.`, false);
        if (again) continue;
        if (remaining === 0) hide();
        else if (result.built === 0) drawPaused(remaining, WHY);
        if (remaining === 0 || result.built === 0) break;
      }
    } catch (error) {
      if (error.kind === "unauthorized") return ui.onUnauthorized();
      if (!stopping) drawPaused(remaining, STOP_LABELS.unavailable);
    } finally {
      running = false;
      if (stopping && open) readStatus(); // 떠났다가 돌아왔다. 떠난 사이 끝난 책까지 센 남은 수를 둔다
    }
  }

  ui.resume.addEventListener("click", start);

  return {
    start,
    show() {
      open = true;
      hide();
      if (!running) readStatus(); // 도는 요청이 있으면 끝날 때 읽는다
    },
    // 탭을 떠나거나 로그아웃할 때: 보낸 요청은 서버가 마치고, 다음 요청은 보내지 않는다
    stop() {
      open = false;
      stopping = true;
    },
  };
}
