# Spec Delta

## ADDED Requirements

### Requirement: 작업 확인 카드
[AI 도우미]는 작업 결과(`kind = action`)마다 답 아래에 확인 카드를 SHALL 둔다. 카드는 `GET /admin-actions/{id}`로 읽어 서명, 등록번호, "지금 상태 → 바꿀 상태"를 보이고, 대출을 닫는 작업이면 "대출 중인 책이라 반납 처리도 함께 해요"를 보인다. 상태가 `proposed`면 [확인](채운 버튼)과 [취소](조용한 버튼)를 보이고 만료 시각까지 남은 시간을 안내한다. [확인]은 `POST /admin-actions/{id}/confirm`, [취소]는 `POST /admin-actions/{id}/cancel`을 부르고, 성공하면 카드의 버튼을 없애고 결과("분실로 바꿨어요", "취소했어요")를 보인다. 실패하면 서버 문구를 카드 안에 보이고 카드를 다시 읽는다. `executed`, `cancelled`, `expired`인 카드는 버튼 없이 그 상태를 보인다. 카드에는 회원 값이 없다.

#### Scenario: 확인 카드의 경로
- **WHEN** [AI 도우미] 스크립트에서 작업 카드가 요청하는 경로를 모으면
- **THEN** `GET /admin-actions/{id}`, `POST /admin-actions/{id}/confirm`, `POST /admin-actions/{id}/cancel`뿐이다

#### Scenario: 확인하면 바뀜
- **WHEN** 훼손 처리를 부탁한 답 아래 카드의 [확인]을 누르면
- **THEN** 카드에 버튼이 사라지고 결과 문구가 보이며, [도서 목록]에서 그 사본이 훼손으로 보인다(브라우저 확인)

#### Scenario: 만료된 카드
- **WHEN** 10분이 지난 작업 카드의 [확인]을 누르면
- **THEN** 서버 문구가 카드에 보이고 카드는 버튼 없이 만료로 보인다(브라우저 확인)

### Requirement: 초안 승인 카드
[AI 도우미]는 초안 결과(`kind = draft`)마다 답 아래에 승인 카드를 SHALL 둔다. 큐레이션 카드는 `GET /curations/{id}`로 제목과 권수를, 구매 요청서 카드는 `GET /purchase-requests/{id}`로 항목 수와 어림 금액(가격 없는 항목이 있으면 그 수)을 보인다. 승인 대기면 [승인](채운 버튼, 확인 한 번)과 [초안 보기](조용한 버튼)를 보인다. [승인]은 기존 승인 API(`POST /curations/{id}/approve`, `POST /purchase-requests/{id}/approve`)를 부르고, 성공하면 버튼을 없애고 결과("게시했어요", "확정했어요")를 보이며 승인 대기 수를 다시 센다. 실패하면 서버 문구를 카드 안에 보인다. 승인 대기가 아니면 [승인] 없이 상태와 [초안 보기]만 보인다. 반려는 카드에 없고 [승인 목록]에서 한다.

#### Scenario: 승인 카드의 경로
- **WHEN** [AI 도우미] 스크립트에서 승인 카드가 요청하는 경로를 모으면
- **THEN** 모두 큐레이션·구매 요청서의 상세와 승인 경로이고 반려 경로가 없다

#### Scenario: 대화에서 게시
- **WHEN** 큐레이션 초안을 만든 답 아래 카드의 [승인]을 누르고 확인하면
- **THEN** 카드에 "게시했어요"가 보이고 [승인 목록]의 승인 대기 수가 하나 준다(브라우저 확인)

#### Scenario: 구매 요청서 금액
- **WHEN** 구매 요청서 초안을 만든 답 아래 카드를 보면
- **THEN** 항목 수와 어림 금액이 [승인]보다 먼저 보인다(브라우저 확인)

## MODIFIED Requirements

### Requirement: 운영 대화 화면
관리자 화면의 [AI 도우미]는 `POST /admin-agent/messages`의 사건을 읽어 답 문장을 글자로 SHALL 보이고, 답 아래에 결과 사건의 표, 초안 승인 카드, 작업 확인 카드를 보인다(운영 대화의 표, 초안 보기, 초안 승인 카드, 작업 확인 카드). `status`는 답이 오기 전까지 한 줄로 보이고, `unsupported`인 답에는 못 하는 분석이라는 표시를 붙인다. [새 대화]는 대화 종료를 부르고 화면을 비운다. 세션이 끝나 404면 세션을 버리고 안내하며, 보낸 문장을 입력칸에 되돌린다. 답이 끝나면 승인 대기 수를 다시 세어 [승인 목록] 탭에 보인다.

#### Scenario: 대화 요청의 본문
- **WHEN** 관리자 화면 스크립트에서 운영 에이전트 대화 요청 본문을 만드는 곳을 검사하면
- **THEN** 본문의 키는 `session_id`, `message`뿐이다

