# library

기관 공통 층이다. 어느 유형의 기관이든 쓰는 기능을 맡는다. 모든 데이터는 로그인한 기관 범위 안에서만 다룬다.

## 맡는 일

- 기관, 직원, 인증
- 기관 도서(`library_books`): 이 도서관의 그 책. 파일·입력 값과 ISBN 없는 책이 여기 있다.
- 사본(`holdings`), 회원, 대출, 희망도서 신청
- 도서 등록: 한 권 또는 엑셀·CSV 파일로 등록 후보를 모아 확인한 뒤 등록. 아직 없는 등록번호만 새 사본(대출 가능)으로 더하고, 이미 있는 사본·파일에 없는 사본·파일의 대출 상태는 건드리지 않는다(`services/registration.py`, `services/book_registration.py`)
- 서지 채움 처리 현황
- 도서명·저자 찾기와 자동완성(LLM 없음)
- 도서관 안내: 대표 연락처, 운영 시간, 휴관일, 이용 규칙, 자유 항목, 개관 여부와 반납 예정일 계산
- AI 사서: 후보 검색, 조회 tool, 프로필, 대화 세션, 개인정보 가리기, 추천 카드와 노출 기록
- 운영 에이전트: 도서·대출 분석(정해진 분석 tool), 프로필, 관리자 대화
- 작업 요청: 운영 에이전트가 제안하고 관리자가 대화의 [확인]으로 실행하는 되돌릴 수 있는 기관 안 작업(사본 상태)
- 승인 흐름: 확정 작업의 공통 상태·전이, 큐레이션(초안 → 승인 → 게시), 구매 요청서(초안 → 승인 → 확정, 정가는 승인 때 기록)
- 연체 안내: 승인 없는 양식(기관의 칸, 비면 기본 양식)과 그 양식으로 계산하는 목록
- 연체 문자: 그날의 연체를 한 묶음으로 승인받아 코드가 한 건씩 보냄(지금 발송기는 연습용)

## 구성

| 위치 | 내용 |
| --- | --- |
| `api/` | 라우터. 로직을 넣지 않는다 |
| `services/` | 비즈니스 로직. REST API와 이후 에이전트 tool이 함께 쓴다 |
| `models/` | `library`(기관·직원·세션, 연체 안내 양식 칸), `catalog`(기관 도서·사본), `registration`(등록 후보), `circulation`(회원·회원 세션·대출), `book_request`(희망도서 신청), `guide`(안내), `curation`(큐레이션), `purchase_request`(구매 요청서와 항목), `action`(작업 요청), `overdue_message`(연체 문자 묶음과 건별 기록) |
| `schemas/` | Pydantic 스키마 |
| `importing/` | 파일 읽기, 머리글 인식, 정규화. DB와 HTTP를 모른다 |
| `deps.py` | 현재 직원·기관, 역할, 현재 회원(`current_member`, 회원 세션) |
| `services/auth.py`, `api/auth.py` | 직원 로그인·로그아웃·내 정보. 연속 실패 제한(같은 아이디 15분 안 5번이면 15분 429)은 `app/core/login_limit.py`의 직원 기록을 쓴다 |
| `services/member_auth.py`, `api/auth.py` | 회원 로그인(휴대폰 번호)·로그아웃 `POST /auth/member-login`·`/auth/member-logout`(키오스크·관리자), 회원 세션(`member_sessions`) |
| `hooks.py` | 기관 개별 기능의 접점(사건, 관련 책 범위 제공자, 책 범위 `BookScope` 하나) |
| `services/book_vectors.py`, `api/book_embeddings.py` | 벡터 준비: 벡터가 없는 책의 수 `count_without_vector`, 나눠 만들기 `build_vectors` |
| `services/book_registration.py` | 행(`ParsedRow`)을 기관 도서와 사본으로 등록 `register_rows`: 도서 찾기(ISBN → 도서명·저자, 그 기관 안에서만), 빈 칸 채우기, 기관 행 잠금 `lock_library`, 훅 알림 |
| `services/registration.py`, `api/registration.py` | 등록 후보: 더하기·고치기·지우기, 묶음과 이유 계산, 도서 정보 확인 `look_up`, 책 고르기 `choose`, 등록 `register` |
| `book_scope.py` | 한 턴의 책 범위 상태 `ScopeTurn`(토글을 켜고 끄는 규칙), 요청 이름 확인, 대화 밖의 조건 |
| `enrichment_targets.py` | 운영자 층 접점 구현, 처리 현황 |
| `recommendation/` | `search`(추천 가능 조건, 키워드 검색), `lookup`(도서명·저자 찾기, 자동완성, 문장 속 도서명, 고른 책 확인), `checks`(소장 검사), `cards`(요약과 카드), `events`(노출 기록) |
| `api/catalog.py` | `GET /catalog/search`, `GET /catalog/suggest`, `GET /catalog/topic`(주제로 찾기), `GET /catalog/books/{id}/similar`(비슷한 책) |
| `api/guide.py`, `services/guide.py` | `GET/PUT /library/guide`, `/library/closures`. 개관 여부(`day_status`), 반납 예정일(`due_date`, `compute_due_date`) |
| `recommendation/authors.py` | 같은 지은이의 책 `same_author_books`, 지은이 키 SQL 식 `writer_keys_sql` |
| `services/author_keys.py` | 저자 키 다시 맞추기 `rebuild_author_keys`, 맞춰지지 않은 분류기호 세기 |
| `recommendation/embedding_text.py` | 기관 도서 벡터의 텍스트 `library_embedding_text`(표시 값, 조립 규칙은 `app/core/embedding_text.py`) |
| `recommendation/embeddings.py` | 기관 도서 벡터 적재 `run_library_embedding`, 기관을 지정한 공식 서지 벡터 적재 조건 `held_official_ids`, 두 층 유사도 조회 `similar_books`(범위 조건, 종류별 가중 평균), 저장된 벡터로 이웃 조회 `neighbors_of`(인코딩 없음), 저장된 벡터 읽기 `book_vectors` |
| `recommendation/ranking.py` | 순수 함수: 역순위 합 `fuse_rrf`, 시리즈 묶기 `cap_series`, 결과 다양화 `mmr`. DB를 모른다 |
| `recommendation/topic.py` | 주제로 찾기 `find_by_topic`(키워드·벡터 순위를 합침), 깊은 키워드 순위 `keyword_ranking`, 설정 `TopicSettings` |
| `recommendation/related.py` | 비슷한 책 `find_similar`(같은 시리즈·같은 저자·KDC·벡터 이웃·함께 대출, 판본 제외 `editions_of`, 근거), 최근 기록 `find_from_history`(기록 신호), 우리 도서관 인기 `popular_ranking`, 정보나루 인기 `national_popular_ranking`, ISBN 순위 → 소장 책 `held_ranking`, 대출 신호 공급 `LoanSignals`, 벡터 근거만 있는 책의 최소 유사도, 설정 `SimilarSettings`·`HistorySettings` |
| `recommendation/editions.py` | 같은 책의 판본 판정: 기준 책의 다른 판본 `editions_of`, 순위 목록에서 같은 책은 앞의 한 권만 `merge_editions`, 권 번호까지 지워 한 권만 `first_volumes`(전국 인기로 채울 때만) |
| `recommendation/basis.py` | 관련 책의 근거 코드 `basis_codes`와 문구 `basis_texts`(순수 함수) |
| `services/related.py` | 제품 경로: 비슷한 책 `similar_for_book`, 대화 세션의 책으로 최근 기록 `related_for_session`. REST와 tool이 이 함수만 부른다 |
| `services/topic.py` | 제품 경로: 주제로 찾기 `search_by_topic`(기본 설정, 10권, 키워드 순위로 내려가기, 키워드 근거 없음), 질의 글을 낱말로 나눠 부르는 `search_topic_text`(REST용), 실행 값 이름 `QUERY_ENCODER`. 소장 도서 검색 tool이 이 함수만 부른다 |
| `models/embedding.py` | `BookEmbedding`(기관 도서 층의 책·모델·텍스트 버전·종류마다 벡터 하나) |
| `tools.py` | AI 사서의 조회 tool: `search_collection`(주제로 찾기), `find_book`(도서명·저자 찾기), `find_related_books`(관련 책), `get_book_detail`, `get_library_guide`(안내), 범위를 좁힌 tool을 만드는 `search_tool`·`related_tool` |
| `prompts/librarian.md`, `prompts/admin.md` | 두 에이전트의 프롬프트. **내용이 모두 LLM에 가므로 설명이나 주석을 넣지 않는다.** 항목 하나가 한 줄이다. 글자를 고치면 `PROFILE_VERSION`을 올리고 까닭을 그 위 주석에 적는다. 서버가 켜질 때 한 번 읽는다. 기능의 문구는 여기 넣지 않는다(어린이는 `app/features/children/prompts/`) |
| `librarian.py` | 답 구조, 프로필 하나(`build_librarian_profile`), 정리 규칙, `LibrarianExtension` |
| `privacy.py` | 개인정보 가리기 |
| `services/chat.py` | 대화 순서: 확인, 고른 책·찾은 책, 가리기, 실행, 카드, 저장(책 id 칸), 노출 기록, 끝난 세션 삭제. 세션의 책 `session_books`. 세션 종류(`SessionKind`)별 만료·일일 상한, 운영 에이전트도 쓰는 세션 열기 `open_session`·`release` |
| `analytics/` | 분석 빌더: 분야 결정 `fields`(KDC 주류 + 분류 없음), 기간 `periods`(분석의 네 모양 입력, 구매 후보의 프리셋), 분석 축 `axes`(`AnalysisAxis`), 책 범위와 묶기 `scope`(`book_facts`, `BookFilter`) |
| `services/analytics.py` | 분석 service 넷: 소장 도서 현황 `collection_status`, 상태별 사본 `holdings_by_status`, 대출 통계 `loan_stats`, 안 빌린 책 `unborrowed_books`. REST는 아직 없고 tool이 부른다 |
| `schemas/analytics.py` | 분석 결과 스키마. 필드는 허용 목록 테스트(`tests/library/test_admin_agent.py`)가 고정한다 |
| `analytics_tools.py` | 운영 에이전트의 분석 tool 넷. 등록된 축으로 입력 모델을 조립 때 만든다. 화면용 변환 `present_*`(묶음·순위·목록 표) |
| `schemas/admin_results.py` | 운영 에이전트의 결과 사건(SSE `result`) 모양: 표 `TableResult`, 초안 링크 `DraftLink`, 작업 링크 `ActionLink`. 프로필을 import하는 `schemas/admin_agent.py`와 나눠 순환 import를 피한다 |
| `sql_analytics/` | 분석 SQL: 검사 `check.py`(sqlglot 허용 목록, 거절 이유 `Reason`), 실행 `run.py`(분석 역할·읽기 전용·3초·50행, view 목록 `load_catalog`), 묶음 `query_analytics`. view와 역할은 마이그레이션 `add_analytics_views`에 있다 |
| `sql_tools.py` | 운영 에이전트의 분석 SQL tool `run_analytics_query`(입력 `sql`·`purpose`, 결과 표 또는 거절·실패 이유) |
| `admin_agent.py` | 운영 에이전트: 답 구조(`message`, `unsupported`), 프로필 하나(`build_admin_profile`), `AdminExtension` |
| `services/admin_chat.py`, `api/admin_agent.py` | 관리자 대화 `POST /admin-agent/messages`, `DELETE /admin-agent/sessions/{id}`(키오스크 403) |
| `action_tools.py` | 운영 에이전트의 작업 제안 tool: `propose_holding_status`(등록번호·바꿀 상태). 제안만 하고 확인·취소 tool은 없다 |
| `services/admin_actions.py`, `api/admin_actions.py`, `schemas/admin_action.py` | 작업 요청: 제안 `propose_holding_status`(tool만), 읽기 `GET /admin-actions/{id}`, 확인·취소 `POST /admin-actions/{id}/confirm`·`/cancel`(모두 관리자) |
| `approval.py` | 공통 승인 틀: 상태 `ApprovalStatus`, 종류별 전이 표 `TransitionTable`(`PUBLISHING`·`CONFIRMING`), 조건부 갱신 `transition`, 실행 상태 `mark_executed`, 승인 칸 `ApprovalMixin` |
| `overdue_tools.py` | 운영 에이전트의 연체 tool: `list_overdue_loans`(회원 값 없는 결과 `OverdueLoanList`), `prepare_overdue_messages`(연체 문자 묶음 만들기만). 양식 tool과 보내는 tool은 없다 |
| `messaging.py` | 문자 발송기 접점 `MessageSender`, 연습용 `FakeSender`, 지금 발송기 `current_sender` |
| `services/overdue_messages.py`, `services/overdue_exclusion.py`, `api/overdue_messages.py` | 연체 문자: 관리 `/overdue-messages`(모두 관리자). 빼는 까닭 `exclusion_of`는 연체 안내 목록과 함께 쓴다 |
| `services/overdue_notices.py`, `api/overdue_notices.py`, `overdue_template.py` | 연체 안내: 양식 `GET`·`PUT`·`DELETE /overdue-notice-template`, 오늘의 목록 `GET /overdue-notices/today`(모두 관리자), 기본 양식 `DEFAULT_BODY`·자리표시 검사·채우기(순수 함수) |
| `services/basket.py`, `api/basket.py`, `schemas/basket.py` | 담은 책: `GET /basket`(지금 상태의 책 값 + 담은 시각), `PUT`·`DELETE /basket/{id}`, `DELETE /basket`(모두 회원 세션). 1분 정리 작업(`purge_forever`)이 만료한 줄을 지운다 |
| `services/book_requests.py`, `api/book_requests.py`, `schemas/book_request.py` | 희망도서: 신청 `POST /book-requests`(키오스크·관리자), 목록·닫기 `GET`·`PATCH /book-requests`(관리자). 이용자 화면이 REST로 바로 부른다(AI 사서 tool 아님) |
| `services/purchase_requests.py`, `api/purchase_requests.py`, `schemas/purchase_request.py` | 구매 요청서: 관리 `/purchase-requests`(모두 관리자). 금액 계산 `price_items`, 상세의 추정 금액 `request_detail`, 승인·확정 `approve_request`. 정가 조회기는 `get_list_prices`(`app/central/list_prices.py`) |
| `services/purchase_candidates.py`, `schemas/purchase_candidates.py` | 구매 후보 `GET /purchase-requests/candidates`: 희망도서(ISBN별), 인기, 분야 숫자. 필드는 허용 목록 |
| `services/setup.py` | 새 기관 들이기 `create_library`(기관, `<접두어>-admin`·`<접두어>-kiosk`, 운영 시간 처음 값 화–토 10–18시·공휴일 휴관을 한 트랜잭션으로), 겹침 확인 `ensure_available`. 운영자 스크립트 `scripts/create_library.py`만 부르고 기관 API에는 경로가 없다. 비밀번호는 스크립트가 실행 중 입력으로만 받는다 |
| `services/curations.py`, `api/curations.py` | 큐레이션: 관리 `/curations`(관리자), 게시본 읽기 `GET /librarian/curations`(키오스크·관리자). REST와 두 에이전트 tool이 같은 service를 쓴다 |

