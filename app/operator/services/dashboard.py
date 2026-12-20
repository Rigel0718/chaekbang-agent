"""운영자 현황 집계. 여러 기관을 가로질러 읽지만 수와 시각만 낸다(회원 값·문장은 읽지 않는다).

원칙 2(기관 분리)의 유일한 예외라서 `GROUP BY library_id`로 묶은 수만 select한다.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import Select, and_, distinct, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.models import AgentRun, AgentStep, RunStatus
from app.central.models import Book, OfficialBookEmbedding
from app.core import clock
from app.core.config import LLM_PRICES, get_settings
from app.core.embedding_text import TEXT_VERSION, TextKind
from app.library.models.catalog import EnrichmentStatus, Holding, HoldingStatus, LibraryBook
from app.library.models.chat import RecommendationEvent
from app.library.models.circulation import Loan, Member
from app.library.models.embedding import BookEmbedding
from app.library.models.library import Library, StaffRole, StaffUser
from app.library.recommendation.embeddings import IN_LIBRARY_LAYER
from app.library.recommendation.search import RECOMMENDABLE_STATUSES
from app.operator.schemas import (
    AgentGroup,
    AgentsOverview,
    CatalogOverview,
    LibrariesOverview,
    LibraryAgents,
    LibraryCatalog,
    LibraryOverview,
    Period,
    RecommendationStats,
    TokenSums,
)
from app.operator.services.popular_books import popular_status

PROFILES = ("librarian", "admin")
CACHE_WRITE_FACTOR = Decimal("1.25")
MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class Window:
    period: Period
    start_date: date
    end_date: date
    start_at: datetime  # 시작 날짜 0시(기관 시간대)


def period_window(period: Period) -> Window:
    """기관 시간대 기준 오늘을 포함한 최근 N일."""
    today = clock.today()
    start = today - timedelta(days=period.days - 1)
    start_at = datetime.combine(start, time.min, tzinfo=ZoneInfo(get_settings().library_timezone))
    return Window(period, start, today, start_at)


async def _by_library(session: AsyncSession, stmt: Select) -> dict:
    return {row[0]: row[1] for row in (await session.execute(stmt)).all()}


async def _library_names(session: AsyncSession) -> list[tuple[int, str, datetime]]:
    rows = await session.execute(
        select(Library.id, Library.name, Library.created_at).order_by(Library.id)
    )
    return [(row[0], row[1], row[2]) for row in rows]


# ---- 기관 현황 ----


async def library_overview(session: AsyncSession, period: Period) -> LibrariesOverview:
    w = period_window(period)
    staff: dict[tuple[int, StaffRole], int] = {}
    for library_id, role, count in await session.execute(
        select(StaffUser.library_id, StaffUser.role, func.count())
        .where(StaffUser.is_active.is_(True))
        .group_by(StaffUser.library_id, StaffUser.role)
    ):
        staff[(library_id, role)] = count
    holdings = await _by_library(
        session,
        select(Holding.library_id, func.count())
        .where(Holding.status != HoldingStatus.WITHDRAWN)
        .group_by(Holding.library_id),
    )
    members = await _by_library(
        session, select(Member.library_id, func.count()).group_by(Member.library_id)
    )
    loans = await _by_library(
        session,
        select(Loan.library_id, func.count())
        .where(Loan.loaned_on >= w.start_date)
        .group_by(Loan.library_id),
    )
    overdue = await _by_library(
        session,
        select(Loan.library_id, func.count())
        .where(Loan.returned_on.is_(None), Loan.due_on < w.end_date)
        .group_by(Loan.library_id),
    )
    runs = await _by_library(
        session,
        select(AgentRun.library_id, func.count())
        .where(AgentRun.started_at >= w.start_at)
        .group_by(AgentRun.library_id),
    )
    last_run = await _by_library(
        session,
        select(AgentRun.library_id, func.max(AgentRun.started_at)).group_by(AgentRun.library_id),
    )
    last_loan = await _by_library(
        session, select(Loan.library_id, func.max(Loan.loaned_on)).group_by(Loan.library_id)
    )
    rows = [
        LibraryOverview(
            library_id=library_id,
            name=name,
            created_at=created_at,
            admin_accounts=staff.get((library_id, StaffRole.ADMIN), 0),
            kiosk_accounts=staff.get((library_id, StaffRole.KIOSK), 0),
            holdings=holdings.get(library_id, 0),
            members=members.get(library_id, 0),
            loans=loans.get(library_id, 0),
            overdue_loans=overdue.get(library_id, 0),
            runs=runs.get(library_id, 0),
            last_run_at=last_run.get(library_id),
            last_loan_on=last_loan.get(library_id),
        )
        for library_id, name, created_at in await _library_names(session)
    ]
    return LibrariesOverview(
        period=period, start_date=w.start_date, end_date=w.end_date, libraries=rows
    )


# ---- 서지 현황 ----


async def catalog_overview(session: AsyncSession) -> CatalogOverview:
    settings = get_settings()
    model, version, kind = settings.embedding_model, TEXT_VERSION, TextKind.FULL.value

    official_total = await session.scalar(select(func.count(Book.id)))
    has_official_vector = exists().where(
        OfficialBookEmbedding.book_id == Book.id,
        OfficialBookEmbedding.model_name == model,
        OfficialBookEmbedding.text_version == version,
        OfficialBookEmbedding.kind == kind,
    )
    official_missing = await session.scalar(select(func.count(Book.id)).where(~has_official_vector))

    totals = await _by_library(
        session,
        select(LibraryBook.library_id, func.count()).group_by(LibraryBook.library_id),
    )
    enrichment: dict[int, Counter] = {}
    for library_id, status, count in await session.execute(
        select(LibraryBook.library_id, LibraryBook.enrichment_status, func.count()).group_by(
            LibraryBook.library_id, LibraryBook.enrichment_status
        )
    ):
        enrichment.setdefault(library_id, Counter())[status] = count
    recommendable = exists().where(
        Holding.library_id == LibraryBook.library_id,
        Holding.library_book_id == LibraryBook.id,
        Holding.status.in_(RECOMMENDABLE_STATUSES),
    )
    has_vector = exists().where(
        BookEmbedding.library_id == LibraryBook.library_id,
        BookEmbedding.library_book_id == LibraryBook.id,
        BookEmbedding.model_name == model,
        BookEmbedding.text_version == version,
        BookEmbedding.kind == kind,
    )
    missing = await _by_library(
        session,
        select(LibraryBook.library_id, func.count())
        .where(IN_LIBRARY_LAYER, recommendable, ~has_vector)
        .group_by(LibraryBook.library_id),
    )
    return CatalogOverview(
        official_books=official_total or 0,
        official_without_vector=official_missing or 0,
        popular_books=await popular_status(session),
        libraries=[
            LibraryCatalog(
                library_id=library_id,
                name=name,
                library_books=totals.get(library_id, 0),
                enrichment={s: enrichment.get(library_id, Counter())[s] for s in EnrichmentStatus},
                without_vector=missing.get(library_id, 0),
            )
            for library_id, name, _ in await _library_names(session)
        ],
    )


# ---- 에이전트 현황 ----


def estimate_cost(
    model: str, input_tokens: int, cached: int, cache_write: int, output: int
) -> Decimal | None:
    """100만 토큰당 USD 가격표로 계산한 추정 비용. 가격표에 없는 모델이면 None.

    입력 토큰은 캐시 입력과 캐시 쓰기를 포함한다. 캐시 쓰기는 입력 가격의 1.25배다.
    """
    price = LLM_PRICES.get(model)
    if price is None:
        return None
    plain = max(input_tokens - cached - cache_write, 0)
    total = (
        price.input * plain
        + price.cached_input * cached
        + price.input * CACHE_WRITE_FACTOR * cache_write
        + price.output * output
    )
    return total / MILLION


@dataclass
class _Acc:
    """프로필 하나의 합. 기관별 합을 더해 전체 합을 만든다."""

    runs: int = 0
    statuses: Counter = field(default_factory=Counter)
    input: int = 0
    cached: int = 0
    cache_write: int = 0
    output: int = 0
    cost: Decimal = Decimal(0)
    unpriced: int = 0
    errors: int = 0
    unsupported: Counter = field(default_factory=Counter)
    shown: int = 0
    available: int = 0

    def merge(self, other: "_Acc") -> None:
        self.runs += other.runs
        self.statuses.update(other.statuses)
        self.input += other.input
        self.cached += other.cached
        self.cache_write += other.cache_write
        self.output += other.output
        self.cost += other.cost
        self.unpriced += other.unpriced
        self.errors += other.errors
        self.unsupported.update(other.unsupported)
        self.shown += other.shown
        self.available += other.available


def _group(profile: str, acc: _Acc, latency: tuple[int | None, int | None]) -> AgentGroup:
    failures = acc.statuses[RunStatus.FAILED] + acc.statuses[RunStatus.FALLBACK]
    shown_rate = round(acc.available / acc.shown, 3) if acc.shown else None
    return AgentGroup(
        profile=profile,
        run_count=acc.runs,
        status_counts={s: acc.statuses[s] for s in RunStatus},
        failure_count=failures,
        failure_rate=round(failures / acc.runs, 3) if acc.runs else None,
        error_run_count=acc.errors,
        latency_p50_ms=latency[0],
        latency_p95_ms=latency[1],
        tokens=TokenSums(
            input=acc.input,
            cached_input=acc.cached,
            cache_write=acc.cache_write,
            output=acc.output,
        ),
        cost_usd=format(acc.cost.normalize(), "f"),
        unpriced_run_count=acc.unpriced,
        unsupported_counts=dict(acc.unsupported) if profile == "admin" else None,
        recommendation=(
            RecommendationStats(shown_count=acc.shown, available_rate=shown_rate)
            if profile == "librarian"
            else None
        ),
    )


def _ms(value: object) -> int | None:
    return None if value is None else round(float(value))


async def agent_overview(session: AsyncSession, period: Period) -> AgentsOverview:
    w = period_window(period)
    in_period = and_(AgentRun.started_at >= w.start_at, AgentRun.profile.in_(PROFILES))
    accs: dict[tuple[int, str], _Acc] = {}

    def acc_of(library_id: int, profile: str) -> _Acc:
        return accs.setdefault((library_id, profile), _Acc())

    for row in await session.execute(
        select(
            AgentRun.library_id,
            AgentRun.profile,
            AgentRun.model,
            AgentRun.status,
            func.count(),
            func.coalesce(func.sum(AgentRun.input_tokens), 0),
            func.coalesce(func.sum(AgentRun.cached_input_tokens), 0),
            func.coalesce(func.sum(AgentRun.cache_write_tokens), 0),
            func.coalesce(func.sum(AgentRun.output_tokens), 0),
        )
        .where(in_period)
        .group_by(AgentRun.library_id, AgentRun.profile, AgentRun.model, AgentRun.status)
    ):
        library_id, profile, model, status, count, tokens_in, cached, written, tokens_out = row
        acc = acc_of(library_id, profile)
        acc.runs += count
        acc.statuses[status] += count
        acc.input += int(tokens_in)
        acc.cached += int(cached)
        acc.cache_write += int(written)
        acc.output += int(tokens_out)
        cost = estimate_cost(model, int(tokens_in), int(cached), int(written), int(tokens_out))
        if cost is None:
            acc.unpriced += count
        else:
            acc.cost += cost

    for library_id, profile, count in await session.execute(
        select(AgentRun.library_id, AgentRun.profile, func.count(distinct(AgentRun.id)))
        .join(
            AgentStep,
            and_(AgentStep.library_id == AgentRun.library_id, AgentStep.run_id == AgentRun.id),
        )
        .where(in_period, AgentStep.is_error.is_(True))
        .group_by(AgentRun.library_id, AgentRun.profile)
    ):
        acc_of(library_id, profile).errors += count

    unsupported = AgentRun.answer_record["unsupported"].astext
    for library_id, kind, count in await session.execute(
        select(AgentRun.library_id, unsupported, func.count())
        .where(in_period, AgentRun.profile == "admin", unsupported.is_not(None))
        .group_by(AgentRun.library_id, unsupported)
    ):
        acc_of(library_id, "admin").unsupported[kind] += count

    for library_id, shown, available in await session.execute(
        select(
            RecommendationEvent.library_id,
            func.count(),
            func.count().filter(RecommendationEvent.was_available.is_(True)),
        )
        .where(RecommendationEvent.shown_at >= w.start_at)
        .group_by(RecommendationEvent.library_id)
    ):
        acc = acc_of(library_id, "librarian")
        acc.shown += shown
        acc.available += available

    duration_ms = func.extract("epoch", AgentRun.finished_at - AgentRun.started_at) * 1000
    percentiles = (
        func.percentile_cont(0.5).within_group(duration_ms),
        func.percentile_cont(0.95).within_group(duration_ms),
    )
    finished = and_(in_period, AgentRun.finished_at.is_not(None))
    by_profile: dict[str, tuple[int | None, int | None]] = {}
    for profile, p50, p95 in await session.execute(
        select(AgentRun.profile, *percentiles).where(finished).group_by(AgentRun.profile)
    ):
        by_profile[profile] = (_ms(p50), _ms(p95))
    by_library: dict[tuple[int, str], tuple[int | None, int | None]] = {}
    for library_id, profile, p50, p95 in await session.execute(
        select(AgentRun.library_id, AgentRun.profile, *percentiles)
        .where(finished)
        .group_by(AgentRun.library_id, AgentRun.profile)
    ):
        by_library[(library_id, profile)] = (_ms(p50), _ms(p95))

    libraries = await _library_names(session)
    totals = {profile: _Acc() for profile in PROFILES}
    for (_library_id, profile), acc in accs.items():
        totals[profile].merge(acc)
    return AgentsOverview(
        period=period,
        start_date=w.start_date,
        end_date=w.end_date,
        profiles=[
            _group(profile, totals[profile], by_profile.get(profile, (None, None)))
            for profile in PROFILES
        ],
        libraries=[
            LibraryAgents(
                library_id=library_id,
                name=name,
                profiles=[
                    _group(
                        profile,
                        accs.get((library_id, profile), _Acc()),
                        by_library.get((library_id, profile), (None, None)),
                    )
                    for profile in PROFILES
                ],
            )
            for library_id, name, _ in libraries
        ],
    )
