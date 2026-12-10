# Tasks

지킬 것: 커밋은 사용자가 말할 때만 한다. push와 gh는 쓰지 않고 PR은 제목·본문 텍스트만 준다. 제품 코드 경로(`app/`)와 마이그레이션은 바꾸지 않는다(문서 `app/central/README.md`만 고친다). 벤치용 DB(`chaekbang_bench`)에만 쓴다. YES24·카카오 호출은 미리 보기로 수를 세어 알리고 승인받은 `--max-calls`로만 돈다. LLM 호출은 없다. Colab 걸음은 사용자가 하고, Claude는 줄이지 않은 순서·명령·어느 창인지를 안내한다. 동작이 스펙과 달라야 하면 delta를 먼저 고치고 알린다.

## 0. 스펙 delta

- [x] 0.1 Claude가 `specs/platform/bench-collection/spec.md` 초안을 쓴다(2026-12-10 사용자 결정으로 이번 change는 Claude 초안, 사용자 리뷰). 확인: `openspec validate prepare-bench-eval-collections --strict` 통과
- [x] 0.2 (사용자) delta를 리뷰하고 고칠 곳을 알려 준다. Claude가 고친 뒤 다시 `--strict`로 확인한다. 이 뒤의 테스트 이름은 확정된 시나리오 이름을 따른다

## 1. 준비

- [x] 1.1 벤치용 DB에서 평가 기관 셋(`11134717`, `148075`, `711318`)의 기관 id, 기관 도서 수, 고유 공식 서지 수(합 26,630 예상), 이미 소개가 있는 공식 서지 수(0 예상)를 읽는다. 확인: 숫자를 알린다. 다르면 멈추고 알린다
- [x] 1.2 `get_items_by_isbn`(YES24)·`get_documents_by_isbn`(카카오)의 인자와 `SourceStopped` 사유, `Data4LibraryRecord`를 벤치 `Book` 행에서 만들 때 필요한 필드를 확인한다. 확인: design D1의 표와 다른 곳이 있으면 알린다

## 2. 소개 채우기

- [x] 2.1 `tests/evals/test_bench_enrich.py`에 요구사항 "평가 장서 소개 채우기"(일곱), "출처 결과가 없는 책"(둘), "채운 공식 서지의 기여자와 시리즈 키"(셋)의 시나리오 테스트를 쓴다(가짜 YES24·카카오 client). "서비스 채움과 같은 값"은 `create_official`과 `overwrite_official`의 열 값을 비교한다(design D2). 확인: 실행 파일이 없어 실패한다
- [x] 2.2 같은 파일에 요구사항 "채우기의 미리 보기와 호출 상한"(셋), "채우기의 이어 받기와 멈춤"(일곱)의 시나리오 테스트를 쓴다. 확인: 실패한다
- [x] 2.3 `evals/bench/enrich.py`를 쓴다(design D1·D2·D4·D5: 벤치 값으로 만든 정보나루 레코드 + `merge`, `overwrite_official`과 `sync_contributors`, 상태 파일, `--dry-run`·`--max-calls`, 작은 기관부터, 벤치용 DB 확인, 종료 코드 0·1·2, 끝에 `rebuild_author_keys(write=False)` 차이 수 출력). 확인: 2.1·2.2 테스트 통과

## 3. 어린이 분류

- [x] 3.1 `tests/evals/test_bench_children.py`에 요구사항 "평가 장서 어린이 분류"의 시나리오 테스트 열을 쓴다. 확인: 실패한다
- [x] 3.2 `evals/bench/children.py`를 쓴다(design D6: 기관마다 `children.service.refresh` 다음 사본 청구기호의 별치기호로 `apply_file_row`, 기관별 어린이 수와 근거별 수 출력). CLAUDE.md의 "서버를 거치지 않는 진입점의 기능 등록"이 이 실행에 해당하는지 확인해 알린다. 확인: 3.1 테스트 통과

## 4. 벡터

- [x] 4.1 요구사항 "글이 바뀐 공식 서지의 벡터 바꾸기"의 시나리오 테스트 둘을 `tests/evals/test_bench_embed.py`에 더한다. 지금 코드로 통과하면 코드는 고치지 않는다. 확인: 테스트 통과, 고친 코드가 있으면 알린다

## 5. 문서와 검사

- [x] 5.1 `evals/bench/README.md`에 "평가 장서" 절(기관 셋, 명령, 순서: 채우기 → 어린이 분류 → 벡터, 상태 파일, 한도, "`data/` 폴더째 지우지 않는다")을 더하고, "하지 않는 것"에서 이번에 하게 된 일(세 곳의 기여자·어린이 분류)을 고친다
- [x] 5.2 `docs/data-sources.md`와 `app/central/README.md`의 YES24 예외에 "벤치 평가 장서 3곳(약 26,630종, 벤치용 DB에만, 서비스 경로·저장소 아님, 2026-12-10 사용자 결정)"을 더한다. 카카오 값도 같은 범위라고 적는다
- [x] 5.3 `uv run pytest tests/evals`와 `uv run ruff check . && uv run ruff format --check .`가 통과한다. 확인: 통과 수를 알린다. **멈춘다.** 여기까지 한 일과 6번의 순서(누가 무엇을 하는지)를 알린다