## 규칙

- `app/features`를 import하지 않는다. 기능을 이름으로 부르지 않고 훅으로 사건만 알린다.
- `app/central`은 import해도 된다. 공식 서지는 읽기만 하고, 기관의 값을 `books`에 쓰지 않는다.
- 기관은 요청 값이 아니라 인증 토큰으로 정한다. 다른 기관의 데이터는 404다 (`app/core/tenancy.py`의 `get_owned`).
- 표시 값은 `LibraryBook.shown`으로 읽는다. 공식 값이 먼저이고, 비어 있으면 기관 값이다. **소개만 반대로** 기관 값이 먼저다(`OWN_FIRST_FIELDS`). 관리자가 등록할 때 고친 소개를 쓰기 위해서이고, 다른 기관에는 보이지 않는다.
- 공식 서지에 연결된 기관 도서는 ISBN만 고칠 수 있다.
- 사본 찾기 `GET /holdings?q=`(관리자 화면 [도서 목록])는 등록번호가 같거나 도서명·저자(기관 값과 공식 서지 값 중 하나라도)에 글자가 든 사본이다. 대소문자 무시, `%`·`_`는 글자 그대로, 오타 허용 없음. `q`만 있으면 제적까지 모든 상태를 돌려준다(분실·제적을 되돌리려고 찾기 때문). `/catalog/search`는 추천 가능한 책만 찾으므로 관리용으로 쓰지 않는다.
- 도서명·저자 찾기 `GET /catalog/search`의 `similar_text`는 오타 유사로만 맞은 책에서 질의와 가장 비슷한 도서명·저자 부분이다(`lookup.similar_text`). 화면에 알리는 값이고 찾는 책과 순서에는 쓰지 않는다. 그대로 맞은 책은 null.
- **공백을 뺀 두 글자 이하의 도서명·저자 찾기는 규칙이 따로다**(`lookup._find_short`, change `improve-short-title-search`). 세 글자부터와 자동완성, 문장 속 도서명 찾기에는 쓰지 않는다. 낱자모가 있는 질의(`데ㅁ`)는 입력 중인 글자라 세 글자 이상의 규칙을 쓴다.
  - 포함: 온 글자로, 낱말 첫머리(다음 낱말로 이어져도 된다)나 한 낱말 안에서 맞아야 한다. 한 글자는 낱말 첫머리만 본다(`꿈`은 `달러구트 꿈 백화점`에 맞고 `별`은 `특별한`에 맞지 않는다). `마`는 `만복이네`에, `사과`는 `한국사 과학`에 맞지 않는다. 글자 끝은 자모 키에 `app/core/text.py`의 정규식을 써서 본다(저장한 키는 그대로).
  - 오타 유사: 두 글자에만 쓰고 낱말의 첫 두 글자끼리 비교한다. 질의로 시작하는 낱말이 그 기관에 있으면 바르게 친 것으로 보고 더하지 않는다. 순서는 자모 차이 → 도서명 → 도서명에 그 낱말이 든 책 수다. `similar_text`는 이 순서를 정한 낱말이다.
  - 정규식은 느리므로 `LIKE`와 자모 거리로 먼저 거른 낱말에만 쓴다.
- 저자 키(`library_books.author_keys`)는 저자를 쓸 때 모델(`LibraryBook._set_author_keys`)이 함께 정한다. 등록과 수정이 모두 ORM이라 따로 부르지 않는다. Core `insert`로 기관 도서를 넣는 곳(시드)은 `app/core/contributors.py`의 `author_keys`로 값을 넣어야 하고, 빠뜨리면 DB가 거부한다(기본값 없음). Core `update`로 저자를 바꾸지 않는다(`tests/catalog/test_library_book_author_keys.py`가 소스를 검사한다).
- 분류기호(`kdc`)는 쓸 때 KDC 숫자 문자열로 맞춘다(`813.7`). 읽을 수 없는 값은 공백만 정리해 둔다. 이미 저장된 행은 바꾸지 않는다.
- 키워드 검색의 비교용 값 열(`books`의 `title_compact`·`subtitle_compact`·`series_name_compact`·`author_compact`·`description_compact`, `library_books`의 `title_compact`·`author_compact`·`description_compact`)은 DB가 SQL 함수 `ko_compact`로 계산하는 생성 열이다. 코드에서 쓰지 않고, 원래 값이 NULL이면 NULL이다. 규칙은 `app/core/text.py`의 `compact`이고 `compact_sql`도 같은 함수를 부른다. 규칙을 바꾸면 함수만 바꿔서는 저장된 값이 그대로라 새 리비전에서 열을 지우고 다시 만든다.
- 도서명·저자 찾기 키(`title_jamo_starts`, `author_jamo_starts`)는 DB가 계산하는 생성 열이다. 코드에서 쓰지 않는다. 규칙은 `app/core/text.py`의 `jamo_starts`이고 SQL 함수 `ko_jamo_starts`와 같아야 한다. SQL 함수 안에서 우리 함수는 `public.ko_jamo`처럼 스키마 이름을 붙여 부른다(`pg_restore`는 `search_path`를 비워 복원하므로, 빠지면 백업이 복원되지 않는다. `test_lookup_keys_with_empty_search_path`).
- 화면에 그대로 나오는 오류 문구(`NotFoundError`, `ConflictError` 등과 `HTTPException`의 글자)는 해요체 문장에 마침표로 쓴다.
  - 내부 id, 영어 값(상태 값), 따옴표로 감싼 입력, "을(를)" 같은 겸용 조사는 넣지 않는다. 조사는 `app/core/text.py`의 `with_particle`로 고른다.
  - 대상 이름(`LABEL`)은 화면 말로 쓴다("책", "연체 안내 양식").
  - 사람이 넣은 값(등록번호, 회원번호, ISBN, 날짜)은 넣어도 되고, 휴대폰 번호는 넣지 않는다.
  - 없는 대상의 404는 `get_owned`와 승인 흐름이 같은 문구(`not_found_message`)를 쓴다. 이 문구는 tool 오류로 LLM에도 간다.
  - tool 결과로만 LLM에 가는 모듈(`*_tools.py`, `tools.py`, `analytics/`, `services/analytics.py`, `recommendation/`)의 문구는 이 규칙 밖이다.
  - `tests/platform/test_ui_copy.py`가 소스를 검사한다. 화면에 나오지 않아 그대로 둔 문구는 그 파일의 `KEPT`에 이유와 함께 둔다.
