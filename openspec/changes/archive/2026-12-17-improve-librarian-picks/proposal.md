# Proposal

## Why

AI 사서는 요청에 맞는 책이 검색 결과에 더 있어도 카드를 2~3장만 낸다. 지금 규칙이 "맞는 책이 둘 이상이면 2권 이상"이라, 2장만 내도 규칙을 지킨 것이 되기 때문이다. 맞는 책이 충분하면 4~5권을 보여 주고, 맞지 않는 책으로 수를 채우지는 않게 한다.

근거는 저장된 벤치 대화 실행 `20261211-192431-chat-gpt-6-luna`(프로필 v10, 지금 버전)의 채점 36항목이다. 2026-12-17에 파일에서 다시 셌다.

| 값 | 수 |
| --- | ---: |
| tool 결과 앞 5권 가운데 등급 2(잘 맞음) 책 | 106권 |
| 그중 카드로 나온 책 | 75권 |
| 카드가 3장 이하인 항목 | 24/36 |
| 카드 전체(등급 2 / 1 / 0) | 110장(96 / 13 / 1) |
| tool 결과 전체에 등급 2 책이 4권 이상인 항목 | 25 |
| 그중 카드를 4장 이상 낸 항목 | 12/25 |

카드 3장 이하인 24항목이 모두 문제인 것은 아니다. 그중 11항목은 맞는 책이 3권 이하라 4장을 낼 수 없고, 고칠 대상은 나머지 13항목이다.

## What Changes

- AI 사서 프롬프트의 권수 규칙 한 줄을 바꾼다: 맞는 책은 5권까지 모두 추천하고, 4권 이상이면 4~5권을 내며, 적으면 있는 만큼만 낸다. 맞지 않는 책으로 수를 채우지 않는다
- LLM이 답을 쓸 때 보는 추천 목록 칸의 설명도 같은 뜻으로 맞춘다(지금은 "최대 5권, 없으면 빈 목록"). 프로필 버전을 v11로 올린다
- 서명이나 저자로 책 한 권을 찾은 답은 지금처럼 예외다. 이 예외를 보는 시나리오가 AI 사서 평가에 없어 하나 더한다
- 벤치 어울림 채점 요약에 카드 수와 등급을 세는 표를 더한다. 지금 지표(Hit, Recall, nDCG)는 맞지 않는 책이 카드에 더 들어가도 거의 떨어지지 않아, 수를 채웠는지 볼 수 없다

바꾸지 않는 것: 검색 순위, tool, 최대 5권, 화면, DB와 마이그레이션, 어린이 규칙. "아무거나"의 빈 결과는 다음 change `add-national-popular-books`에서 다룬다.

## Capabilities

### New Capabilities

없음.

### Modified Capabilities

- `agent/librarian`: "맞는 책이 여럿이면 여러 권"을 "2권 이상"에서 "맞는 책은 5권까지 모두"로 고치고, 재는 곳을 대화 추천 평가(60턴)에서 벤치 대화 평가의 카드 수와 등급 표로 바꾼다
- `platform/bench-agent-evals`: "카드 수와 등급 표"를 더한다

## Impact

- 프롬프트와 프로필: `app/library/prompts/librarian.md`, `app/library/librarian.py`
- 평가 코드: `evals/bench_eval/fit_score.py`, `evals/librarian/scenarios.py`, `evals/librarian/checks.py`
- 테스트: `tests/library/test_librarian.py`, `tests/evals/test_bench_eval_fit.py`, `tests/evals/test_librarian_eval.py`
- 문서: `evals/bench_eval/README.md`, archive 때 `docs/roadmap.md`와 `CLAUDE.md`의 "현재 단계"
- LLM 평가: 122턴, 약 $0.12. 사용자가 승인한 뒤에만 돌린다
- 서비스: 추천 이유가 늘어 답이 조금 길어지고 느려진다. API 모양과 화면 코드는 그대로다
