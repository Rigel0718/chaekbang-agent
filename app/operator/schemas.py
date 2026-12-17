"""운영자 API의 요청·응답 스키마."""

from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.agent.models import RunStatus
from app.central.models import LoanAgeGroup
from app.library.models.catalog import EnrichmentStatus


class OperatorLoginRequest(BaseModel):
    # 계정 열의 길이와 같다. 로그인 실패 기록(메모리)에 쌓이는 값의 크기도 묶는다.
    login_id: str = Field(max_length=100)
    password: str


class OperatorLoginResponse(BaseModel):
    token: str
    token_type: str = "bearer"
    expires_at: datetime


class OperatorMe(BaseModel):
    login_id: str


# ---- 현황 API ----


class Period(StrEnum):
    """현황 기간. 기관 시간대 기준 오늘을 포함한 최근 N일이다."""

    WEEK = "7d"
    MONTH = "30d"

    @property
    def days(self) -> int:
        return int(self.value[:-1])


class LibraryOverview(BaseModel):
    library_id: int
    name: str
    created_at: datetime
    admin_accounts: int
    kiosk_accounts: int
    holdings: int  # 제적 빼고
    members: int
    loans: int  # 기간 안에 빌린 수
    overdue_loans: int  # 지금 연체
    runs: int  # 기간 안에 시작한 에이전트 실행
    last_run_at: datetime | None
    last_loan_on: date | None


class LibrariesOverview(BaseModel):
    period: Period
    start_date: date
    end_date: date
    libraries: list[LibraryOverview]


class LibraryCatalog(BaseModel):
    library_id: int
    name: str
    library_books: int
    enrichment: dict[EnrichmentStatus, int]
    without_vector: int  # 공식 서지에 연결되지 않은 추천 가능한 책 중 지금 벡터가 없는 것


class PopularGroup(BaseModel):
    """저장된 전국 인기 순위 한 묶음의 상태. 순위 목록은 내지 않는다."""

    age_group: LoanAgeGroup
    count: int
    received_on: date
    days_since: int  # 받은 뒤 지난 날수(기관 시간대)


class CatalogOverview(BaseModel):
    official_books: int
    official_without_vector: int
    popular_books: list[PopularGroup]  # 저장된 순위가 없으면 빈 목록
    libraries: list[LibraryCatalog]


class TokenSums(BaseModel):
    input: int  # 캐시 입력과 캐시 쓰기를 포함한다
    cached_input: int
    cache_write: int
    output: int


class RecommendationStats(BaseModel):
    shown_count: int
    available_rate: float | None


class AgentGroup(BaseModel):
    profile: str
    run_count: int
    status_counts: dict[RunStatus, int]
    failure_count: int  # failed + fallback
    failure_rate: float | None
    error_run_count: int  # 오류 단계가 하나라도 있는 실행
    latency_p50_ms: int | None
    latency_p95_ms: int | None
    tokens: TokenSums
    cost_usd: str  # 가격표에 있는 모델의 실행만 센 추정 비용
    unpriced_run_count: int
    unsupported_counts: dict[str, int] | None  # 운영 에이전트만
    recommendation: RecommendationStats | None  # AI 사서만


class LibraryAgents(BaseModel):
    library_id: int
    name: str
    profiles: list[AgentGroup]


class AgentsOverview(BaseModel):
    period: Period
    start_date: date
    end_date: date
    profiles: list[AgentGroup]
    libraries: list[LibraryAgents]
