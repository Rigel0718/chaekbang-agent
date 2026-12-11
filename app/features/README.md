# features

기관 개별 기능이다. 기관 유형에 따라 필요하거나 필요 없는 기능을 둔다. 예를 들어 어린이 구분은 작은도서관에 필요하지만 군부대나 대학 도서관에는 필요 없다.

기능을 등록하지 않아도 `app/library`는 그대로 동작해야 한다.

## 기능 목록

### children

어린이 구분. 어린이 도서는 영유아·초등학생 대상 도서다.

| 파일 | 내용 |
| --- | --- |
| `children/models.py` | `library_book_audiences`, `Audience`, `AudienceSource` |
| `children/rules.py` | 판단 규칙: 별치기호, 자료실, 부가기호(파일과 공식 서지가 같은 규칙), 분류 원문, 어린이 요청 판단 |
| `children/tools.py` | AI 사서에 끼우는 값: `search_children_books`(소장 도서 검색과 같은 주제로 찾기, 범위는 어린이 도서. 범위는 키워드·벡터 순위를 매기기 전에 건다), `find_related_children_books`, 어린이 검사, 프롬프트 문구(`children_extension`) |
| `children/prompts/librarian.md`, `children/prompts/admin.md` | 두 에이전트에 더하는 어린이 문구. 내용이 모두 LLM에 간다. 고치면 그 프로필의 `PROFILE_VERSION`을 올린다 |
| `children/checks.py` | 어린이 최종 검사 |
| `children/analytics.py` | 운영 에이전트에 끼우는 값: 분석 축 `audience`(어린이 / 어린이로 분류되지 않음, 기본값 `general`), 어린이 도서 검색 tool `search_children_books`(AI 사서와 같은 tool), 프롬프트 문구(`admin_extension`) |
| `children/service.py` | 조회, 지정, 파일 근거, 외부 분류 근거, 갱신, 관련 책 범위 제공자(`related_scope`) |
| `children/hook.py` | 기관 공통의 사건을 service로 잇는다 |
| `children/api.py` | `/children` 라우터 |
| `children/schemas.py` | Pydantic 스키마 |

**근거의 우선순위**는 `manual`, `import_label`, `external_category`, `default` 순이다.

| 근거 | 정해지는 때 |
| --- | --- |
| `manual` | 관리자가 `PUT /children/books/{id}`로 지정 |
| `import_label` | 파일의 별치기호·자료실·부가기호. 가져오기 적용 때 |
| `external_category` | 공식 서지의 외부 근거. 부가기호(정보나루) 첫 자리가 6(초등 학습참고서)이나 7(아동)이거나, 분류 원문이 `국내도서-유아`, `국내도서-어린이`, `국내도서-초등학습서`와 정확히 일치(YES24로 만든 공식 서지). 등록, 가져오기, ISBN 수정, `POST /children/refresh` 때 |
| `default` | 근거 없음. 저장하지 않고, 행이 없으면 `general`, `default`다 |

- 어린이 구분은 기관의 요청에서만 바뀐다. 운영자의 채움 실행은 바꾸지 않으므로, 채움 뒤에는 기관 관리자가 `POST /children/refresh`를 호출한다.
- 분류 값은 카테고리 이름과 항상 같지 않아서 정확히 일치하는 값만 본다.
- 애매하면 어린이 근거로 보지 않는다. 어린이 요청에 일반 도서가 나가는 쪽이 더 큰 실수다.

**AI 사서의 어린이 요청**

