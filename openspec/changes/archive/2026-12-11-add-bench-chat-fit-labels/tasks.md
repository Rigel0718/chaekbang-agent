# Tasks

## 1. 라벨 대상

- [x] 1.1 `evals/bench_eval/fit.py`에 저장된 실행 읽기와 대상 만들기(카드, tool 결과, 일반 책 안에서 다시 찾기, 책 키, 장서 확인)를 만든다. 확인: `tests/evals/test_bench_eval_fit.py`의 "어울림 라벨 대상" 시나리오 5개 통과
- [x] 1.2 `pool` 명령(읽기 전용 트랜잭션, DB 이름·기관 확인)과 `pool.json`, 출처를 가린 `pool.txt`를 쓴다. 확인: "출처를 가린 목록" 테스트와 벤치용 이름이 아닌 DB에서 멈추는 테스트 통과

## 2. 라벨과 표본 검수

- [x] 2.1 `apply` 명령: 쓰기 전 모두 검사, 라벨 없는 대상에만 달기, 어린이 도서 상한. 확인: "어울림 라벨 달기"의 나머지 시나리오 3개와 대상이 아닌 책·범위 밖 등급 테스트 통과
- [x] 2.2 `evals/recommendation/review.py`에 허용 등급을 보는 선택 인자를 더하고 `review` 명령(표본 24건, 카드에 어린이 도서 표시)을 만든다. 확인: "표본 검수" 시나리오 2개와 기존 추천 실험 테스트 통과

## 3. 채점

- [x] 3.1 `evals/bench_eval/fit_score.py`에 묶음별 점수표, 참고 점수, 어린이 책 비율, 요약 글을 순수 함수로 만든다. 확인: "어울림 채점" 시나리오 5개와 "어린이 책 비율" 시나리오 2개 통과
- [x] 3.2 `score` 명령이 `fit-summary.md`와 `fit.json`을 쓴다. 확인: 임시 폴더의 작은 실행으로 명령을 돌리는 테스트 통과(DB·LLM 없음)
- [x] 3.3 `evals/bench_eval/README.md`에 명령 순서, 등급 기준, 읽는 법, 라벨 백업을 적고 첫 문단의 "라벨 없이"를 고친다. `CLAUDE.md`의 자주 쓰는 명령에 한 줄 더한다. 확인: 적은 명령의 `--help`가 돈다

## 4. 라벨 달기와 결과

- [x] 4.1 저장된 실행으로 `pool`을 돌리고 항목별 대상 수를 적는다. 확인: 항목 36개, 합계가 500건을 넘으면 라벨을 달기 전에 알린다
- [x] 4.2 Claude가 대화에서 초안을 달고 `apply`로 넣은 뒤 라벨 파일을 저장소 밖에 복사한다. 확인: 라벨 없는 대상 0건, 두 기관의 같은 문장·같은 책에서 등급이 다르면 이유(어린이 구분 차이)가 있다
- [x] 4.3 사용자가 표본 24건을 검수한다(약 15분). 확인: 보지 않은 표본 0건, 30% 이상 고쳤으면 멈추고 기준을 다시 맞춘다. 검수 뒤 라벨 파일을 다시 복사한다
- [x] 4.4 `score`를 돌리고 design.md에 "결과"(두 기관 점수표, 참고 점수, 어린이 책 비율, 표본 일치율, 읽는 법, 고칠 거리)를 쓴다. 확인: 요약에 "라벨 보충 전"과 "기준 다시 맞추기"가 없다

## 5. 전체 확인

- [x] 5.1 전체 `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `openspec validate add-bench-chat-fit-labels` 통과. 시나리오마다 테스트가 있는지 맞춰 본다

## Workflow follow-up

- 사용자가 확인한 뒤 archive한다. 그때 `openspec/specs/platform/bench-agent-evals/spec.md`의 Purpose에 있는 "어울림 라벨 없이"를 손으로 고친다(delta로는 Purpose를 고칠 수 없다).
- archive 때 `docs/roadmap.md`에 이 change의 상태, 기준 점수, 다음 change(일반 요청의 어린이 책)를 적고 `CLAUDE.md` "현재 단계"를 고친다.
