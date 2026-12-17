"""도서관 정보나루 Open API 정의. 엔드포인트와 응답 필드는 여기에만 둔다.

근거: api-guides/data4library_project.md(매뉴얼 v20260620)와 실제 응답.
표지(`bookImageURL`)는 이용 제한(비영리 화면 표시만, 저장·재배포·AI 입력 금지) 때문에 읽지 않는다.
"""

from dataclasses import dataclass

SOURCE_NAME = "data4library"


@dataclass(frozen=True)
class Endpoint:
    path: str


BOOK_DETAIL = Endpoint("/srchDtlList")

# 이 API는 키를 쿼리 파라미터로만 받는다. 키가 든 URL은 출력·로그·오류에 남기지 않는다
API_KEY_PARAM = "authKey"
FORMAT_PARAM = "format"
FORMAT_JSON = "json"
ISBN_PARAM = "isbn13"
REQUEST_TIMEOUT_SECONDS = 10.0
MIN_CALL_INTERVAL_SECONDS = 0.5  # 한도가 문서에 없어 보수적으로 둔다

RESPONSE_KEY = "response"
ERROR_KEY = "error"
ERROR_CODE_KEY = "errCode"
# 찾지 못한 도서도 HTTP 200에 오류로 온다(확인 2026-11-16: "ISBN에 해당하는 도서가 없습니다.")
NOT_FOUND_ERROR_CODES = frozenset({"isbnMpngErr"})
DETAIL_KEY = "detail"
BOOK_KEY = "book"
# 오류 문구에 이 낱말이 있으면 그 사유로 본다. 그 밖의 오류는 외부 장애다
AUTH_ERROR_WORDS = ("인증", "authKey")
# "IP 등록": 등록하지 않은 IP는 하루 500건까지다(확인 2026-12-08: "1일 500건 이상 요청 시 IP 등록이
# 필요합니다."). 한도에 닿은 것이라 한도 초과로 본다
LIMIT_ERROR_WORDS = ("초과", "한도", "제한", "IP 등록")


@dataclass(frozen=True)
class BookField:
    """응답 도서에서 값을 꺼낼 키와 저장할 수 있는 최대 길이."""

    key: str
    max_length: int | None = None


# 필드 이름은 Data4LibraryRecord의 필드 이름이다. max_length는 공식 서지의 열 길이와 같다.
BOOK_FIELDS = {
    "isbn13": BookField("isbn13"),
    "bookname": BookField("bookname"),
    "author": BookField("authors", 300),
    "publisher": BookField("publisher", 200),
    "published_date": BookField("publication_date"),
    "kdc": BookField("class_no", 20),
    "category": BookField("class_nm", 100),
    "addition_symbol": BookField("addition_symbol"),
    "volume": BookField("vol", 50),
    "description": BookField("description"),
}
TITLE_MAX_LENGTH = 500
SUBTITLE_MAX_LENGTH = 500
ADDITION_SYMBOL_LENGTH = 5

# --- 대출 신호 (`add-loan-signals`) ---
# 도서별 이용 분석(8번): 함께 대출된 책·마니아 추천·다독자 추천(최근 36개월, 최대 10권씩)
USAGE_ANALYSIS = Endpoint("/usageAnalysisList")
# 인기대출도서(3번): 전국 공공도서관, 연령·기간 조건
POPULAR_LOANS = Endpoint("/loanItemSrch")

USAGE_BOOK_KEY = "book"  # 기준 책
USAGE_LOAN_COUNT_KEY = "loanCnt"
CO_LOANS_KEY = "coLoanBooks"
MANIA_KEY = "maniaRecBooks"
READER_KEY = "readerRecBooks"
POPULAR_DOCS_KEY = "docs"
POPULAR_DOC_KEY = "doc"
POPULAR_LOAN_COUNT_KEY = "loan_count"
LIST_ISBN_KEY = "isbn13"

AGE_PARAM = "age"
START_PARAM = "startDt"
END_PARAM = "endDt"
PAGE_SIZE_PARAM = "pageSize"
# 순위를 수천 권씩 한 번에 받아 느리다(확인 2026-12-17: 5,000권에 8~21초)
POPULAR_REQUEST_TIMEOUT_SECONDS = 60.0


@dataclass(frozen=True)
class AgeGroup:
    """인기대출도서의 연령 묶음. `age`가 None이면 연령 조건이 없다(전체)."""

    key: str
    age: str | None


# 어린이 조건은 나이를 나누지 않으므로 영유아·유아·초등을 한 번에 부른다
AGE_ALL = AgeGroup("all", None)
AGE_CHILDREN = AgeGroup("children", "0;6;8")
AGE_TEEN = AgeGroup("teen", "14")
AGE_ADULT = AgeGroup("adult", "20;30;40;50;60")
AGE_GROUPS = (AGE_ALL, AGE_CHILDREN, AGE_TEEN, AGE_ADULT)

# --- 벤치용 도서 (`add-bench-collection`) ---
# 서비스 코드는 이 둘을 부르지 않는다. `evals/bench/`만 쓴다.
# 정보공개 도서관 조회(1번)와 도서관별 소장 도서 조회(2번, `type=ALL`)
LIBRARY_LIST = Endpoint("/libSrch")
LIBRARY_ITEMS = Endpoint("/itemSrch")

PAGE_NO_PARAM = "pageNo"
LIBRARY_CODE_PARAM = "libCode"
ITEM_TYPE_PARAM = "type"
ITEM_TYPE_ALL = "ALL"
# 한 번에 받는 건수. 소장 도서 조회는 500까지 확인했다(2026-12-08: 1,000과 10,000은 빈 응답)
LIBRARY_PAGE_SIZE = 500
ITEM_PAGE_SIZE = 500
# 소장 도서 조회는 쪽이 커서 길게 둔다(500건이 0.8초, 느릴 때 5초)
ITEM_REQUEST_TIMEOUT_SECONDS = 30.0

TOTAL_KEY = "numFound"
LIBRARIES_KEY = "libs"
LIBRARY_KEY = "lib"
LIBRARY_CODE_KEY = "libCode"
LIBRARY_NAME_KEY = "libName"
LIBRARY_BOOK_COUNT_KEY = "BookCount"  # 단행본 수(권). 종 수와 다를 수 있다
ITEM_DOCS_KEY = "docs"
ITEM_DOC_KEY = "doc"
CALL_NUMBERS_KEY = "callNumbers"
CALL_NUMBER_KEY = "callNumber"
# 받은 파일에 남기는 값. 여기에 없는 키(표지 `bookImageURL` 포함)는 읽지 않는다.
# 서지 값의 키는 도서 상세(`BOOK_FIELDS`)와 같아 같은 해석(`parse_book`)을 쓴다
ITEM_KEYS = (
    "bookname",
    "authors",
    "publisher",
    "publication_year",
    "isbn13",
    "set_isbn13",
    "addition_symbol",
    "vol",
    "class_no",
    "class_nm",
    "reg_date",
)
CALL_NUMBER_KEYS = (
    "separate_shelf_code",
    "separate_shelf_name",
    "book_code",
    "shelf_loc_code",
    "shelf_loc_name",
    "copy_code",
)
# 청구기호로 잇는 순서: 별치기호, 주제분류, 도서기호, 복본기호. 주제분류는 책의 값(`class_no`)이다
CALL_NUMBER_PREFIX_KEY = "separate_shelf_code"
CALL_NUMBER_BOOK_KEY = "book_code"
CALL_NUMBER_COPY_KEY = "copy_code"
CALL_NUMBER_MAX_LENGTH = 100
