# Tasks

지킬 것: 커밋은 사용자가 말할 때만 한다. issue, push, PR은 사용자가 하고 텍스트만 준다. 검색 순위, 화면, 마이그레이션은 건드리지 않는다. LLM 평가는 턴 수와 비용을 알리고 승인받은 뒤에만 돌린다. 동작이 스펙과 달라야 하면 delta를 먼저 고치고 알린다. 테스트 docstring에 요구사항 이름을 적는다.

## 1. 재는 도구 (프롬프트보다 먼저)

- [x] 1.1 `tests/evals/test_bench_eval_fit.py`에 "카드 수와 등급 표"의 네 시나리오 테스트를 쓴다. 확인: 새 테스트가 실패한다
- [x] 1.2 design D2대로 `evals/bench_eval/fit_score.py`에 표를 더한다. 확인: 1.1과 기존 채점 테스트 통과
- [x] 1.3 저장된 v10 실행 `20261211-192431-chat-gpt-6-luna`를 `fit score`로 다시 채점한다(LLM·DB 없음). 확인: 합계가 카드 110장(96·13·1), 12/25, 7장/11항목이고 기존 표의 값은 그대로다
- [x] 1.4 `evals/bench_eval/README.md`의 fit 절에 표의 뜻, 읽는 법, v10 기준선을 적는다. 확인: 적은 명령을 그대로 돌려 같은 값이 나온다

## 2. 예외 시나리오

- [x] 2.1 `evals/librarian/`에 `『{shelved_title}』 있어요?` 시나리오와 기대(추천 목록에 그 책이 아닌 책이 없음)를 더하고 `tests/evals/test_librarian_eval.py`에 기대의 맞음·틀림 테스트와 시나리오 수 39개를 적는다. 확인: 그 파일의 테스트 통과

## 3. 프롬프트 v11

- [x] 3.1 `tests/library/test_librarian.py`의 "프롬프트의 권수 규칙" 테스트와 버전 기대값을 고치고 "추천 목록 칸의 설명" 테스트를 더한다. 확인: 새 기대가 실패한다
- [x] 3.2 design D1대로 프롬프트 한 줄, 입력칸 설명, `PROFILE_VERSION` v11과 버전 주석을 고친다. 확인: 3.1 통과
- [x] 3.3 `scripts/test_changed.py`, `uv run ruff check .`, `uv run ruff format --check .`, `openspec validate improve-librarian-picks --strict`를 돌린다. 확인: 모두 통과하고 통과 수를 알린다

## 4. LLM 평가 (승인 먼저)

- [x] 4.1 `uv run python -m evals.bench_eval chat --dry-run`으로 턴 수를 세고 비용(122턴, 약 $0.12)을 알린 뒤 **승인을 기다린다**. 확인: 사용자의 승인
- [x] 4.2 임베딩 서버를 켜고 벤치 대화 평가를 두 번, `evals.librarian`을 한 번 돌린다. 확인: 실행 폴더 세 개, 규칙 위반 0, 남은 행 0, 실제 토큰과 비용을 알린다
- [x] 4.3 라벨을 백업하고 두 실행에 `fit pool`을 돌려 라벨 없는 책에 라벨을 단다(design D5). 확인: 두 실행의 라벨 없는 책이 0건이고 새 라벨 수를 알린다
- [x] 4.4 사용자에게 고정 표본 가운데 보지 않은 것의 검수를 부탁한다. 확인: 일치율을 알리고, 30% 이상 고쳤으면 기준을 다시 맞춘다
- [x] 4.5 v10과 v11 두 실행을 같은 라벨로 채점해 design D3의 표와 나란히 적는다. 확인: 기준마다 통과 여부, 카드 0장 항목, 카드 수 분포, nDCG@5, 새 예외 시나리오 결과를 design "결과"에 적는다
- [x] 4.6 기준을 못 넘었으면 까닭과 고칠 문장을 알리고 다시 돌릴지 승인을 받는다(한 번만). 확인: 통과했거나 멈추고 알렸다
- [x] 4.7 design D1의 v12로 프롬프트, 입력칸 설명, 버전, 테스트, delta를 고친다. 확인: `tests/library/test_librarian.py`와 `openspec validate` 통과
- [x] 4.8 벤치 대화 40턴을 한 번 돌리고 라벨을 단 뒤 채점한다. 확인: design D3의 표로 알리고 나머지 평가를 돌릴지 묻는다
- [x] 4.9 (4.8이 괜찮을 때만, 승인 먼저) 벤치 대화를 한 번 더, AI 사서 평가 중 관련 시나리오를 돌린다. 확인: 두 번의 합으로 기준마다 통과 여부
- [x] 4.10 **멈춘다.** 한 일을 요약하고 커밋할지 묻는다

## Workflow follow-up

- 사람이 확인한 뒤 archive하고, `docs/roadmap.md` 60번의 상태와 `CLAUDE.md`의 "현재 단계"를 고친다.