- 대화의 책 표시(`[고른 책: …]`, `[찾은 책: …]`)는 `chat_messages.note`에 두고 LLM에게는 안내(`Instruction`)로 보낸다. 이용자 문장에 섞으면 어린이 요청 판단이 도서명의 낱말을 읽는다.

## 등록 후보

[도서 등록] 탭의 책이다(`registration_candidates`, `add-registration-candidates`). 소장 도서가 아니므로 검색·추천·분석은 이 테이블을 읽지 않는다.

- **묶음과 이유는 저장하지 않는다.** 조회할 때 SQL로 계산한다(`REASON_CONDITIONS`). 이유가 하나도 없고 정보 확인을 마친 책만 등록할 수 있다. 화면의 한국어 문구는 이유 값마다 있어야 한다(테스트).
- **도서 정보 확인**(`look_up`)은 기관 API에서 외부 도서 API를 부르는 유일한 채움 경로다. 요청 하나에 10권이고 화면이 이어서 부른다. 외부 호출 동안 트랜잭션을 잡지 않고 책마다 커밋한다. 조회하는 사이 도서명·저자·ISBN이 바뀐 책은 결과를 버린다.
- **등록번호가 비면 등록할 때 매긴다**(`_expected_numbers`). 그 기관의 사본과 후보에 적힌 번호 중 끝 숫자가 가장 큰 번호의 다음이고, 하나도 없으면 `B00001`부터다. 저장하지 않고 읽을 때 계산하며, 화면에 흐리게 보이는 번호(`expected_accession_number`)와 등록하는 번호가 같은 함수에서 나온다. 사본의 등록일은 등록한 시각(`created_at`)이다.
- **공식 서지가 이미 있으면 호출하지 않는다.** 찾은 값은 후보(`found`)에 두고 등록할 때만 공식 서지로 만든다. 이미 있는 공식 서지는 고치지 않는다.
- **소개 고치기**(`description`, `finish-registration-review`): 후보에는 고친 소개만 두고 찾은 소개는 `found`에 남는다. 비었거나 찾은 소개와 같으면 고치지 않은 것(NULL)이다. 800자(`DESCRIPTION_MAX`)는 관리자가 적은 소개에만 걸고 찾은 소개는 자르지 않는다. 등록할 때 기관 도서의 소개로 쓰며(이미 소장한 책이면 바꾼다) 공식 서지에는 쓰지 않는다. 찾은 정보를 지울 때는 그것을 보고 고친 소개도 지운다.
- **입력한 정보로 등록**(`choose`에 ISBN 없이): 확인 전 책도 된다. 외부 출처가 멈춰도 등록할 수 있게 하기 위해서이고, 적은 ISBN은 남아 운영자 채움이 나중에 연결한다.
- **이미 있는 책**(`_use_held`): 더하거나 도서명·저자·ISBN을 고칠 때 그 기관이 가진 책이면 외부 확인 없이 기존 정보로 정한다. ISBN이 같은 책(적은 도서명이 다르면 확인에 맡긴다), ISBN이 비었으면 도서명·저자가 같은 책이 하나뿐일 때 그 책이다. 공식 서지가 있으면 `found`, 없으면 `input_only`다. 응답의 `held`(그 책과 지금 권수)는 저장하지 않고 등록의 도서 찾기와 같은 규칙으로 계산한다. 규칙을 바꾸면 `_held_by_isbn`·`_held_by_title`과 `book_registration._find_book`을 함께 고친다.
- **권수**(`copies`, 1~99): 등록하면 그 수만큼 사본을 만들고 번호를 이어 매긴다. 2 이상이면 등록번호는 비어 있어야 한다(DB 제약). `register`가 돌려주는 수는 후보가 아니라 사본의 수다.
- **파일**(`importing/`): 도서명 열이나 ISBN 열 중 하나만 있으면 받는다. 머리글의 흔한 표기를 인식하고, 인식하지 못한 열과 원본 파일은 저장하지 않는다.
- **고치기**: 도서명·저자·ISBN이 바뀌면 확인 전으로 돌아간다. 기증처는 받기만 하고 응답에는 있는지만 알린다.
- **등록**(`register`)은 `book_registration.register_rows`를 지난다. 한 트랜잭션이고, 기관 행을 잠근 뒤 등록번호를 다시 본다. 그사이 같은 등록번호의 사본이 생겼으면 409이고 후보는 남는다. 확인이 필요한 책은 남는다.
- 조회기(`BookFinder`)는 서버가 처음 쓸 때 만든다(`get_book_finder`). 키가 없으면 확인만 503이고 입력과 등록은 된다. 테스트는 `get_book_finder`를 바꾸고(`tests/catalog/registration_helpers.py`) 외부 API를 부르지 않는다.

## 공식 서지 연결

| 함수 | 쓰는 곳 | 기관 개별 기능에 알림 |
| --- | --- | --- |
| `link_official` | 등록, ISBN 수정 | 알림 |
| `connect_official` | 후보 등록, 운영자 실행 | 후보 등록은 `_notify`가 알리고, 운영자 실행은 알리지 않음 |

운영자 실행이 훅을 부르지 않는 것은 의도한 동작이다. 운영자 실행이 기관의 값을 바꾸면 안 되기 때문이다.

## 훅

`hooks.py`의 사건은 두 가지다.

| 사건 | 언제 |
| --- | --- |
| `official_changed` | 기관의 요청으로 공식 서지 연결이 정해졌을 때. 기관 도서는 저장돼 있다 |
| `row_applied` | 등록 후보를 등록할 때 책마다. 행에 파일에서 인식한 값(별치기호·자료실·부가기호)이 들어 있다 |

후보 등록은 새 도서의 `official_changed`를 먼저, 행마다 `row_applied`를 그다음에 부른다. 파일 근거가 외부 근거 위에 놓이게 하는 순서다.

훅은 `app/main.py`에서 등록한다. 서버를 거치지 않고 이 패키지의 service를 직접 부르는 코드를 새로 만들면 훅 등록을 함께 챙겨야 한다.

## AI 사서

- 추천 가능한 책은 대출 가능이나 대출 중 사본이 있는 그 기관의 책이다(`recommendation/search.py`의 `recommendable_ids`). 검색과 소장 검사가 이 한 곳을 쓴다.
- 키워드 검색은 표시 값의 도서명(4), 부제·시리즈·저자(3), 소개(1)를 공백을 지운 부분 문자열로 찾고 가중치를 더한다. 최대 10권이다. 비교는 검색할 때 맞추지 않고 DB가 저장한 비교용 값 열(`<칸>_compact`, 공식 서지 5칸·기관 도서 3칸)을 칸마다 `coalesce(공식, 기관)`으로 읽는다(소개는 기관 먼저, 부제·시리즈는 공식만). 공식 값과 기관 값을 한 칸에 합치지 않는다. 49,940권 벤치 기관에서 키워드 순위 p50이 1,493 → 174ms였다(`add-compact-search-columns`). AI 사서의 소장 도서 검색 tool은 이 순위와 벡터 순위를 합친 주제로 찾기(`services/topic.py`)를 쓰고, 결과는 `{books, note}`다.
- 기관 개별 기능은 `LibrarianExtension`(tool, 최종 검사, 프롬프트 문구)으로 끼운다. 이 패키지는 기능을 이름으로 부르지 않는다. 조립은 `app/main.py`가 하고, 평가도 같은 `build_librarian_profile`을 부른다.
- 쓰기 tool은 없다. 회원 로그인·대출·반납·희망도서 신청은 이용자 화면의 입력칸이 REST(`/auth/member-login`, `POST /loans`, `/loans/return`, `/book-requests`)로 바로 처리하고, 프롬프트는 화면의 [대출·반납]·[희망도서 신청]과 로그인 필요를 안내만 한다. 회원번호·휴대폰 번호·회원 토큰이 LLM·대화 기록·실행 기록에 들어갈 길을 만들지 않기 위해서다.
- `chat_messages`에는 가린 이용자 문장과 최종 답만 둔다. 최종 답에는 코드가 `[추천한 책: #id 도서명]`을 덧붙인다. 끝난 세션은 `lifespan`의 작업이 1분마다 지운다.
- tool 입력은 실행 기록에 남기지 않는다. 키워드에 이용자 문장 일부가 들어 있을 수 있어서다.
- **관련 책 tool** `find_related_books(library_book_id | None)`: id가 있으면 비슷한 책, 비우면 대화 세션의 책으로 최근 기록(모자라거나 세션에 책이 없으면 우리 도서관 인기, 그다음 전국 인기)이다. 비슷한 책 API와 같은 service(`services/related.py`)를 쓴다. 결과는 검색 결과와 같은 값에 `basis_text`를 더하고, 비면 `note`가 다음 할 일을 알린다. 입력의 책 id는 실행 기록에 남긴다(개인정보가 아니다).
- **책 범위**: 대화 요청의 `scope`(범위 이름, null은 꺼짐)·`scope_auto`와 이번 문장으로 `ScopeTurn`을 만들어 실행 값(`SCOPE_TURN`)으로 tool과 최종 검사에 넘긴다. 바뀌면 SSE `scope` 사건(`session` 뒤나 `answer` 앞), 답에는 `suggest_scope`(켜 보라는 안내, 이때 희망도서 안내는 끔). 서버는 범위를 저장하지 않는다. `GET /catalog/topic?scope=`도 같은 조건이고 빼면 범위 밖의 책만이다.
- **대화 세션의 책**: `chat_messages.library_book_ids`에 이용자 행은 고른 책·찾은 책, 답 행은 카드가 된 추천 책의 id를 코드가 쓴다. 실행 전에 그 세션의 책을 최신 순, 서로 다른 책으로 모아 실행 값(`SESSION_BOOKS`)으로 넘긴다. service가 그 기관에서 추천할 수 있는 책만 남겨 3권까지 쓴다. LLM은 이 목록을 정하지 않는다. 세션이 끝나면 메시지와 함께 지워진다.

