"""[library/collection-analytics] 분석 기간 입력, 최근 기간, 달 하나, 시작과 끝. 날짜를 지정한다."""

from datetime import date
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools import ToolContext
from app.core import clock
from app.library.analytics.periods import PeriodError, PeriodInput, resolve_period
from app.library.analytics_tools import GET_LOAN_STATS, LIST_UNBORROWED_BOOKS, analytics_tools
from tests.library.analytics_helpers import TODAY, book, loan, member

INPUT = TypeAdapter(PeriodInput)


def _days(value: dict[str, Any], today: date = TODAY) -> tuple[str, str]:
    period = resolve_period(INPUT.validate_python(value), today)
    assert period.in_progress == (period.end == today)
    return period.start.isoformat(), period.end.isoformat()


def _calendar(name: str) -> dict[str, Any]:
    return {"kind": "calendar", "name": name}


def _recent(count: int, unit: str) -> dict[str, Any]:
    return {"kind": "recent", "count": count, "unit": unit}


def _month(month: int, year: int | str | None = None) -> dict[str, Any]:
    return {"kind": "month", "month": month, "year": year}


def _range(start: tuple, end: tuple) -> dict[str, Any]:
    """점은 (월, 일, 연도). 일은 None일 수 있고 연도는 없어도 된다."""

    def point(month, day=None, year=None):
        return {"year": year, "month": month, "day": day}

    return {"kind": "range", "start": point(*start), "end": point(*end)}


# 분석 기간 입력


def test_calendar_periods() -> None:
    """[library/collection-analytics] 분석 기간 입력 / 달력 기간 계산"""
    assert _days(_calendar("this_month")) == ("2026-11-01", "2026-11-19")
    assert _days(_calendar("last_month")) == ("2026-10-01", "2026-10-31")
    assert _days(_calendar("this_year")) == ("2026-01-01", "2026-11-19")
    assert _days(_calendar("last_year")) == ("2025-01-01", "2025-12-31")
    assert _days(_calendar("last_month"), date(2026, 1, 5)) == ("2025-12-01", "2025-12-31")
    label = resolve_period(INPUT.validate_python(_calendar("this_month")), TODAY).label
    assert label == "2026년 11월 1일~19일"


def _tools() -> dict[str, Any]:
    return {t.name: t for t in analytics_tools(())}


LOAN_ARGS = {"group_by": None, "fields": None, "top_n": 10}


def test_tools_need_period() -> None:
    """[library/collection-analytics] 분석 기간 입력 / 기간 없음"""
    for name, rest in ((GET_LOAN_STATS, LOAN_ARGS), (LIST_UNBORROWED_BOOKS, {"fields": None})):
        model = _tools()[name].input_model
        rest = rest if name == GET_LOAN_STATS else {**rest, "limit": 20}
        model.model_validate({**rest, "period": _calendar("this_month")})
        for missing in (rest, {**rest, "period": None}):
            with pytest.raises(ValidationError):
                model.model_validate(missing)


def test_mixed_shapes_rejected() -> None:
    """[library/collection-analytics] 분석 기간 입력 / 두 모양을 섞음"""
    with pytest.raises(ValidationError):
        INPUT.validate_python({**_recent(2, "month"), "month": 9, "year": None})


def test_old_values_rejected() -> None:
    """[library/collection-analytics] 분석 기간 입력 / 예전 프리셋 값"""
    model = _tools()[GET_LOAN_STATS].input_model
    for old in (
        {"period": "last_90_days"},
        {"period": None, "month": 9},
        {"period": _calendar("last_90_days")},
        {"period": _calendar("this_month"), "month": 9},
    ):
        with pytest.raises(ValidationError):
            model.model_validate({**LOAN_ARGS, **old})


async def test_range_counts_own_library(
    session: AsyncSession, library_a, library_b, monkeypatch: pytest.MonkeyPatch
) -> None:
    """[library/collection-analytics] 분석 기간 입력 / 다른 기관의 기간 안 대출"""
    monkeypatch.setattr(clock, "today", lambda: TODAY)
    for library_id, days in ((library_a.id, (5, 16)), (library_b.id, (5, 6, 7))):
        who = await member(session, library_id)
        for day in days:
            _, [holding] = await book(session, library_id)
            await loan(session, holding, who, date(2026, 10, day))
    tool = _tools()[GET_LOAN_STATS]
    data = tool.input_model.model_validate({**LOAN_ARGS, "period": _range((10, 1), (10, 15))})
    result = await tool.handler(ToolContext(library_a.id, session), data)
    assert result["loans"] == 1
    assert (result["period"]["start"], result["period"]["end"]) == ("2026-10-01", "2026-10-15")


# 최근 기간


