"""[platform/operator-dashboard] 에이전트 현황."""

from datetime import timedelta
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import Tenant
from tests.helpers import add_library_book
from tests.operator.dashboard_helpers import add_run, add_shown, add_step, kst

STATUSES = {"running", "completed", "repaired", "fallback", "refused", "failed", "cancelled"}


async def _agents(client: AsyncClient) -> dict:
    res = await client.get("/operator/agents")
    assert res.status_code == 200, res.text
    return res.json()


def _profile(groups: list[dict], name: str) -> dict:
    return next(group for group in groups if group["profile"] == name)


def _library(body: dict, library: Tenant) -> dict:
    return next(row for row in body["libraries"] if row["library_id"] == library.id)


async def test_status_counts_and_failure_rate(
    fixed_today: None, operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 에이전트 현황 묶음 / 상태별 수와 실패율"""
    for _ in range(3):
        await add_run(session, library_a.id, status="completed")
    await add_run(session, library_a.id, status="fallback")
    body = await _agents(operator_client)
    assert [g["profile"] for g in body["profiles"]] == ["librarian", "admin"]
    librarian = _profile(body["profiles"], "librarian")
    assert librarian["run_count"] == 4
    assert set(librarian["status_counts"]) == STATUSES
    assert librarian["status_counts"]["completed"] == 3
    assert librarian["status_counts"]["fallback"] == 1
    assert librarian["status_counts"]["failed"] == 0
    assert (librarian["failure_count"], librarian["failure_rate"]) == (1, 0.25)
    admin = _profile(body["profiles"], "admin")
    assert admin["run_count"] == 0 and admin["failure_rate"] is None


async def test_per_library_groups(
    fixed_today: None,
    operator_client: AsyncClient,
    session: AsyncSession,
    library_a: Tenant,
    library_b: Tenant,
) -> None:
    """[platform/operator-dashboard] 에이전트 현황 묶음 / 기관별 묶음"""
    await add_run(session, library_a.id, profile="librarian")
    await add_run(session, library_a.id, profile="librarian")
    await add_run(session, library_b.id, profile="admin")
    body = await _agents(operator_client)
    assert _profile(body["profiles"], "librarian")["run_count"] == 2
    assert _profile(body["profiles"], "admin")["run_count"] == 1
    a, b = _library(body, library_a), _library(body, library_b)
    assert [_profile(a["profiles"], p)["run_count"] for p in ("librarian", "admin")] == [2, 0]
    assert [_profile(b["profiles"], p)["run_count"] for p in ("librarian", "admin")] == [0, 1]


async def test_error_step_runs(
    fixed_today: None, operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 에이전트 현황 묶음 / 오류 단계"""
    broken = await add_run(session, library_a.id)
    await add_run(session, library_a.id)
    await add_step(session, broken, 1, is_error=True)
    await add_step(session, broken, 2, is_error=True)
    group = _profile((await _agents(operator_client))["profiles"], "librarian")
    assert (group["run_count"], group["error_run_count"]) == (2, 1)


async def test_latency(
    fixed_today: None, operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 에이전트 지연 / 지연"""
    for seconds in (1, 2, 10):
        await add_run(session, library_a.id, seconds=seconds)
    await add_run(session, library_a.id, status="running", seconds=None)
    group = _profile((await _agents(operator_client))["profiles"], "librarian")
    assert group["run_count"] == 4
    assert group["latency_p50_ms"] == 2000
    assert 9000 <= group["latency_p95_ms"] <= 10000


async def test_latency_empty(
    fixed_today: None, operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 에이전트 지연 / 끝난 실행이 없으면 비어 있음"""
    await add_run(session, library_a.id, status="running", seconds=None)
    group = _profile((await _agents(operator_client))["profiles"], "librarian")
    assert group["latency_p50_ms"] is None and group["latency_p95_ms"] is None


async def test_cost(
    fixed_today: None, operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 에이전트 추정 비용 / 비용"""
    await add_run(session, library_a.id, tokens=(1_000_000, 400_000, 0, 100_000))
    group = _profile((await _agents(operator_client))["profiles"], "librarian")
    assert Decimal(group["cost_usd"]) == Decimal("0.114")
    assert group["tokens"] == {
        "input": 1_000_000,
        "cached_input": 400_000,
        "cache_write": 0,
        "output": 100_000,
    }
    assert group["unpriced_run_count"] == 0


async def test_cache_write_costs_more(
    fixed_today: None, operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 에이전트 추정 비용 / 캐시 쓰기는 입력 가격의 1.25배"""
    await add_run(session, library_a.id, tokens=(1_000_000, 0, 1_000_000, 0))
    group = _profile((await _agents(operator_client))["profiles"], "librarian")
    assert Decimal(group["cost_usd"]) == Decimal("0.125")


async def test_unpriced_model(
    fixed_today: None, operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 에이전트 추정 비용 / 가격표에 없는 모델"""
    await add_run(session, library_a.id, model="mystery-model", tokens=(1_000_000, 0, 0, 0))
    await add_run(session, library_a.id, tokens=(1_000_000, 400_000, 0, 100_000))
    group = _profile((await _agents(operator_client))["profiles"], "librarian")
    assert group["run_count"] == 2
    assert Decimal(group["cost_usd"]) == Decimal("0.114")
    assert group["unpriced_run_count"] == 1


async def test_unsupported_counts(
    fixed_today: None, operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 프로필별 값 / 못 하는 분석"""
    for kind in ("topic_count", "topic_count", "other"):
        await add_run(session, library_a.id, profile="admin", answer_record={"unsupported": kind})
    await add_run(session, library_a.id, profile="admin", answer_record={"unsupported": None})
    await add_run(session, library_a.id, profile="admin")
    body = await _agents(operator_client)
    admin = _profile(body["profiles"], "admin")
    assert admin["unsupported_counts"] == {"topic_count": 2, "other": 1}
    assert admin["recommendation"] is None
    assert _profile(body["profiles"], "librarian")["unsupported_counts"] is None


async def test_recommendation_shown(
    fixed_today: None, operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 프로필별 값 / 추천 노출"""
    run = await add_run(session, library_a.id)
    book = await add_library_book(session, library_a.id)
    for position, available in enumerate((True, True, True, False), start=1):
        await add_shown(session, run, book["id"], position, was_available=available)
    # 기간 밖 노출은 세지 않는다
    old = await add_run(session, library_a.id, started_at=kst(2026, 11, 1))
    await add_shown(session, old, book["id"], 1, shown_at=kst(2026, 11, 1))
    group = _profile((await _agents(operator_client))["profiles"], "librarian")
    assert group["recommendation"] == {"shown_count": 4, "available_rate": 0.75}
    assert _profile((await _agents(operator_client))["profiles"], "admin")["recommendation"] is None


async def test_recommendation_empty(
    fixed_today: None, operator_client: AsyncClient, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 프로필별 값 / 노출이 없으면 비율이 비어 있음"""
    group = _profile((await _agents(operator_client))["profiles"], "librarian")
    assert group["recommendation"] == {"shown_count": 0, "available_rate": None}


async def test_runs_outside_period_not_counted(
    fixed_today: None, operator_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-dashboard] 기간 / 기간 밖 실행"""
    await add_run(session, library_a.id, started_at=kst(2026, 12, 1))
    await add_run(session, library_a.id, started_at=kst(2026, 12, 9) + timedelta(hours=1))
    group = _profile((await _agents(operator_client))["profiles"], "librarian")
    assert group["run_count"] == 1