## 같은 저자

- 책의 지은이 키는 두 층에서 읽는다. 공식 서지에 연결된 책은 기여자(`book_contributors`) 중 `author`·`original`의 이름 맞춤 키, 연결되지 않은 책은 저자 키다. 연결된 책은 기관이 적은 저자를 보지 않는다.
- 저자 키는 연결 여부와 상관없이 채운다. 연결이 풀리거나 생겨도 다시 계산하지 않기 위해서다. 읽는 쪽이 연결 여부로 고른다.
- 그린이는 기본에 넣지 않는다. 추천 실험에서 어린이 도서일 때 넣는 변형을 비교한다.
- `same_author_books`는 그 기관의 추천 가능한 책만 돌려준다. 비슷한 책의 같은 저자 신호로 제품에 나간다(`services/related.py`).
- 도서명·저자 찾기는 저자 키가 아니라 원문의 자모 키로 한다.

## 도서 임베딩

- **벡터는 두 층이다.** 책 하나는 한 층에만 속한다. 층은 `recommendation/embeddings.py`의 `IN_LIBRARY_LAYER`(연결되지 않았거나 기관 소개가 있음) 하나가 정하고, 적재·조회·현황판·벡터 준비가 함께 쓴다.
  - 공식 서지에 연결되고 기관 소개가 없는 책: 공식 서지 벡터(`official_book_embeddings`, 운영자 층, 기관 공통 테이블). 공식 서지마다 하나라 여러 기관이 함께 쓴다. 텍스트는 공식 값만이다(`app/central/embedding_text.py`).
  - 연결되지 않은 책(ISBN 없음, 못 찾음)과 기관 소개가 있는 책: 기관 도서 벡터(`book_embeddings`). 고친 소개는 그 기관만의 값이라 함께 쓰는 벡터에 넣을 수 없다. 다른 기관 데이터 테이블처럼 `library_id`와 복합 외래 키로 나눈다. 기관 도서를 지우면 벡터도 지워진다(다시 만들 수 있는 값).
- 기관 도서 벡터의 대상은 그 층의 추천 가능한 책이다(`search.py`의 추천 가능 조건). 제적·분실·파손 사본만 남은 책은 인코딩하지 않는다. 나중에 연결된 책의 기관 도서 벡터는 지우지 않고 조회가 쓰지 않는다.
- 임베딩 텍스트의 조립 규칙은 `app/core/embedding_text.py` 한 곳이다. 도서명(: 부제), 분류, 소개 순이고 빈 값은 건너뛴다. **저자는 넣지 않는다**(텍스트 버전 2). 같은 저자는 기여자·저자 키, 저자 이름 질의는 도서명·저자 찾기가 맡는다. 소개가 마지막인 것은 입력 한도에서 잘릴 때 앞의 값이 남게 하기 위해서다. **규칙을 바꾸면 `TEXT_VERSION`을 올린다.** 기관 도서 텍스트(`library_embedding_text`)는 표시 값을 쓴다(연결된 책은 공식 도서명·부제·분류에 기관 소개). 소개를 고쳐 등록하면 그 책의 예전 기관 도서 벡터를 지운다.
- 벡터마다 종류(`kind`, `TextKind`)가 있다. 지금은 책 한 권을 벡터 하나로 만드는 `full`뿐이다. 필드별 벡터는 종류를 더해 같은 테이블에 둔다(DB에는 값 목록 제약이 없다).
- 텍스트 원문은 저장하지 않는다. 벡터, 모델 이름, 텍스트 버전, 종류, 텍스트의 SHA-256만 둔다.
- 증분 적재는 현재 모델·텍스트 버전·종류의 벡터가 없거나 해시가 다른 대상만 인코딩한다. 공식 서지 채움으로 공식 서지가 생기면 다음 증분이 잡는다. 기관 값을 고쳐도 공식 서지 벡터는 바뀌지 않는다. 해시는 자르기 전 전체 텍스트의 값이라, `embedding_max_tokens`를 바꾼 뒤에는 `--full`로 다시 적재한다.
- 배치 흐름(`app/central/embedding.py`의 `run_layer`)은 두 층이 같이 쓴다. 인코딩 호출 동안 트랜잭션을 잡지 않고 배치마다 커밋한다. 중간에 멈추면 끝난 배치는 남고 증분으로 이어 한다.
- 적재하는 길은 둘이고 같은 함수를 쓴다. 파생 값만 쓰고 기관이 정한 값은 바꾸지 않으며 훅을 부르지 않는다.
  - **관리자의 벡터 준비**(`services/book_vectors.py`, `GET /book-embeddings/status`·`POST /book-embeddings/build`, 관리자만): 새로 등록한 책에 쓴다. 그 기관의 벡터가 없는 책을 요청 하나에 5권까지, 한 권씩 만들고 권마다 커밋한다. 화면이 등록 뒤 이어서 부른다. 임베딩 서버가 꺼져 있으면 오류가 아니라 중단 사유(`unavailable`, `wrong_model`)를 돌려주고 등록은 그대로다. 겹친 요청은 앱의 잠금 하나(`VectorBuilder`)로 줄을 세운다. 값이 바뀐 책은 찾지 않는다(해시를 비교하지 않는다).
  - **운영자의 `scripts/embed_books.py`**(공식 서지, 기관 도서 순서. `--layer`로 한 층만): 책이 많을 때, 값이 바뀐 책을 다시 만들 때(`--incremental`), 모델이나 텍스트 규칙을 바꿨을 때(`--full`) 쓴다.
- `similar_books`는 그 기관의 추천 가능한 책을 기준으로 책마다 속한 층의 벡터를 붙여 한 순위로 합친다(`UNION ALL`). 조회에 쓴 인코더의 모델 이름, 현재 텍스트 버전, 종류의 벡터만 비교한다. 공식 서지 벡터가 결과에 오르는 길은 이 기관의 추천 가능한 기관 도서가 그 공식 서지를 가리키는 것뿐이다. 주제로 찾기의 벡터 신호로 쓴다(AI 사서의 소장 도서 검색, `services/topic.py`).
- `similar_books`의 `within`은 순위를 매기기 전에 거는 기관 도서 id 조건이다(어린이 도서처럼 뜻은 부르는 쪽만 안다). 뽑은 뒤 거르면 조건 밖의 책에 밀려 몇 권 안 남는다. `weights`는 종류별 가중치이고 점수는 그 책에 벡터가 있는 종류들의 유사도 가중 평균이다(필드별 벡터 `title`·`category`·`description`을 합칠 때 쓴다). 종류 하나면 이전과 같다.

## 주제로 찾기

- `find_by_topic`은 "공룡 책", "가벼운 에세이" 같은 요청의 후보 순위를 만든다. LLM을 쓰지 않는다. 키워드 순위(`search.py`의 `ranked_query`와 같은 점수, 10권 상한 없음)와 벡터 순위를 역순위 합(RRF)으로 합치고, 같은 시리즈를 상한까지만 남기고(빠진 권수를 적는다), MMR로 순서를 고친다.
- 범위(그 기관, 추천 가능, `within`)는 신호마다 순위를 매기기 전에 건다. 결과마다 합친 점수와 신호별 순위(근거)가 있다. 난수가 없어 같은 입력이면 같은 결과다.
- 설정(`TopicSettings`: 신호 가중치, 벡터 질의 입력, 종류 가중치, 깊이, k, 시리즈 상한, λ)은 추천 실험(`evals/recommendation`)이 정한다. 기본은 `hybrid-k60`에 벡터 질의를 낱말로 둔 것이다(`add-topic-search-tool` 결정 2, 문장과 차이 없음, 여러 턴·다시 찾기 때문). 시리즈 묶기·MMR은 끈다.
- **제품 경로**(`services/topic.py`의 `search_by_topic`): AI 사서의 소장 도서 검색(`search_collection`, 어린이 `search_children_books`)이 이 함수만 부른다. 낱말이 있으면 기본 설정으로 앞 10권, 없으면 둘러보기(`search.search_collection`)다. 여기서 설정을 다시 고르지 않는다(결과 수만 10).
  - 질의 인코더는 대화 코드가 실행 값(`QUERY_ENCODER`)으로 넘긴다(`app/central`의 `GuardedEmbedder`, 라우터의 `get_query_encoder`). 인코더가 없거나 실패하면(꺼짐, 시간 제한, 다른 모델, 쉬는 중) 키워드 순위만으로 내려간다. 그 결과는 같은 낱말의 키워드 검색과 같다. 로그에는 실패 종류만 남고 이용자 답과 tool 결과에는 드러내지 않는다.
  - 키워드 순위가 비고 벡터 순위로만 나오면 결과의 `note`가 소개로 맞는지 보라고 알린다(키워드 근거 없음). 결과를 비우는 유사도 문턱은 없다. 결과가 비면 `note`가 다시 찾기나 희망도서를 알린다.
  - 내려가기를 `find_by_topic` 안에 두지 않는다. 실험이 같은 함수를 부르므로 실험 중의 인코딩 실패가 조용히 키워드만으로 바뀌면 안 된다.
  - 이용자 문장은 받지 않는다. 벡터 질의는 LLM이 넘긴 낱말을 이은 것이다.
  - REST `GET /catalog/topic`(`api/catalog.py`)도 이 함수를 감싼다(`search_topic_text`). 이용자 화면의 두 단계 검색이 쓴다. 친 글을 공백으로 나눈 낱말이 곧 낱말이라 "이용자 문장은 받지 않는다"와 어긋나지 않는다(화면은 100자를 넘는 글을 보내지 않는다). 글자·숫자 없는 낱말은 빼고, 남는 낱말이 없으면 둘러보기 대신 빈 목록이다. LLM·질의 저장·기록 없음.
