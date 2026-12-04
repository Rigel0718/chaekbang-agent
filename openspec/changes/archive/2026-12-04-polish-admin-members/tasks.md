# Tasks

LLM·외부 API 호출 없음. 묶음마다 끝에서 멈추고 알린다.

## 1. 서버: 회원번호 자동 매기기

- [x] 1.1 `tests/circulation/test_members_api.py`에 `circulation/members` delta의 "회원번호 없이 등록"과 "회원번호 자동 매기기" 시나리오마다 테스트를 먼저 더한다(docstring `[members] 요구사항 / 시나리오`). 동시 등록은 연결 둘을 따로 열어 `asyncio.gather`로 보내고 만든 행을 지운다(design D9). 확인: 새 테스트가 실패 상태로 모인다
- [x] 1.2 `schemas/circulation.py`의 `MemberCreate.member_number`를 선택으로(빈 값·공백 → None), `services/members.py`에 다음 번호 계산(design D1, SQL 한 번 + 자릿수 채우기, 50자 넘으면 409)과 자동 등록일 때만 기관 행 잠금(design D2)을 더한다. 확인: 1.1 테스트와 기존 회원 테스트 통과
- [x] 1.3 `app/library/README.md` 회원 절에 번호 매기기 규칙과 잠금을 적는다. `uv run pytest tests/circulation`과 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 2. 서버: 목록의 대출 현황·정렬과 회원 한 명의 지금 이용

- [x] 2.1 테스트를 먼저 더한다: "회원 목록의 대출 현황과 정렬" 시나리오 여섯, "회원 한 명의 지금 이용" 시나리오 여덟(응답 키 집합을 정확히 비교, 반납 기록 제외, 다른 기관 404, 키오스크 403, 외부 대출 기관). 확인: 새 테스트가 실패 상태로 모인다
- [x] 2.2 `MemberSort`(`StrEnum`), `MemberListRead`, `MemberActivity`·`MemberActivityLoan`·`MemberActivityRequest` 스키마를 더하고, `list_members`에 집계 LEFT JOIN과 정렬(design D4), 새 service `get_member_activity`(design D3)와 `GET /members/{id}/activity`(관리자만)를 더한다. 확인: 2.1 테스트, 기존 회원·대출·희망도서 테스트 통과, Swagger에 새 경로가 보인다
- [x] 2.3 `app/library/README.md` 회원 절에 목록 필드·정렬·지금 이용 경로(반납 기록을 내지 않는 이유)를 적는다. `uv run pytest`와 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 3. 화면

- [x] 3.1 `tests/platform/test_web_ui.py`에 `platform/web-ui` delta의 브라우저 확인만이 아닌 시나리오마다 소스 검사를 더하거나 고친다: `ALLOWED_CALLS`(`/library` PATCH, `/loans` GET, `/members/{id}/activity` GET), PATCH 목록에 `updateLibrary`, 회원 화면(보내는 값, 번호 필수, 회원번호를 비운 등록, 정렬 값, 회원 한 명 보기가 읽는 값), [오늘](읽는 값, 연체 수는 대출 목록에서), 도서관 안내의 대출 기간(읽는 값, 보내는 값과 순서, 화면이 막는 값). 확인: 새 검사가 실패 상태로 모인다
- [x] 3.2 `shared/api.js`에 `memberActivity(id)`, `updateLibrary(body)`(`PATCH /library`), `overdueLoanCount()`(`GET /loans?status=overdue&limit=1`)를 더하고 `members()`에 `sort`를 더한다. 확인: "부르는 경로가 서버에 있음" 통과
- [x] 3.3 `admin/main.js`가 `members`에 `mode()`를 넘기고, `admin/index.html`에 정렬 고르기·회원번호 안내·등록 문구 줄·대출 기간 칸을 더한다. `admin/members.js`를 design D5대로 고친다(열, 정렬, 비운 회원번호, 등록 뒤 최근 등록 순과 문구, 줄 펼치기). 확인: 회원 화면 검사 통과
- [x] 3.4 `admin/today.js`의 연체 줄을 design D7대로 고친다(수는 대출 목록 `total`, 1 이상일 때만 양식 확인, 경고는 따로 줄). 확인: [오늘] 검사 통과
- [x] 3.5 `admin/guide.js`를 design D6대로 고친다(기관 정보 함께 읽기, 대출 기간 확인, 안내 뒤 바뀐 때만 PATCH, 문구 셋). 확인: 도서관 안내 검사 통과
- [x] 3.6 `admin/admin.css`에 펼친 회원 줄·정렬 고르기 배치를 더한다(공통 토큰만, 좁은 화면에서 넘치지 않게). `tests/platform/test_ui_copy.py`로 새 문구(해요체, [고치기]·[더하기] 없음)를 확인한다. 확인: 색 직접 값 없음 검사와 문구 검사 통과
- [x] 3.7 `app/web/README.md`의 회원·[오늘]·도서관 안내 절과 부르는 경로 목록을 고친다. `uv run pytest tests/platform`과 `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## 4. 브라우저 확인 (헤드리스, 확인용 DB)

- [x] 4.1 `check-samples/polish-admin-members.md`(git 제외)에 확인 항목을 적는다: spec의 "브라우저 확인" 시나리오마다 계정(자체 대출·외부 대출 관리자, 키오스크), 화면 크기(세 크기), 할 일, 보여야 할 것. 확인용 DB에 쓰는 것(회원 등록, 대출·반납, 희망도서 신청, 대출 기간·안내 저장)과 되돌리는 방법(확인 전 `pg_dump -Fc` 덤프, 끝나고 복원)을 함께 적는다. 확인: 항목 수가 브라우저 확인 시나리오 수 이상
- [x] 4.2 서버·확인용 DB를 켜기 전에 무엇을 켜고 무엇을 쓰는지 알리고 승인받은 뒤, 덤프를 뜨고 확인을 돈다. 대출 기간만 실패하는 경우는 요청을 가로채 만든다(LLM·외부 API 호출 없음). 확인: 항목마다 결과와 스크린샷, 넘침 0
- [x] 4.3 덤프로 확인용 DB를 되돌리고, 확인에서 고친 것을 반영해 `uv run pytest`, `uv run ruff check . && uv run ruff format .` 통과 뒤 멈추고 알린다

## Workflow follow-up

- 사람이 확인한 뒤 archive한다. archive 전에 `docs/roadmap.md`에 이 change의 줄(상태·확인)을 더하고, `add-admin-collection-ui` 미룬 일의 "회원번호 자동 매기기", `add-admin-guide-ui` 미룬 일의 "대출 기간 고치기", `polish-admin-layout` 미룬 일의 "[오늘]의 연체 수를 양식 없이도 보이기"를 끝남으로 고치고, `docs/ui-ux.md` 9절 C 표의 같은 줄도 고치며, design "미룰 일"을 적는다. CLAUDE.md "현재 단계"의 다음 change는 VM 배포다.
- 커밋은 사용자가 요청할 때만, PR은 제목·본문 텍스트만 준다.
