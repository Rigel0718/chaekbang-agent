# Tasks

## 1. 평가 먼저

- [x] 1.1 `tests/evals/`에 `platform/bench-agent-evals` delta의 시나리오 테스트를 쓴다. 확인: 새 테스트가 실패한다
- [x] 1.2 design D4대로 `evals/bench_eval`에 비슷한 책 평가(기준 책 고르기, 라벨 대상, 라벨 넣기, 표본 검수, 채점)를 더한다. 라벨·검수·채점 코드는 `fit`과 `evals/recommendation`의 것을 쓴다. 채점하는 결과가 제품 경로 그대로이게 `similar_for_book`이 설정을 선택 값으로 받는다(주지 않으면 지금과 같다). 확인: 1.1 통과
- [x] 1.3 추천 실험의 변형에 세목 안 순서를 직접 적는다(D5). 확인: `sim-rrf`의 설정 출력이 `kdc_order: title` 그대로다
- [x] 1.4 라벨 대상을 뽑고 라벨을 단다(어느 설정의 책인지 보지 않는다). 라벨 파일을 저장소 밖에 백업한다
- [x] 1.5 **멈춘다.** 사용자가 고정 표본 24건을 검수한다(약 15분)
- [x] 1.6 채점한다. 확인: design D4의 통과 기준 넷. 넘지 못하면 멈추고 묻는다 → **못 넘음**(design "채점 결과"), 사용자가 다시 재기로 함
- [x] 1.7 design "다시 재기"대로 기관마다 60권, 이미 쓴 기준 책을 빼고 고른다. 확인: 새 시나리오("이미 쓴 기준 책") 테스트 통과
- [x] 1.8 새 라벨 대상을 뽑고 라벨을 단 뒤 저장소 밖에 백업한다
- [x] 1.9 **멈춘다.** 사용자가 새 고정 표본 24건을 검수한다(약 15분)
- [x] 1.10 새 120권만으로 채점한다. 확인: 통과 기준 넷(기준 1은 "다시 재기"의 것). 넘지 못하면 멈추고 묻는다

## 2. 순서 바꾸기

- [x] 2.1 `tests/library/`에 `catalog/related-recommendation` delta의 새 시나리오 테스트를 쓴다(기관 분리, 추천 가능한 책, 어린이 범위 포함). 확인: 새 테스트가 실패한다
- [x] 2.2 세목 안 벡터 순서가 모자라면 서명 순으로 채운다(D2). 확인: 벡터 없는 책·기준 책 테스트 통과
- [x] 2.3 `SimilarSettings.kdc_order` 기본값을 `vector`로 바꾼다(D1). 확인: 2.1 전부와 `test_related_recommendation.py`, `test_related_books*.py`, `test_loan_signals.py` 통과. 서명 순을 기대하던 테스트는 순서를 직접 정해 부르게 고치고 무엇을 고쳤는지 알린다

## 3. 확인

- [x] 3.1 구현한 `similar_for_book`이 라벨로 채점한 새 설정과 같은 결과를 내는지 벤치 기준 책 30권에서 본다
- [x] 3.2 design "시험"의 표를 구현으로 다시 내고 전후 시간을 잰다. 확인: 글혜윰 중앙값이 350ms 이하
- [x] 3.3 달라진 기준 책을 좋아진 것과 나빠진 것 모두 보인다
- [x] 3.4 새 라벨로 최소 유사도 진단을 내고 숫자만 design에 적는다(D3)

## 4. 마무리

- [x] 4.1 `app/library/README.md`, `evals/bench_eval/README.md`, `evals/recommendation/README.md`를 고친다
- [x] 4.2 `scripts/test_changed.py`, 로컬 `tests/samples`, `ruff check`, `ruff format --check`, `openspec validate improve-similar-books --strict`. 확인: 모두 통과하고 통과 수를 알린다
- [x] 4.3 브라우저에서 카드의 [비슷한 책 찾기]를 확인한다(LLM을 부르지 않는다)
- [x] 4.4 **멈춘다.** 한 일을 요약하고 커밋할지 묻는다

## Workflow follow-up

- 사람이 확인한 뒤 archive하고 `docs/roadmap.md`의 상태·확정된 기본값("비슷한 책")·미룬 일과 `CLAUDE.md`의 "현재 단계"를 고친다.