- 벡터 인덱스는 없다. 5,000권(공식 4,500 + 기관 500) 두 층 조회가 약 45ms다(처음 한 번 약 68ms).
- CPU에서 한 권에 약 1.45초가 걸린다(ONNX, 배치 4). 전체 적재는 드물게, 평소에는 증분으로 돌린다.

## 비슷한 책과 최근 기록

- `find_similar`는 기준 책 하나에서 후보 순위를 만든다. 신호는 같은 시리즈(공식 서지 시리즈 키), 같은 저자(`same_author_books`), 같은 KDC 세목(표시 KDC가 소수점 첫째 자리까지 같음), 벡터 이웃(기준 책의 **저장된** 벡터, `neighbors_of`)이다. 질의를 인코딩하지 않아 임베딩 서버 없이 돌고, 인코더 대신 모델 이름을 받는다.
- 합치기는 RRF(`fuse_rrf`) 또는 규칙 신호 먼저(`fuse_priority`: 시리즈 → 저자 → KDC → 벡터)다. 결과마다 신호별 순위(근거)가 있다. 시리즈 묶기와 MMR은 주제로 찾기의 함수를 쓴다.
- 기준 책 자신과 같은 책의 다른 판본은 내지 않는다. 판본 규칙은 `recommendation/editions.py`의 `editions_of`다: 판본·묶음 표기를 지운 표시 도서명에서 공백·문장부호를 지운 값이 같고 지은이가 겹친다. 괄호 안 권 표기(`(봄·여름)`)도 판본으로 본다(한계).
- `category_scope`는 벡터 이웃을 같은 외부 분류 원문 안으로 좁힌다. 외부 분류는 상위 분야라 KDC 세목 대신으로 쓰지 않는다.
- 같은 KDC의 단위(`kdc_level`)는 세목(기본, 소수점 첫째 자리까지), 세 자리, 계층(세목 먼저, 그다음 세 자리)이고, 단위 안 순서(`kdc_order`)는 기준 책 벡터와 가까운 순(기본, `improve-similar-books`) 또는 도서명 순이다. 벡터 순에서 벡터가 없는 책은 그 뒤에 도서명 순으로 두고, 기준 책에 벡터가 없으면 모두 도서명 순이다. 도서명 순은 큰 세목에서 늘 같은 앞 도서명의 책을 올려 기본에서 뺐다. `kdc_scope`는 진단용으로 벡터 이웃을 같은 KDC 단위 안으로 좁힌다.
- 함께 대출(`co_loan`)은 정보나루 함께 대출 ISBN 순위에서 그 기관이 가진 추천 가능한 책만 남긴 순위다(`held_ranking`: 공식 서지 ISBN 먼저, 없으면 기관 도서 ISBN). 순위는 `LoanSignals`가 준다(실험은 파일, 제품은 `app/central/popular_loans.py`의 저장된 전국 인기만 있고 함께 대출은 보류한 `add-loan-signal-store`에서). `mania`·`reader`는 진단 신호다. ISBN 없는 기준 책이나 공급이 없으면 비어 있다.
- `find_from_history`는 최근 기록(책 목록)에서 고른다. `mean`은 기록 책 벡터의 평균, `per-book`은 책마다 만든 비슷한 책 순위의 RRF다(근거 이름 `book:<id>`). 기록 책 중 그 기관의 책만 근거로 쓴다. `mean`은 기록 신호(`signals`: 같은 KDC, 겹치는 저자, 기록 책마다의 함께 대출 RRF)를 벡터 평균 순위와 RRF로 합칠 수 있다(기본은 벡터만). 결과가 모자라면 `popular_ranking`(최근 180일 대출 행 수, 그 기관만)으로 먼저, 그다음 정보나루 인기(`national_popular_ranking`, `popular_group`: 기본은 조건 없음 `all`, 어린이 조건이면 부르는 쪽이 어린이 연령 묶음 이름을 넘긴다)로 채운다. 기록이 비어 있으면 인기로만 채우고, 둘 다 비면 빈 결과다(신착·무작위로 채우지 않는다). 인기는 순위 신호로 섞지 않는다.
- 범위(그 기관, 추천 가능, `within`)는 신호마다 순위 전에 건다. 다른 기관의 기준 책은 NotFoundError다. 설정은 추천 실험이 정한다.
- `min_vector_similarity`는 근거가 벡터 이웃 하나뿐인 책 중 기준 책 벡터와의 코사인이 문턱보다 낮은 책을 뺀다. 규칙 근거가 있는 책은 빼지 않고, 뺀 자리를 채우지 않는다. 기본은 `None`(빼지 않음)이다.

## 관련 책 (제품 경로)

- `services/related.py`가 제품 경로다. 비슷한 책 API(`GET /catalog/books/{id}/similar`)와 AI 사서 tool이 이 함수만 부른다.
  - 추천 실험의 기본 설정(`SimilarSettings()`, `HistorySettings()`)을 그대로 쓴다. 여기서 설정을 다시 고르지 않는다.
  - 저장된 벡터만 쓴다. 모델 이름은 설정의 `embedding_model`이고 임베딩 서버를 부르지 않는다. 적재 전인 책은 벡터 이웃이 비어 규칙 신호만 남는다(같은 세목은 도서명 순). 새로 등록한 책의 벡터는 관리자 화면이 등록 뒤에 준비한다.
  - 최근 기록이 모자라면 우리 도서관 인기, 그다음 저장된 전국 인기(`app/central/popular_loans.py`)로 채운다. 대출 행이 없는 기관의 "아무거나"는 전국 인기에서 나온다. 순위가 저장되지 않았으면 우리 도서관 인기에서 끝난다. 함께 대출 신호는 비어 있다(`add-loan-signal-store` 보류).
  - 전국 인기의 묶음은 부르는 쪽이 이름(`popular_group`)으로 넘긴다. 관련 책 tool은 켜진 책 범위(`BookScope.popular_group`)의 이름을, 아니면 전체를 넘긴다.
  - 전국 인기는 같은 책의 여러 권을 순위가 가장 높은 한 권만 둔다(`first_volumes`). 한 시리즈가 앞자리를 모두 차지하지 않게 한다.
  - 전국 인기로 고른 책이 카드에 있으면 답에 출처와 기준 월(`AnswerPayload.popular_source`)이 붙는다. 관련 책 tool이 실행 값 `POPULAR_BOOKS`에 id를 적고 `services/chat.py`가 정한다.
  - 기준 책은 그 기관의 찾을 수 있는 책이어야 한다(`get_findable`). 아니면 NotFoundError(404)다.
- **판본 합치기**(`dedupe-result-editions`): 제품 경로(`services/related.py`, `services/topic.py`의 순위·키워드 순위로 내려가기·둘러보기)는 결과에 같은 책의 판본이 여럿이면 앞의 한 권만 남긴다(`merge_editions`). 순위 함수에 정한 권수의 두 배를 받아 합친 뒤 자른다(합치기 전 앞 권수의 순서는 같다). 순위 함수(`find_similar`, `find_from_history`, `find_by_topic`)는 실험이 그대로 부르므로 거기서 합치지 않는다. 도서명·저자 찾기는 합치지 않는다. 카드에 다른 판본을 보이지 않는다(판본 줄·책갈피를 해 보고 뺐다, `docs/deferred.md`).
- 결과마다 근거 코드(오른 신호 모두)와 문구(두 개까지)가 있다(`recommendation/basis.py`). 순서는 시리즈 → 지은이 → 분류 → 내용 → 인기다. 분류 문구는 그 책의 표시 KDC 세목(`같은 분류 813.7`)이다. 지은이 이름은 넣지 않는다(카드에 있다).
- **범위 제공자**: 기관 개별 기능은 `hooks.register_related_scope`로 기준 책(들)에 따라 결과를 좁힐 조건을 등록한다. 공통 코드는 조건의 뜻을 모르고, 부르는 쪽이 `within`을 넘기면 그것만 걸고 넘기지 않았을 때만 비슷한 책에 등록된 조건을 건다(최근 기록에는 걸지 않는다). 서버를 거치지 않는 진입점(평가)도 같은 등록을 해야 한다.
- 질의, 실행 기록, 노출 기록을 남기지 않는다.

## 도서관 안내

- 계산에 쓰는 값(운영 시간, 휴관일, 반납일 규칙)은 칸으로 나누고, 말로만 전하는 값(시설 위치, 이용 규칙, 알림)은 자유 항목(`library_guide_entries`)으로 둔다. 정기 휴관은 저장하지 않는다. 운영 시간 구간이 없는 요일이 정기 휴관이다.
- `library_guides` 행이 없으면 안내를 등록하지 않은 기관이다. 조회는 200이고 `registered`가 false다.
- **대표 연락처는 기관 대표 번호만 둔다.** 개인 번호를 넣지 않도록 API 설명에 적었다. 코드로 막지는 않는다(대표 번호가 휴대폰인 기관이 있다).
- 반납 예정일은 `services/guide.py`의 한 함수가 정한다. REST, `get_library_guide` tool, 대출(`create_loan`)이 같은 값을 쓴다. 이미 만든 대출의 `due_on`은 나중에 휴관일을 등록해도 바꾸지 않는다.
- 공휴일은 `app/core/holidays.py`(`holidays` 패키지, 오프라인)다. 임시공휴일은 기관이 임시 휴관으로 등록한다.
- 날짜·요일·시각은 코드가 계산해 tool 결과에 넣는다. LLM은 날짜를 세지 않는다.

## 운영 에이전트