## 6. 실제 실행

- [x] 6.1 DB를 띄우고 `uv run python -m evals.bench.enrich --dry-run`. 확인: 기관별 남은 ISBN, YES24·카카오 예상 호출 수, 예상 시간을 알리고 **첫날 `--max-calls` 값의 승인을 받는다**(YES24 하루 2만 번 안, 같은 키의 다른 호출 몫을 남긴다)
- [x] 6.2 승인받은 수로 `uv run python -m evals.bench.enrich --max-calls 39000`(백그라운드, 5,556초). 결과: 19,500권(enriched 17,099, unchanged 0, no_source 2,401), YES24·카카오 각 19,500번, 상한에 닿아 멈춤(종료 코드 2), 남은 ISBN 일원1동 0·글혜윰 0·창5동 7,130, 저자 키 차이 0
- [x] 6.2a (2026-12-11 사용자 결정) 창5동을 다 채우기 전에, 다 채운 두 기관(`11134717`, `148075`)으로 6.4~6.7을 먼저 돈다. 창5동의 나머지는 아래 "미룬 일"이다
- [x] 6.3 두 기관의 소개 비율, 소개 출처, 서명·저자 출처, 기여자 수를 알린다(design "결과")
- [x] 6.4 `uv run python -m evals.bench.children`(세 기관). 결과는 design "결과"
- [x] 6.5 `uv run python -m evals.bench.embed export --library-code 11134717 --library-code 148075`. 10,975건, 8.9MB, 글 가운데 303자
- [x] 6.6 (사용자) Colab. 셀 3에서 `BATCH = 256`이 T4 메모리를 넘어(소개로 글이 512토큰까지 길어졌다) 32로 줄여 다시 돌렸다. 노트북도 32로 고쳤다
- [x] 6.7 `uv run python -m evals.bench.embed import`: 실음 9,320, 이미 실림 1,655(글이 그대로인 책), 129초. `import --verify 100`: 코사인 최소 1.000000. 임베딩 서버는 이미 켜져 있어 끄지 않았다
- [x] 6.8 (사용자) Colab 정리. 내 PC는 `data/`의 embed 파일 셋만 지웠다
- [x] 6.9 결과 숫자를 `evals/bench/README.md`의 "평가 장서" 절과 design "결과"에 적었다

## 7. 가상 회원과 대출 (2026-12-11 추가, 사용자 결정)

- [x] 7.1 (사용자) 추가한 delta 요구사항 넷(평가 장서 가상 회원, 가상 회원의 값과 다시 만들기, 평가 장서 가상 대출, 회원 유형별 대출)을 리뷰한다. Claude가 고친 뒤 `--strict`로 확인한다
- [x] 7.2 `tests/evals/test_bench_members.py`: 시나리오 17개를 테스트로 쓴다(이름에 시나리오). 테스트 DB의 벤치 이름 확인은 기존 테스트와 같은 방식으로 맞춘다
- [x] 7.3 `evals/bench/members.py`: 회원 수·유형 나누기, 회원 값, 씨앗 값과 기준일(`--seed`, `--today`), 유형별 대출 만들기, 사본 겹침 확인, `--replace`, 벤치용 DB·평가 기관 확인, 결과 출력. 확인: 7.2 통과
- [x] 7.4 `evals/bench/README.md`의 "평가 장서" 절에 회원·대출 명령과 규칙을 적고 "하지 않는 것"을 고친다. `uv run pytest tests/evals`, `uv run ruff check .`, `uv run ruff format --check .`, `openspec validate prepare-bench-eval-collections --strict`
- [x] 7.5 어린이 분류(6.4) 뒤에 `uv run python -m evals.bench.members`(외부 호출 없음, 벤치용 DB만). 확인: 기관마다 유형별 회원 수, 대출 수, 대출 중 수, 연체 대출·회원 수를 알리고 6.9 결과 절에 적는다. 창5동은 채운 뒤 어린이 분류를 다시 돌리면 `--replace`로 다시 만든다

## 미룬 일 (archive 뒤, 2026-12-11 사용자 결정)

창5동(`711318`)은 이번 change에서 끝내지 않는다. 코드는 세 기관 모두를 다루므로 실행만 남았다. 두 기관으로 평가 change를 먼저 연다.

- 창5동 남은 7,130권 채우기: `--dry-run`으로 수를 다시 세어 승인받고 `--max-calls 14260`(예상)
- 그 뒤 `evals.bench.children` 다시, `evals.bench.members --replace`, `embed export --library-code 711318` → Colab → `import`·`--verify 100`
