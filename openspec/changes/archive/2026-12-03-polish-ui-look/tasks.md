# Tasks

## 1. 경계와 검사 테스트 (Opus)

- [x] 1.1 Pretendard 가변 글꼴 파일을 받기 전에 사용자에게 알리고 승인을 받는다. 승인 뒤 `app/web/public/shared/fonts/`에 둔다. 확인: 두 파일이 있고 크기가 알린 값과 같다
  - 알릴 것: 파일 이름(`PretendardVariable.woff2`, `OFL.txt`), 출처 주소(Pretendard 공식 저장소 배포 파일), 크기
- [x] 1.2 `tests/platform/test_web_ui.py`에 이 change의 소스·서빙 검사를 먼저 더한다(design 결정 6). 처음에는 실패해도 된다. 확인: web-ui delta의 시나리오 가운데 브라우저 확인이 아닌 것마다 테스트가 하나 이상 있고, 테스트 이름이나 docstring에 요구사항 이름이 있다
  - 화면의 표시와 기관 이름: "세 화면의 표시", "표시 파일", "기관 이름은 글자로만"
  - 탭 아이콘: "아이콘 링크"
  - 외부 요청 없는 글꼴과 스타일: "외부 주소 없음", "글꼴 파일"
  - 색은 공통 토큰으로: "색 직접 값 없음"
  - 이용자 화면 위 띠의 버튼 위계: "버튼 종류", "누르기 쉬운 크기"(56px)
  - 움직임 줄이기: "움직임 줄이기 규칙"
- [x] 1.3 이용자 화면 `librarian/main.js`에서 `requireRole("kiosk")`의 결과로 기관 이름을 위 띠와 시작 화면에 `textContent`로 넣는다. 이름이 비면 "AI 사서"만 둔다. 새 API 호출은 없다. 확인: "기관 이름은 글자로만" 테스트와 기존 "화면이 부르는 경로" 테스트 통과
- [x] 1.4 `shared/logo.svg`를 새로 만든다(design 결정 2). 세 HTML `<head>`에 아이콘 링크를 둔다. 확인: "표시 파일", "아이콘 링크" 테스트 통과
  - 출처: `check-samples/ui-direction/mock.html`의 `#mark`(펼친 책 + 말풍선)를 다듬는다
  - 모양: 64×64, 주색 `#2e5b44`, 글자 없음
- [x] 1.5 `uv run pytest tests/platform`과 `uv run ruff check . && uv run ruff format .`을 돌린다. 남은 실패가 CSS·HTML 작업(2번 묶음) 몫인지 확인하고 멈추고 알린다

## 2. 토큰·버튼·화면 머리 (Sonnet, CSS·HTML·문서)

- [x] 2.1 `shared/base.css`를 고친다. 확인: "글꼴 파일", "움직임 줄이기 규칙" 테스트 통과
  - 토큰: `docs/ui-ux.md` 8절 표 그대로(design 결정 4의 이름). 색, 글자 크기(키오스크 `.app`·관리자 `.admin` 따로), 간격, 모서리, 움직임
  - `@font-face`: 상대 경로, `font-weight: 45 920`, `font-display: swap`
  - `body`에 `keep-all` 줄바꿈(결정 7)
  - 버튼 종류 `.btn-primary`·`.btn-quiet`와 높이(키오스크 56px, 관리자 40px)
  - 누름·칸 `transition`과 `prefers-reduced-motion` 규칙
- [x] 2.2 `login.css`, `librarian.css`, `admin.css`를 새 토큰으로 바꾼다. 확인: "색 직접 값 없음" 테스트 통과, `grep -E "var\(--(surface|text|warn|radius)\)"`이 0건
  - 옛 이름: `--surface` → `--card`, `--text` → `--ink`, `--radius` → `--r-md`
  - `--warn`(14곳)은 쓰는 곳을 목록으로 만들어 `--wait`(대출 중·경고)과 `--danger`(오류·삭제·제적)로 나눈다
  - 색 직접 값 14곳: `#fff` → `--on-accent`, 알림 바탕 → `--wait-bg`, 그림자는 없앤다
- [x] 2.3 이용자 화면 위 띠와 시작 화면(design 결정 5). 확인: "버튼 종류", "누르기 쉬운 크기", "세 화면의 표시" 테스트 통과
  - 위 띠 왼쪽: 표시, 기관 이름, "AI 사서", 세로선 뒤 운영 시간
  - 버튼 종류는 결정 5의 표대로, 높이 56px, [직원 로그인]은 오른쪽 끝에서 가장 약하게
  - 시작 화면: 표시, 기관 이름, "AI 사서", 안내
  - 긴 기관 이름은 말줄임
- [x] 2.4 로그인 화면은 제목 위에 표시와 "AI 사서"를 둔다. 관리자 화면은 머리의 기관 이름 앞에 표시를 두고, 본문 16px·버튼 40px로 맞춘다. 배치·탭·버튼 종류는 그대로다. 확인: "세 화면의 표시" 테스트 통과
- [x] 2.5 `app/web/README.md`를 고친다. 확인: README에 아래 줄들이 있다
  - 구성 표: `logo.svg`, `fonts/`(출처, OFL)
  - 규칙: 토큰은 `base.css` 한곳(값은 `docs/ui-ux.md` 8절), 버튼 세 종류, 외부 주소 금지, 움직임 줄이기, 검사 테스트
- [x] 2.6 `uv run pytest`와 `uv run ruff check . && uv run ruff format .`이 통과하면 멈추고 알린다

## 3. 브라우저 확인 (Opus)

- [x] 3.1 서버와 DB를 켜기 전에 알린다. LLM·외부 API 호출은 없다. `check-samples/polish-ui-look.md`를 만든다(B1… 계정, 순서, 누를 것, 보여야 할 것). 헤드리스 스크린샷을 함께 둔다
  - 로그인 화면의 표시와 탭 아이콘
  - 햇살·푸른숲 키오스크
    - 위 띠·시작 화면의 기관 이름
    - 버튼 위계(로그인 전·후)와 크기
    - 글자가 커진 뒤 카드·담은 책·입력칸 넘침
  - 관리자 화면: 머리, 표·승인 목록이 16px·40px에서 넘치지 않음, `--warn`을 나눈 곳(오류 문구, 휴관 표시, 상태)
  - 글꼴: 개발자 도구로 Pretendard인지, 외부 요청이 없는지
  - 움직임 줄이기: 운영체제 설정이나 개발자 도구 렌더링 에뮬레이션
  - 긴 기관 이름 말줄임: 확인용 DB에서만 이름을 바꾸는 명령을 함께 드린다
- [x] 3.2 사용자 확인 결과를 design에 "확인 결과와 미룬 일"로 적는다. 고칠 것은 tasks에 더해 알리고, 배치 피드백은 `docs/ui-ux.md` 9절(B·C)로 보낸다

## Workflow follow-up

- 사용자 확인 뒤 `/opsx:archive`. `docs/roadmap.md`에 적을 것
  - 이 change 줄과 상태
  - 확정된 기본값: 숲 시각 체계·글꼴·표시·버튼 세 종류, 근거 `docs/ui-ux.md` 8절과 `app/web/README.md`
  - 다음 change: B 이용자 화면, C 관리자 화면
- `CLAUDE.md` 현재 단계
- 커밋은 요청할 때만, PR은 제목·본문 텍스트만
