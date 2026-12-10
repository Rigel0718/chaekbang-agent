// 연체 문자의 화면 말. 답 아래 카드(cards.js)와 [오늘의 연체](overdue.js)가 함께 쓴다. 서버의 값 이름과 테스트로 맞춘다.
export const PRACTICE_NOTE = "연습용이라 실제 문자는 나가지 않아요.";

// 묶음에서 빠진 까닭(건수 앞에 붙는 말)
export const EXCLUSION_WORDS = {
  opted_out: "수신 거부",
  no_phone: "번호 없음",
  not_mobile: "휴대폰 번호 아님",
  recently_sent: "최근에 보냄",
};

// 연체 줄에 붙는 문장
export const EXCLUSION_NOTES = {
  opted_out: "수신 거부라 문자를 보내지 않아요.",
  no_phone: "번호가 없어 문자를 보내지 않아요.",
  not_mobile: "휴대폰 번호가 아니라 문자를 보내지 않아요.",
  recently_sent: "최근에 보내서 새 문자에서는 빠져요.",
};

// 건별 상태. 보이는 순서이기도 하다
export const COUNT_WORDS = {
  sent: "보냄",
  failed: "거절됨",
  unknown: "확인 필요",
  skipped: "보내지 않음",
  sending: "보내는 중",
  queued: "남음",
};

// { 값: 건수 } → "번호 없음 1건 · 최근에 보냄 2건". 0건은 빼고, 모두 0이면 null
export function countText(words, counts) {
  const parts = Object.keys(words).filter((key) => counts[key] > 0);
  return parts.length ? parts.map((key) => `${words[key]} ${counts[key]}건`).join(" · ") : null;
}