#### Scenario: 답과 승인 대기 수
- **WHEN** [AI 도우미]에서 큐레이션 초안을 만들어 달라고 하고 답이 끝나면
- **THEN** 답 문장이 보이고 [승인 목록] 탭의 승인 대기 수가 하나 는다(브라우저 확인)

#### Scenario: 새 대화는 표도 비움
- **WHEN** 표와 카드가 보이는 대화에서 [새 대화]를 누르면
- **THEN** 답 문장, 표, 카드가 모두 사라진다(브라우저 확인)

### Requirement: 기존 API만 사용
화면은 화면 전용 API 없이 기존 API만 MUST 쓴다. 화면이 부르는 경로는 다른 클라이언트도 쓰는 일반 API이고, 화면 때문에 `/ui` 아래에 API 경로를 두지 않는다.
- 로그인 화면: 로그인, 내 정보
- 이용자 화면: 내 정보, 자동완성, 검색, 주제 검색, 비슷한 책, AI 사서 대화, 대화 종료, 도서관 안내, 게시된 큐레이션, 회원 로그인·로그아웃, 담은 책(불러오기·담기·빼기·비우기), 사본 찾기(등록번호), 대출, 반납, 희망도서 신청
- 관리자 화면: 내 정보, 로그아웃, 기관 정보(읽기, 대출 기간 바꾸기), 도서관 안내(읽기, 바꾸기), 운영 에이전트 대화와 대화 종료, 큐레이션·구매 요청서의 목록·상세·승인·반려(큐레이션은 내리기도), 작업 요청(읽기, 확인, 취소), 연체 안내 양식(읽기, 바꾸기, 기본 양식으로 되돌리기), 희망도서 목록과 닫기, 대출 목록(연체 수), 오늘의 연체 안내 목록, 장서 가져오기(올리기, 기록 목록·단건, 행 목록, 적용, 미리 보기 삭제), 장서(사본 찾기·상태 바꾸기, 반납, ISBN으로 기관 도서 확인, 기관 도서·사본 등록), 회원(목록·찾기·정렬, 등록, 고치기, 삭제, 한 명의 지금 이용), 임시 휴관일(목록, 더하기, 지우기), 도서 분류(어린이 구분 갱신)

#### Scenario: 서버 경로
- **WHEN** 서버의 경로 목록을 읽으면
- **THEN** `/ui` 아래에는 정적 파일 경로 하나만 있고 API 경로가 없다

#### Scenario: 화면이 부르는 경로
- **WHEN** 화면 스크립트에서 서버에 요청하는 경로를 모두 모으면
- **THEN** 모두 `/auth/login`, `/auth/me`, `/auth/logout`, `/auth/member-login`, `/auth/member-logout`, `/catalog/suggest`, `/catalog/search`, `/catalog/topic`, `/catalog/books/{id}/similar`, `/librarian/messages`, `/librarian/sessions/{id}`, `/librarian/curations`, `/library`, `/library/guide`, `/library/closures`, `/library/closures/{id}`, `/basket`, `/basket/{id}`, `/loans`, `/loans/return`, `/book-requests`, `/book-requests/{id}`, `/admin-agent/messages`, `/admin-agent/sessions/{id}`, `/admin-actions/{id}`, `/admin-actions/{id}/confirm`, `/admin-actions/{id}/cancel`, `/curations`, `/curations/{id}`, `/curations/{id}/approve`, `/curations/{id}/reject`, `/curations/{id}/unpublish`, `/overdue-notice-template`, `/purchase-requests`, `/purchase-requests/{id}`, `/purchase-requests/{id}/approve`, `/purchase-requests/{id}/reject`, `/overdue-notices/today`, `/holding-imports`, `/holding-imports/{id}`, `/holding-imports/{id}/rows`, `/holding-imports/{id}/apply`, `/holdings`, `/holdings/{id}`, `/library-books`, `/members`, `/members/{id}`, `/members/{id}/activity`, `/children/refresh` 중 하나다

#### Scenario: 부르는 경로가 서버에 있음
- **WHEN** 화면 스크립트가 요청하는 경로와 메서드를 서버의 경로 목록과 맞춰 보면
- **THEN** 모두 서버에 있는 경로와 메서드다(`/library`는 `GET`과 `PATCH`, `/library/guide`는 `GET`과 `PUT`, `/loans`는 `GET`과 `POST`, `/members/{id}/activity`는 `GET`, `/children/refresh`는 `POST`, `/overdue-notice-template`은 `GET`·`PUT`·`DELETE`, `/admin-actions/{id}`는 `GET`, `/admin-actions/{id}/confirm`·`/admin-actions/{id}/cancel`은 `POST`)