- 정해진 분석 tool로 답한다. LLM은 분석 종류·기간·축만 고르고 숫자는 `services/analytics.py`가 센다. 맞는 tool이 없는 집계만 분석 SQL로 센다(아래 절).
- **분야**는 공식 서지 KDC → 기관 도서 KDC → 사본 청구기호(제적 아닌 사본 중 가장 작은 id) 앞 세 자리 → 분류 없음 순서다. 키워드·벡터 검색으로 세지 않는다. 분야 그룹에는 0인 분야와 분류 없음도 늘 넣어 합이 전체와 같다.
- **제적 사본**은 소장 권수와 그룹에서 빼고 `withdrawn_copies`로 따로 센다. 대출 건수에는 넣는다(기록이 남는다). 권당 대출의 분모는 지금 사본 수다. 책 순위에서 사본이 모두 제적된 책은 `in_collection=false`다. 안 빌린 책은 기간 시작 전에 등록됐고 지금 사본이 있는 도서명만이다.
- **기간**은 네 모양 중 하나다: 이번 달·지난달·올해·작년(`calendar`), 최근 N일·N주·N달(`recent`), 달 하나(`month`, 연도 선택), 시작과 끝(`range`). LLM은 말한 그대로 옮기고 날짜는 `analytics/periods.py`가 `clock.today()`로 계산해 service에 넘긴다. 최근 N달은 N달 앞의 같은 날 다음 날부터다(11-19의 최근 3달은 08-20부터). 끝은 오늘로 자르고, 미래의 시작과 거꾸로 된 순서는 오류다. 구매 후보만 프리셋 7개(기본 최근 90일)를 쓴다. 결과에 계산한 기간(`period.label`)을 넣는다. 대출은 빌린 날이 기간 안이면 센다.
- **한도**: 순위 10/최대 20, 목록 20/최대 50. 목록과 순위는 `total`, `shown`, `truncated`를 낸다. 같은 수는 건수 → 도서명 가나다순 → id다.
- **분석 축**: 기관 개별 기능은 `AdminExtension(axes=...)`으로 축을 넘긴다. 이 패키지는 축 이름을 부르지 않는다. 배정이 없는 책은 기본값이다. 축이 없으면 tool 입력에도 없다.
- **기능 tool**: 기관 개별 기능은 `AdminExtension(tools=...)`으로 tool을 넘기고, 프로필의 `search_collection` 바로 뒤에 들어간다(어린이 기능의 `search_children_books`).
- 답은 해요체이고 화면 말([승인 목록], [오늘의 연체], [도서관 안내], 연체 안내 양식, 책·권·종)을 쓴다(프롬프트 원칙, v6. v7은 연체 안내 양식 안내). 초안 tool의 `note`는 사실과 금지만 담고 답에 쓸 안내 문장은 프롬프트에만 둔다(안내가 두 번 나오지 않게). 지켜지는지는 평가의 말투 지표와 초안 충실도가 잰다.
- **개인정보**: 분석은 `members`와 `holdings.donor`를 읽지 않는다. 연체는 건수만 낸다. 분석 tool 입력은 enum과 정수라 모두 실행 기록에 남긴다. 답의 `unsupported`는 최종 답의 기록 필드로 실행 행에 남고, 질문 문장은 새로 저장하지 않는다.
- **프로필 하나**: 모든 기관이 분석 tool 넷과 연체 목록 tool을 받는다(`remove-loan-mode`). 대출 행이 없는 기관은 대출 수가 0으로 나온다.
- 최종 검사는 없다. 답의 숫자가 tool 결과에 있는지는 평가(`evals/admin_agent`)로 잰다.
- **결과 사건**(관리자 화면의 표·초안 링크): 분석 tool 넷과 초안 tool 둘(큐레이션·구매 요청서)과 작업 tool 둘(사본 상태 제안·연체 문자 묶음)이 화면용 변환(`Tool.present`)을 고른다. 변환은 그 tool 파일에 두고 입력과 지금 분석 결과 모델만 읽는다(DB를 읽지 않는다). 도서·대출은 묶었을 때만 표이고(그룹 표는 막대 열), 상태별 사본·안 빌린 책은 목록 표, 초안과 작업은 종류와 id뿐이다(화면 카드가 기존 API로 읽는다). 연체 목록·구매 후보·검색 결과는 내지 않는다. 표의 칸은 일반 값이라 tool마다 열 이름 허용 목록과 심은 회원 값 테스트(`tests/library/test_admin_results_privacy.py`)가 지킨다. 열을 더하면 그 목록을 고친다. 결과는 SSE `result`로만 나가고 `chat_messages`·실행 기록·로그에 남지 않는다. 프롬프트는 표가 화면에 함께 나오는 tool만 알고 숫자를 줄마다 되풀이하지 않게 한다(v6. 표의 값은 받지 않는다).
- 세션은 AI 사서와 같은 테이블이고 종류(`kind`)로 나눈다. 다른 종류의 세션 id는 404다. 만료는 30분, 일일 상한은 200으로 AI 사서와 따로다.

## 분석 SQL

- **세 층**(`add-admin-sql-analytics`): DB 권한(역할 `chaekbang_analytics`, `analytics` view의 SELECT만, 읽기 전용, `set_config` 실행 권한 없음), view의 기관 범위(`current_setting('app.library_id')`로 거르고 기관 칸 없음, 값이 없으면 행 0), 코드 검사(`check.py`). 하나가 뚫려도 나머지가 막는다. 테스트는 검사를 거치지 않고 분석 역할로 직접 돌려 DB 층만으로 막히는지도 본다(`tests/library/test_sql_analytics_views.py`).
- **실행**(`run.py`): 부르는 쪽 세션의 트랜잭션 안 SAVEPOINT에서 읽기 전용·`statement_timeout`·기관 값·`search_path`를 정하고 역할을 바꾼 뒤 `SELECT * FROM (<SQL>) AS q LIMIT 51`을 준비된 문장으로 한 번 돌리고, 결과와 관계없이 SAVEPOINT로 되돌린다. 기관 값은 역할을 바꾸기 전에 앱 계정이 정한다. SET·RESET 문장은 권한으로 막을 수 없어서 늘 하위 질의로 감싼다.
- **검사**(`check.py`): 문장 하나 → SELECT만(트리 어디에도 쓰기·DDL·`SELECT INTO`·`FOR UPDATE` 없음) → 표는 `analytics` view만(스키마가 없으면 `analytics.`를 붙인다, CTE는 표가 아님) → 허용 함수만(`now()`는 안 되고 `current_date`) → 맨 바깥 결과에 회원 id(`loans.member_id`, `members.id`)가 집계 밖에서 나오거나 회원 id로 묶으면 거절. 회원 id는 sqlglot의 `qualify`로 `*`와 별칭을 풀어 질의 범위마다 쫓는다. 실행하는 SQL은 검사한 트리에서 다시 만든 것이다. `min(member_id)`처럼 집계 안의 값은 막지 않는다(id는 내부 번호이고 이름·연락처와 이어지는 view가 없다).
- **view 목록**은 DB의 `analytics` 스키마에서 프로세스마다 한 번 읽는다. 공통 코드는 어린이 구분 view 이름을 모른다(어린이 기능의 마이그레이션과 프롬프트 문구에 있다). 프롬프트(`prompts/admin.md`)의 view·칸 목록은 테스트가 DB와 비교한다. view를 바꾸면 프롬프트와 프로필 버전을 함께 고친다.
- 분야 칸은 `analytics/fields.py`의 규칙을 마이그레이션 때 SQL로 굳힌 것이다. 규칙을 바꾸면 새 리비전으로 view를 다시 만든다(테스트가 비교한다).
- **기록**: tool 입력(`sql`, `purpose`)과 결과 요약(`status`, `reason`, `row_count`, `truncated`, `Tool.record_output`)을 단계 기록에 남기고 결과 행은 남기지 않는다. 화면에는 성공한 결과만 표로 낸다(칸 이름은 SQL 별칭 그대로).
- **역할은 클러스터 단위**다. 마이그레이션은 역할이 없을 때만 만들고 downgrade는 지우지 않는다(테스트 DB와 개발 DB가 같은 클러스터). 마이그레이션 계정이 역할을 만들 수 있어야 한다.

## 작업 요청 (확인 후 실행)

- **승인 흐름과 따로다.** 되돌릴 수 있는 기관 안 작업(지금은 사본 상태 분실·훼손·제적 하나)을 운영 에이전트가 제안하고, 관리자가 대화 답 아래 카드의 [확인]을 누르면 REST가 실행한다. 밖으로 나가는 일과 게시·확정은 승인 흐름이다(CLAUDE.md 원칙 3).
- **테이블** `admin_actions`(`models/action.py`): 종류, 상태(`proposed`·`executed`·`cancelled`), 사본, 바꿀 상태, 제안 때의 상태(`expected_status`), 대출을 닫는지(`closes_loan`), 만든·만료·실행·취소 시각, 실행한 직원. 읽기 값에는 만료된 제안의 `expired`가 더 있다(저장하지 않는다). 기관으로 나누고 사본을 지우면 함께 지워진다.
- **제안**은 tool만 한다(`propose_holding_status`). 등록번호로 사본을 찾고(없으면 404 문구), 이미 그 상태면·대출 중인 책을 분실 밖으로 바꾸려면 오류다. 대출 중 분실은 `closes_loan`이 켜진다. 만료는 10분(`ACTION_TTL`)이다. 결과에는 도서명·등록번호·지금 상태·바꿀 상태·만료 시각뿐이고 빌린 회원은 없다.
- **확인**(`confirm_action`)은 조건부 UPDATE(`proposed`이고 만료 전)로 한 번만 잡고, 사본을 잠가 지금 상태가 `expected_status`와 다르면 되돌리고 409다. 대출을 닫는 작업은 반납(`close_open_loan`)과 분실을 한 트랜잭션에서 한다. 분실로 닫은 대출은 반납으로 집계된다(한계). 취소도 `proposed`에서만이다.
- 에이전트에는 확인·취소 tool이 없다. 확인을 부탁하면 답 아래 [확인]을 누르라고 안내한다(프롬프트 v8).

## 승인 흐름

