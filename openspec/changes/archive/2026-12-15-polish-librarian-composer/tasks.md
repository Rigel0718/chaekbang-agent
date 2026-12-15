# Tasks

지킬 것: 커밋은 사용자가 말할 때만 한다. push와 gh는 쓰지 않고 PR은 제목·본문 텍스트만 준다. 서버 코드·API·DB·프롬프트 변경은 없다. 동작이 스펙과 달라야 하면 delta를 먼저 고치고 알린다. 테스트 docstring에 요구사항 이름을 적는다.

## 1. 얇고 긴 입력칸

- [x] 1.1 `tests/platform/test_web_ui.py`의 "가운데 대화 칸"(한 폭 값, 세 칸 배치의 넓은 대화 칸)과 "채팅 입력칸의 보내기 아이콘"(입력칸 줄의 폭) 테스트를 새 값에 맞게 고치고 "이용자 화면 입력칸의 높이" 테스트를 쓴다. 확인: 고친·새 테스트가 실패한다
- [x] 1.2 design D1~D3대로 `shared/base.css`와 `librarian/librarian.css`를 고친다. 확인: 1.1 통과

## 2. 어린이 아이콘 토글

- [x] 2.1 `tests/platform/test_web_ui.py`에 "어린이 책 토글"의 "입력칸 안의 아이콘 버튼"·"이름표" 테스트를 쓰고 "보조 기술" 테스트를 선 색과 굵기 검사로 고친다. 확인: 고친·새 테스트가 실패한다
- [x] 2.2 design D4·D5대로 `librarian/index.html`과 `librarian.css`를 고치고 쓰지 않게 된 `.composer-options`·`.scope-check` 규칙을 지운다. 확인: 2.1 통과, 토글 동작 테스트(처음 상태, 켜고 보내기, 자동 알림, [어린이 책에서 찾기])가 고치지 않고 통과, `tests/platform/test_ui_copy.py` 통과
- [x] 2.3 `app/web/README.md`의 대화 칸 폭, 버튼 높이, [어린이 책] 토글 설명을 고친다. 확인: `720px`, `72px`, `✓`가 남은 줄이 지금 화면과 맞다

## 3. 전체 확인

- [x] 3.1 `scripts/test_changed.py`, `uv run ruff check .`, `uv run ruff format --check .`, `openspec validate polish-librarian-composer`를 돌린다. 확인: 모두 통과하고 통과 수를 알린다
- [x] 3.2 브라우저로 "모양", "켜고 끈 모양", "보내기", "세 칸 배치에서 넓게", "가운데" 시나리오를 1920·1536·1440·1280·700px 폭에서 확인한다(LLM 없이 응답을 가로챈다). 관리자 [AI 도우미] 입력칸이 전과 같은지도 본다. 확인: 시나리오마다 결과를 표로 알리고 화면 그림을 보인다
- [x] 3.3 **멈춘다.** 한 일을 요약하고 커밋할지 묻는다

## Workflow follow-up

- 사람이 확인한 뒤 archive하고, `docs/roadmap.md`의 상태와 `CLAUDE.md`의 "현재 단계"를 고친다.