- **책 범위(`scope.py`, 이용자 화면의 [어린이 책] 토글)**: 어린이 기능이 `app/library/hooks.register_book_scope`로 `children`을 등록한다(`app/main.py`, 평가 진입점). 켜지면 AI 사서의 검색·"아무거나"와 주제로 찾기는 어린이 도서만, 꺼지면 일반 도서만 낸다. 공통 코드는 이름 `children`을 모른다.
- 판단은 코드가 한다. 턴의 범위가 켜져 있거나 이번 실행에서 `search_children_books`나 `find_related_children_books`를 썼으면 어린이 요청이다. LLM의 신호는 켜는 쪽으로만 쓴다.
- 문장 규칙(`rules.classify_request`, 이번 문장만)은 13세 이하 나이나 어린이 표현(아이, 딸, 손주, 조카, 초딩 등)이면 켜고, `제가 읽을` 같은 어른 표현이면 자동으로 켜진 것만 끈다. 이용자가 직접 켠 것은 문장이 끄지 않는다. 앞 문장은 다시 보지 않고 화면이 보낸 상태가 이어 간다.
- 범위가 꺼진 검색에서 첫 낱말이 맞는 일반 책이 2권 이하이고 어린이 책이 3권 이상이면 답 아래 [어린이 책에서 찾기]를 보인다(`services/topic.py`의 `scope_hint`).
- 어린이 요청의 답에 그 기관의 어린이 도서가 아닌 책이 있으면 어린이 검사가 답을 막는다. 분류 행이 없는 책은 일반 도서다.
- `app/main.py`에서 `children_extension()`을 빼면 tool, 검사, 프롬프트 문구가 함께 빠지고 AI 사서는 그대로 돈다.
- `find_related_children_books`는 관련 책 tool(`find_related_books`)과 입력·방식이 같고 범위만 그 기관의 어린이 도서다.
- 프롬프트 문구는 어린이 요청의 뜻을 판단 규칙과 같게 적는다. 아이나 나이를 말하지 않은 주제 요청(공룡 책)과 부모가 읽을 육아·훈육 책에는 어린이 tool을 쓰지 않는다. 이 문구 없이 관련 책 tool 줄만 더했을 때 LLM이 일반 요청에도 어린이 tool을 썼다(`add-related-books` 평가).

**운영 에이전트의 어린이 축과 어린이 큐레이션**

- `admin_extension()`을 `app/main.py`가 운영 에이전트 조립에 넘긴다. 빼면 tool 입력의 `audience`, `search_children_books`, 프롬프트 문구가 함께 빠지고 다른 분석은 그대로 돈다.
- 어린이 큐레이션은 `search_children_books`로 찾고 그 결과의 책으로만 초안을 만들라고 프롬프트가 이른다. `draft_curation`은 일반 도서를 코드로 막지 않는다. 큐레이션은 승인해야 게시되고, 지켜지는지는 평가(`evals/admin_agent`의 `curation-children*`)로 잰다(`add-admin-children-curation` 결정 3).
- 운영 에이전트에는 어린이 관련 책 tool과 어린이 최종 검사가 없다.
- 그 기관에서 `children`으로 구분된 책만 배정하고, 행이 없거나 `general`인 책은 기본값 `general`로 센다. 결과 이름은 "어린이로 분류되지 않음"이다.

**관련 책 범위**

- `related_scope`를 `app/library/hooks.register_related_scope`로 등록한다(`app/main.py`, 평가 진입점). 비슷한 책은 기준 책이 그 기관의 어린이 도서이면 어린이 도서로, 아니면 일반 도서로 좁힌다(비슷한 책 API와, 범위가 꺼진 턴의 책 id 호출).
- 범위가 켜진 턴과 "아무거나"(비워 부른 호출)는 기준 책이 아니라 턴의 범위를 따른다. 부르는 쪽이 조건을 넘기면 등록된 조건은 걸지 않는다(어린이 관련 책 tool이 일반 기준 책을 받을 수 있게).

## 규칙

- `app/library`, `app/central`, `app/core`는 import해도 된다. 반대 방향은 안 된다.
- 기능의 저장소는 기능이 소유한다. 공통 테이블에 기능의 열을 더하지 않는다.
- 기관 데이터이므로 `library_id`로 나누고, 다른 기관의 데이터가 보이지 않는 테스트를 함께 둔다.

## 새 기능 추가

1. `app/features/<이름>/`을 만들고 모델, 규칙, service, API를 둔다.
2. 공통의 사건이 필요하면 `app/library/hooks.py`의 `LibraryBookHook`을 구현한다.
3. `app/main.py`에서 `register_hook`과 `include_router`로 조립한다.
4. 모델을 `app/models.py`에 등록하고 `TENANT_TABLES`에 테이블을 추가한다.
5. 테스트는 `tests/features/<이름>/`에 둔다.
6. 기능을 등록하지 않아도 공통 테스트가 통과하는지 확인한다.