- **상태**는 초안 테이블마다의 `status` 칸이다(`approval_status`, VARCHAR + CHECK). 공통 승인 표는 없다. 값은 `draft`, `pending_approval`, `approved`, `published`, `confirmed`, `archived`다.
- **전이**는 `approval.py`의 `transition` 하나로 한다. `UPDATE … WHERE id, library_id, status = 이전 상태`라서 겹친 요청은 하나만 반영되고, 바뀐 행이 없으면 없음(404)과 상태 충돌(409)을 나눠 올린다. 커밋은 service가 한다.
  - 제출 `draft → pending_approval`, 승인 `pending_approval → approved`, 반려 `pending_approval → draft`(사유), 내리기 `published → archived`(게시하는 종류만).
  - 내용 수정·삭제는 `draft`에서만이다(`require_status`).
- **승인과 실행은 한 트랜잭션**이다. 승인한 요청이 그 자리에서 실행(게시·확정)하고 `mark_executed`로 실행 상태와 시각(`executed_at`)을 둔다. 에이전트 실행을 다시 이어 가지 않는다. 상태가 DB에만 있으므로 서버가 다시 시작돼도 승인이 이어진다.
- **예외: 밖으로 보내는 종류**(연체 문자)는 승인을 먼저 저장한 뒤 보낸다. 보낸 문자는 되돌릴 수 없어서다. 실행이 멈추면 `approved`로 남는다. 만들 때부터 `pending_approval`이고 제출·반려가 없다.
- 승인·반려·내리기는 관리자만 한다. 승인자(`approved_by`)와 시각을 남기고, 만든 사람이 승인해도 된다.
- **새 종류 더하기**(구매 요청서가 `CONFIRMING`을 쓰는 예다): 테이블에 `ApprovalMixin`을 섞고 `library_id`로 나눈다. 확정하는 종류는 `CONFIRMING` 표를 쓴다. service에서 `transition`과 `mark_executed`를 부르고, 승인 뒤 할 일(확정)을 같은 트랜잭션 안에서 결정적인 코드로 한다. `app/models.py`의 `TENANT_TABLES`에 테이블을 넣는다.

## 희망도서

- **신청**(`POST /book-requests`)은 키오스크·관리자 모두 한다. 신청 회원은 본문이 아니라 회원 세션(`X-Member-Token`)이 정한다. 본문은 도서명(필수, 200자), 저자(선택, 100자), ISBN(선택, 13자리로 정규화·체크 숫자 검사)이고 보낸 `member_number`는 무시한다. 자유 글 칸은 없다(공용 PC라 개인정보가 섞일 수 있다).
- **회원 확인**: 회원 세션이 없거나 끝났으면 403 "회원 로그인이 필요합니다"다(회원 세션 절). 응답(`BookRequestRead`)에는 회원 값이 없고, 관리자 목록(`BookRequestAdminRead`)에만 회원번호가 있다.
- **중복**: 같은 회원이 같은 도서명(`match_key` 맞춤 키)으로 `requested` 신청이 있으면 409. 다른 회원의 같은 도서명, 닫힌 신청과 같은 도서명은 따로 저장한다. 동시 요청은 부분 UNIQUE 인덱스(`uq_book_requests_open_member_title`)가 막고 409로 바꾼다.
- **소장 검사**: ISBN이 있고 그 기관의 추천 가능한 책(공식 서지 ISBN 또는 기관 도서 ISBN, `recommendable_ids`)이면 409. 도서명만으로는 검사하지 않는다(오타 허용 찾기라 애매하다).
- **상태**는 `requested` / `closed` 두 값이고 승인 흐름 대상이 아니다. 관리자가 `PATCH /book-requests/{id}`로 닫는다(`requested`로 되돌리지 않고, 이미 닫힌 신청은 그대로 돌려준다).
- **회원 삭제**는 신청을 막지 않는다. 그 회원의 신청은 상태와 상관없이 남기고 `member_id`만 비운다(구매 근거). 대출과 같은 복합 외래 키라 `ON DELETE SET NULL`은 쓰지 않고 `delete_member`가 먼저 비운다.

## 회원

- **회원번호 자동 매기기**(`services/members.py`): `POST /members`에서 회원번호를 빼거나 비우면 서버가 매긴다. 그 기관 회원번호 중 끝이 숫자인 것에서 끝 숫자의 **값**이 가장 큰 번호(같으면 최근 등록)를 골라 앞 글자는 두고 끝 숫자 +1을 같은 자릿수로 채운다(`M0041` → `M0042`, `M9999` → `M10000`, 글자 순이 아니라 `M10` > `M9`). 끝이 숫자인 번호가 없으면 `M0001`, 50자를 넘으면 409 "회원번호를 직접 넣어 주세요."
- **동시 등록**: 자동 번호 등록만 같은 트랜잭션에서 기관 행(`libraries`)을 `FOR UPDATE`로 잠그고 계산·저장한다. 고른 번호의 값이 최대라 만든 번호가 이미 있을 수는 없고, 겹치는 것은 동시 등록뿐이다. 넣은 번호는 잠그지 않고 유일 제약이 409로 막는다.
- **목록의 대출 현황과 정렬**: `GET /members`의 줄(`MemberListRead`)은 `active_loans`(반납 안 된 대출)와 `overdue_loans`(그중 반납 예정일 < 오늘)를 더한다. 반납 안 된 대출을 회원별로 센 부분 쿼리를 `library_id`까지 맞춰 LEFT JOIN 한 번으로 센다(회원마다 따로 세지 않는다). `sort`는 `MemberSort`: `number`(회원번호 글자 순, 기본), `recent`(최근 등록), `overdue`(연체 많은 순, 같으면 회원번호).
- **회원 한 명의 지금 이용** `GET /members/{id}/activity`(관리자만, 다른 기관 회원 404): 대출 중인 책(`title`, `accession_number`, `due_on`, `overdue_days` = 오늘 − 반납 예정일, 최소 0)과 처리 전 희망도서(`title`, `author`, `created_at`)뿐이다. **반납한 대출과 닫힌 신청은 돌려주지 않는다**(도서관 이용 기록이라 민감). 그래서 기존 `/loans`·`/book-requests`에 회원 거르기를 붙이지 않고(그러면 `status=returned`로 회원의 지난 기록을 볼 길이 생긴다) 지금 것만 내는 경로를 따로 둔다. 응답에 회원 값은 없고 운영 에이전트 tool로 내놓지 않는다. 필드를 더하면 테스트의 키 목록을 고친다.

## 회원 로그인과 회원 세션

- **휴대폰 번호 하나로 로그인한다**(`POST /auth/member-login`, 비밀번호 없음). 번호는 `normalize_phone`(숫자만, 0으로 시작하는 9~11자리)으로 맞춰 `(library_id, phone)`으로 찾는다. 번호는 기관 안에서 유일하다(`uq_members_library_id_phone`, 번호 없는 기존 회원은 여럿 가능). 새 회원 등록과 번호 고치기에서 번호는 필수다(지울 수 없다). 회원 등록·수정이 겹치면 409다(번호를 메시지에 넣지 않는다). 번호 없는 회원은 로그인할 수 없다.
- **실패는 한 가지로 답한다**: 없는 번호와 형식이 틀린 번호가 같은 404 "번호를 확인해 주세요"이고 받은 번호를 메시지·로그에 넣지 않는다. 응답은 `{ member_token, expires_at }`뿐이다(이름·회원번호·번호 없음).
- **회원 세션**(`member_sessions`): 키오스크 세션(`staff_sessions`)에 묶고 수명은 3분(`member_session_minutes`, 이용자 화면의 이용 상한과 같다)이다. 토큰은 해시로만 저장한다. 한 키오스크 세션에는 열린 회원 세션이 하나라 새 로그인이 앞 세션을 끊는다. 회원을 지우면 세션도 함께 지워진다(복합 외래 키 `ON DELETE CASCADE`). 끝난 지 하루가 지난 행은 다음 로그인에서 지운다.
- **`current_member`**(`deps.py`)는 직원 토큰을 먼저 확인하고(오류는 401), `X-Member-Token`의 세션이 같은 기관·같은 키오스크 세션·철회 전·만료 전일 때만 통과한다. 아니면 403 "회원 로그인이 필요합니다"다. 401(직원 토큰)과 403(회원 세션)을 나누는 것은 이용자 화면이 회원 오류에 키오스크를 로그아웃하지 않게 하기 위해서다. 키오스크 세션이 끝나면 회원 세션도 쓸 수 없다.
- **회원 세션이 필요한 곳**은 `POST /loans`, `POST /book-requests`, 담은 책 `/basket`뿐이다. 반납(`/loans/return`)은 등록번호만 쓴다. AI 사서 대화·검색은 회원 토큰을 받지 않고 쓰지 않는다.
- 실패 횟수 제한과 문자 인증은 아직 없다(개선 사항).

## 담은 책

- **저장**: `basket_items(library_id, member_id, library_book_id, added_at)`뿐이다(검색어·대화·값 복사 없음). `(library_id, member_id)`·`(library_id, library_book_id)` 복합 외래 키가 모두 `ON DELETE CASCADE`라 회원이나 기관 도서를 지우면 함께 지워지고, 같은 회원·같은 책은 한 줄이다.
- **보관**: 담은 시각부터 3시간(`basket_keep_hours`), 10권(`basket_limit`, 11권째 409), 둘 다 코드값이다. 같은 책을 다시 담아도 시각은 그대로이고(멱등 204) 늘지 않는다. 읽을 때 3시간이 지난 줄을 거르고, `purge_forever`가 1분마다 지운다(`services/chat.py`는 `purge_expired`를 부르기만 한다).
- **API**: 회원은 회원 세션이 정하고(경로·본문에 회원 값 없음), 기관은 직원 토큰이 정한다. 담기는 `get_findable`로 확인해 없는 책·다른 기관 책·소장에서 빠진 책이 모두 같은 404이고, 빼기는 id를 검사하지 않는다(다른 기관 id는 아무것도 지우지 않고 204).
- **신선도**: `GET`이 담은 줄의 id로 `get_candidates`·`shelf_of`·`summary_values`로 지금 책 값을 만든다. 대출 중은 그대로 보이고, 추천할 수 없게 된 책은 응답에서만 숨긴다(읽기만 하고 줄은 3시간 뒤 사라진다).
- **경계**: 추천·AI 사서·분석·노출 기록·대화 기록·로그에 쓰지 않는다. 테이블을 언급하는 앱 파일을 허용 목록으로 검사한다(`tests/platform/test_basket_boundary.py`). 분석 SQL의 view에도 없다.
- **받아들인 위험**: 번호만 알면 남의 담은 책이 3시간 동안 보인다(문자 인증·실패 횟수 제한과 함께 미룸).