def test_recent_days_and_weeks() -> None:
    """[library/collection-analytics] 최근 기간 / 일과 주"""
    assert _days(_recent(30, "day")) == ("2026-10-21", "2026-11-19")
    assert _days(_recent(2, "week")) == ("2026-11-06", "2026-11-19")
    assert _days(_recent(1, "day")) == ("2026-11-19", "2026-11-19")


def test_recent_months() -> None:
    """[library/collection-analytics] 최근 기간 / 달"""
    assert _days(_recent(2, "month")) == ("2026-09-20", "2026-11-19")
    assert _days(_recent(3, "month")) == ("2026-08-20", "2026-11-19")
    assert _days(_recent(12, "month")) == ("2025-11-20", "2026-11-19")


def test_recent_months_from_month_end() -> None:
    """[library/collection-analytics] 최근 기간 / 말일"""
    assert _days(_recent(3, "month"), date(2026, 5, 31)) == ("2026-03-01", "2026-05-31")
    assert _days(_recent(1, "month"), date(2026, 12, 31)) == ("2026-12-01", "2026-12-31")
    assert _days(_recent(1, "month"), date(2026, 1, 15)) == ("2025-12-16", "2026-01-15")


def test_recent_count_bounds() -> None:
    """[library/collection-analytics] 최근 기간 / 벗어난 수"""
    for count in (0, 1001):
        with pytest.raises(ValidationError):
            INPUT.validate_python(_recent(count, "day"))
    for unit in ("day", "week", "month"):
        assert _days(_recent(1000, unit))[1] == "2026-11-19"


# 달 하나


def test_month_not_come_yet() -> None:
    """[library/collection-analytics] 달 하나 / 지나지 않은 달"""
    assert _days(_month(12)) == ("2025-12-01", "2025-12-31")


def test_month_in_progress() -> None:
    """[library/collection-analytics] 달 하나 / 이번 달 숫자"""
    assert _days(_month(11)) == ("2026-11-01", "2026-11-19")


def test_month_of_last_year() -> None:
    """[library/collection-analytics] 달 하나 / 작년의 달"""
    for year in ("last_year", 2025):
        assert _days(_month(9, year)) == ("2025-09-01", "2025-09-30")


def test_future_month() -> None:
    """[library/collection-analytics] 달 하나 / 미래의 달"""
    for year in ("this_year", 2026, 2027):
        with pytest.raises(PeriodError, match="미래"):
            _days(_month(12, year))


# 시작과 끝


def test_range_of_months() -> None:
    """[library/collection-analytics] 시작과 끝 / 달부터 달까지"""
    assert _days(_range((3,), (5,))) == ("2026-03-01", "2026-05-31")


def test_range_of_days() -> None:
    """[library/collection-analytics] 시작과 끝 / 날짜 범위"""
    assert _days(_range((10, 1), (10, 15))) == ("2026-10-01", "2026-10-15")
    assert _days(_range((11, 25), (11, 30))) == ("2025-11-25", "2025-11-30")


def test_range_cut_at_today() -> None:
    """[library/collection-analytics] 시작과 끝 / 끝이 오늘을 넘음"""
    assert _days(_range((9,), (12,))) == ("2026-09-01", "2026-11-19")


def test_range_over_new_year() -> None:
    """[library/collection-analytics] 시작과 끝 / 해를 넘긴 기간"""
    assert _days(_range((11,), (2,)), date(2026, 3, 10)) == ("2025-11-01", "2026-02-28")
    # 끝난 달이 아니어도 시작했으면 해를 넘긴 기간이고 오늘까지로 자른다
    assert _days(_range((11,), (2,)), date(2026, 2, 10)) == ("2025-11-01", "2026-02-10")


def test_range_year_on_start_only() -> None:
    """[library/collection-analytics] 시작과 끝 / 시작에만 연도"""
    expected = ("2025-03-01", "2025-05-31")
    assert _days(_range((3, None, "last_year"), (5,))) == expected


def test_range_reversed() -> None:
    """[library/collection-analytics] 시작과 끝 / 거꾸로 된 순서"""
    for value in (
        _range((5,), (3,)),
        _range((10, 15, "this_year"), (10, 1, "this_year")),
        _range((10, 15), (10, 1)),
    ):
        with pytest.raises(PeriodError, match="거꾸로"):
            _days(value)


def test_range_future_start() -> None:
    """[library/collection-analytics] 시작과 끝 / 미래의 시작"""
    with pytest.raises(PeriodError, match="미래"):
        _days(_range((12, 1, "this_year"), (12, 31, "this_year")))


def test_range_missing_date() -> None:
    """[library/collection-analytics] 시작과 끝 / 없는 날짜"""
    for value in (_range((2, 30), (3, 5)), _range((2, 1), (2, 30))):
        with pytest.raises(PeriodError, match="30일이 없어요"):
            _days(value)
