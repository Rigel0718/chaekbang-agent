# Tasks

## 1. 검사 테스트 먼저

- [x] 1.1 `tests/platform/test_web_ui.py`에 이 change의 소스 검사를 더하고 바뀌는 기존 검사를 고친다(design D6). 처음에는 실패해도 된다. 확인: web-ui delta의 시나리오 가운데 브라우저 확인만이 아닌 것마다 테스트가 하나 이상 있고, docstring에 `[web-ui] 요구사항 / 시나리오`가 있다
  - 도서관 안내 고치기: "읽는 필드"(`GuideRead`), "칸 상한"(30·50·500자, 4구간, 50개를 스키마에서 읽어 비교)
  - 도서관 안내 저장: "보내는 필드"(`GuideUpdate`, `hours`·`entries` 늘 보냄), "화면이 막는 입력"(세 확인이 보내기 전에 있음)
  - 도서 분류: "버튼이 있는 곳", "부르는 경로와 읽는 값"(`RefreshResult.updated`)
  - 기존 API만 사용: `ALLOWED_CALLS`에 `/library/guide` `PUT`, `/children/refresh` `POST`
  - 관리자 화면의 탭과 운영 방식: "처음 그린 화면"(`tab-closures` → `tab-guide`)
  - 관리자 화면의 [오늘] 운영: "안내 수정으로 가기"(버튼이 `guide` 탭으로 감)
- [x] 1.2 `tests/platform/test_ui_copy.py`의 탭 이름 검사를 [도서관 안내]로 고치고, 새 버튼 이름([시간 추가], [항목 추가], [도서 분류], [수정])이 금지어 검사를 통과하는지 본다. 키오스크 403 시나리오는 `tests/`에 기존 테스트가 있는지 찾아 docstring에 이 시나리오를 적고, 없으면 하나 더한다. 확인: 두 파일의 새 검사가 실패 상태로 모인다

## 2. 화면

- [x] 2.1 `shared/api.js`에 안내 바꾸기(`PUT /library/guide`)와 도서 분류(`POST /children/refresh`)를 더한다. 확인: "부르는 경로가 서버에 있음" 통과
- [x] 2.2 `admin/index.html`·`main.js`: [휴관일] 탭을 [도서관 안내](id·hash `guide`)로 바꾸고 패널 위에 안내 양식 칸, 아래에 지금 휴관일 칸을 둔다(design D1). 확인: 탭 검사 통과, `#closures`가 [오늘]로 감
- [x] 2.3 `admin/guide.js`를 새로 만든다(design D2·D3·D5): 읽어 채우기(시각 `HH:MM`), 요일 줄과 [시간 추가](하루 4개), 항목 줄과 [항목 추가](50개), 줄 [삭제], 보내기 전 세 확인, 전체 본문 만들기, 저장 중 끄기, 성공 문구와 다시 채우기, 실패 알림 띠, 탭에 들어올 때마다 다시 읽기. 확인: 도서관 안내 고치기·저장의 소스 검사 통과
- [x] 2.4 `admin/classify.js`를 새로 만들고 [책 가져오기]·[책 목록] 칸 머리에 [도서 분류]와 설명·결과 줄을 둔다(design D4). 확인: 도서 분류 소스 검사 통과
- [x] 2.5 `admin/today.js`의 운영 칸에 [수정]을 더해 `guide` 탭으로 간다. 확인: "안내 수정으로 가기" 검사 통과
- [x] 2.6 `admin/admin.css`: 요일 줄·구간·항목 줄 배치(좁은 화면에서 넘치지 않게, 공통 토큰만). 확인: 색 직접 값 없음 검사 통과
- [x] 2.7 `uv run pytest tests/platform`과 `uv run ruff check . && uv run ruff format --check .` 통과 뒤 멈추고 알린다

## 3. 브라우저 확인 (헤드리스, 확인용 DB)

- [x] 3.1 `check-samples/add-admin-guide-ui.md`(git 제외)에 확인 항목을 적는다: spec의 "브라우저 확인" 시나리오마다 계정(외부·자체 대출 관리자), 화면 크기(세 크기), 할 일, 보여야 할 것. 확인용 DB에 쓰는 것(안내 저장, 휴관일 등록·삭제, 도서 분류)과 되돌리는 방법을 함께 적는다. 확인: 항목 수가 브라우저 확인 시나리오 수 이상
- [x] 3.2 서버·확인용 DB를 켜기 전에 무엇을 켜고 무엇을 쓰는지 알리고 승인받은 뒤 확인을 돈다(LLM·외부 API 호출 없음). 확인: 항목마다 결과와 스크린샷, 넘침 0
- [x] 3.3 확인에서 고친 것을 반영하고 테스트·린트 통과 뒤 멈추고 알린다

## 4. 문서

- [x] 4.1 `app/web/README.md`(탭·파일 표, 부르는 경로, 도서관 안내·도서 분류 절), `docs/ui-ux.md`(탭 표의 [휴관일] → [도서관 안내])를 고친다. 확인: 두 문서에 `[휴관일]` 탭 이름이 남지 않는다
- [x] 4.2 `docs/demo.md` 5와 `deploy/README.md` 6·7의 Swagger 절차를 화면 절차([도서관 안내] 저장, [도서 분류])로 바꾼다. Swagger 언급은 다른 용도가 남아 있을 때만 둔다. 확인: 두 문서에 `POST /children/refresh`와 `PUT /library/guide`를 Swagger로 부르라는 문장이 없다
- [x] 4.3 `uv run pytest`, `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## Workflow follow-up

- 사람이 확인한 뒤 archive한다. archive 전에 `docs/roadmap.md`에 이 change의 줄(상태·확인)을 더하고, `add-deploy` 미룬 일의 "도서관 안내·어린이 구분 갱신 관리자 화면"을 끝남으로 고치고, design "미룰 일"을 적는다. CLAUDE.md "현재 단계"의 다음 change는 VM 배포다.
- 커밋은 사용자가 요청할 때만, PR은 제목·본문 텍스트만 준다.