## 연체 안내

- **양식은 승인 없이** 기관의 칸 하나(`libraries.overdue_notice_body`, 300자)에 둔다(`simplify-overdue-notice-template`). 칸이 비면 코드의 기본 양식(`overdue_template.DEFAULT_BODY`)을 쓴다. `GET /overdue-notice-template`은 `{body, is_default, default_body}`, `PUT`은 바꾸기, `DELETE`(204)는 칸을 비워 기본 양식으로 되돌린다. 이력은 없다. 칸은 `GET /library`에 넣지 않는다(키오스크도 읽는 응답이라).
- **연체 안내 목록**(`GET /overdue-notices/today`)은 요청할 때마다 계산한다. 지금의 연체 대출(`services/loans.py`와 같은 조건) × 지금 양식 × 회원 행으로 줄마다 문안을 채우고 저장하지 않는다. 늘 200이고 `is_default`로 기본 양식인지 알린다. 회원번호 → 반납 예정일 → 대출 id 순이고 전부 돌려준다. 저장한 양식은 다음 목록 요청에 바로 쓰인다.
- **자리표시** 다섯 개(`overdue_template.py`): `{이름}` `{서명}` `{반납예정일}` `{연체일수}` `{도서관}`. `{서명}`과 `{반납예정일}`은 필수다. 모르는 자리표시와 빠진 필수는 해요체 문구로 422다(`check_body`가 `InvalidRequestError`). 채우기는 `str.replace`이고 `str.format`은 쓰지 않는다. 연체 일수는 기관 시간대의 오늘 − 반납 예정일(달력 일수)이다.
- **개인정보 경계**: 회원 값(이름·회원번호·전화번호)은 목록 REST의 줄과 채운 문안에만 있다. 양식을 저장할 때 `mask_personal`을 돌려 결과가 달라지면(전화번호·이메일·주민번호·그 기관 회원번호) 가리지 않고 거부하며(422) 메시지에 찾은 값을 넣지 않는다. 이름은 가리지 않는다(`privacy.py`의 방침).
- **회원 전화번호**(`members.phone`)는 새 회원에게 필수이고(2026-11-26부터, 번호 없는 기존 회원은 DB에 남는다) 숫자만 저장하며 기관 안에서 유일하다(회원 로그인의 열쇠). 관리자 회원 API와 연체 안내 목록에서만 돌려주고 검색(`q`)에 쓰지 않는다. 다른 곳에 복사하거나 목록을 저장하지 않으므로 회원을 지우면 함께 사라진다.
- **운영 에이전트**: 프로필에 `list_overdue_loans`가 있고 연체 안내 규칙은 프로필의 문구(`LOAN_NOTE`)에 있다. 양식 tool은 없고, "연체 안내문 만들어 줘"에는 tool 없이 [도서관 안내] 탭의 연체 안내 양식과 [오늘의 연체]를 알린다(v7). 연체 목록 결과는 도서명·등록번호·반납 예정일·연체 일수와 수(20건까지)뿐이다. 연체 문자는 `prepare_overdue_messages`로 묶음만 만들고 답 아래 [승인]을 안내한다(v10). 카나리아 테스트(`tests/library/test_overdue_tools.py`)가 LLM 요청과 기록에 회원 값이 없음을 확인한다.

## 연체 문자

- **묶음 하나를 승인한다.** 만들기(`create_batch`)는 지금의 연체 대출에서 뺄 것을 뺀 전체를 `pending_approval`로 저장하고 아무것도 보내지 않는다. 양식 문장과 날짜를 그때 고정한다. 기관마다 진행 중인 묶음은 하나이고(부분 유일 인덱스), 새로 만들면 승인 대기 묶음을 대신한다. 만든 날에만 승인할 수 있다.
- **빼는 까닭**(`exclusion_of`, 먼저 맞는 하나): 수신 거부(`members.message_opt_out`) → 번호 없음 → 휴대폰 번호 아님 → 같은 발송기로 7일 안에 보냄. 거절된 건은 빼지 않는다.
- **승인을 먼저 저장한 뒤 보낸다.** 건마다 `queued → sending`을 조건부로 잡아 커밋하고(이때 반납·수신 거부를 다시 본다), 트랜잭션 밖에서 발송기를 부르고, 결과를 커밋한다. 겹쳐 불러도 두 번 나가지 않는다.

  | 발송기의 답 | 건의 상태 | 다음 |
  | --- | --- | --- |
  | 받음 | `sent` | 계속 |
  | 거절 | `failed` | 계속 |
  | `SenderUnavailable`(보내지 않은 것이 확실) | `queued` | 멈춤 |
  | 그 밖의 오류(모름) | `unknown` | 멈춤 |

- **이어서 보내기**(`resume_batch`)는 그날만, 관리자가 눌러야 한다. `queued`만 보내고 `sending`으로 남은 건은 `unknown`으로 둔다(중복보다 빠뜨림을 고른다). 스스로 다시 보내지 않는다. 지난 날에 멈춘 묶음은 다음 묶음을 만들 때 보내지 않고 닫는다.
- **회원 값 없음**: 두 테이블에는 이름·회원번호·번호·채운 문안·회원 id가 없고 대출 id만 있다. 응답에는 대출 id도 없다. 발송기 오류는 문구에 번호가 섞일 수 있어 종류 이름만 로그에 남긴다.
- **연습용 발송기**(`FakeSender`)는 어디에도 보내지 않고 늘 성공한다. 실패는 테스트가 답을 정한 발송기(`tests/library/message_helpers.py`)를 주입해 본다.

## 구매 요청서

- **승인은 요청서 전체에** 받는다(`CONFIRMING`, 내리기 없음). 초안만 고치고 지울 수 있고(내용을 통째로 바꿈), 반려하면 사유와 함께 초안으로 돌아간다. 확정본은 고치기·지우기·제출·반려·승인이 모두 409다. 키오스크는 이 기능 전체가 403이다.
- **정가는 예산 추정과 공적 보고용 기록**이다. 단가는 YES24 상품 상세의 정가(`shopPrice`) 하나이고(`app/central/list_prices.py`), 공식 서지·기관 도서의 정가나 판매가는 쓰지 않는다. 금액(정가 × 권수, 합계)은 `price_items` 한 곳에서 int(원)로 계산하고 LLM은 보지 않는다.
  - 확정 전 상세(`GET /purchase-requests/{id}`)는 정가를 그때 조회해 추정 금액을 응답에만 담고 저장하지 않는다. 조회를 쓸 수 없으면 200으로 금액 없이 `estimate.unavailable`을 켠다. 목록은 조회하지 않는다.
  - **승인**은 상태를 읽고 읽기 트랜잭션을 끝낸 뒤 트랜잭션 밖에서 모든 항목의 정가를 조회한다(항목마다 외부 호출이라 DB 행을 잡지 않는다). 가격 없는 항목이 있으면 409(ISBN 표시), 조회 장애면 503이고 아무것도 바뀌지 않는다. 조회가 끝나면 조건부 갱신으로 승인하고, 조회하는 동안 항목이 바뀌었으면(반려 → 수정 → 재제출) 409로 되돌린 뒤, 금액·총액·조회 시각·출처를 기록하고 희망도서를 닫고 `mark_executed`로 확정한다.
- **항목은 ISBN으로 식별**한다(한 요청서에 같은 ISBN은 하나, 최대 30개, 권수 1~10). 희망도서나 기관 도서 id를 갖지 않는다. 어떤 신청에서 왔는지는 `book_requests.purchase_request_id`가 답한다. 확정하면 같은 기관에서 항목 ISBN과 같은 `requested` 신청이 모두 `closed`가 되고 그 요청서를 가리킨다(근거 종류와 상관없음). ISBN 없는 신청, 이미 닫힌 신청, 다른 기관 신청은 그대로다.
- **구매 후보**(`services/purchase_candidates.py`)는 코드가 "살 책"으로 내놓을 수 있는 것만 준다: 희망도서(ISBN별 신청 건수, 이미 소장한 ISBN 제외, ISBN 없는 신청은 건수만), 인기(기간 대출 수 순위), 분야별 권수·권당 대출 숫자. 부족 분야의 책은 관리자가 ISBN으로 직접 넣는다. 결과에는 회원 값과 가격이 없다.
- 정가 조회기는 서버가 처음 쓸 때 만든다(`get_list_prices`). 키가 없어도 서버는 시작하고 조회는 쓸 수 없다고 답한다. 테스트는 `get_list_prices`를 가짜 조회기로 바꾸고(`tests/purchase_helpers.py`) YES24를 부르지 않는다.

## 큐레이션

- 제목 40자, 소개 200자(없어도 됨), 책 3~10권(책마다 이유 60자). 같은 책은 처음 것만 남기고 남은 권수로 센다(`CurationWrite`).
- 책은 **쓸 때** 그 기관의 추천 가능한 책이어야 한다(`get_candidates`). 없거나 다른 기관이면 404, 대출 가능·대출 중 사본이 없으면 409이고 걸린 id를 메시지에 담는다. 승인 때는 다시 보지 않는다.
- **읽을 때** 지금 추천할 수 있는 책만 남긴다(`published_curations`, `recommendable_only`). 저장된 책은 바꾸지 않고, 남는 책이 없는 게시본은 뺀다. 최신 5개는 거른 뒤에 센다.
- 승인하면 바로 게시한다(`approved` → `published`). 내리면 `archived`라 이용자 쪽에서 바로 빠진다.
- 책 카드는 추천 카드와 같은 값(`summary_values`)에 저장한 이유를 더한다. 회원·기증자 값은 없다.
- 운영 에이전트의 `draft_curation`은 만들기와 제출을 한 트랜잭션으로 하고(`submit=True`), AI 사서의 `get_curations`는 게시본 읽기와 같은 함수를 쓴다.
