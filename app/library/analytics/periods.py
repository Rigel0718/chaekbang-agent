"""기간. 이용자가 말한 기간을 옮긴 입력을 날짜로 바꾼다.

LLM은 오늘이 며칠인지 모른다(프롬프트에 날짜를 넣지 않는다). 그래서 "지난달"이나 "작년"을 날짜로
바꾸는 일을 맡기지 않고, 말한 그대로를 값으로 받아 코드가 계산한다. 기간은 양 끝을 포함하고,
끝일은 오늘을 넘지 않는다.

- 분석(`resolve_period`): `PeriodInput`의 네 모양(달력 기간, 최근 기간, 달 하나, 시작과 끝).
- 구매 후보(`resolve_preset`): `PeriodPreset` 일곱 개. REST 계약이라 분석의 입력과 따로 둔다.
"""

import calendar
from datetime import date, timedelta
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.errors import InvalidRequestError


class PeriodPreset(StrEnum):
    """구매 후보의 기간. 분석 tool은 받지 않는다."""

    THIS_MONTH = "this_month"
    LAST_MONTH = "last_month"
    LAST_30_DAYS = "last_30_days"
    LAST_90_DAYS = "last_90_days"
    THIS_YEAR = "this_year"
    LAST_YEAR = "last_year"
    LAST_365_DAYS = "last_365_days"


class PeriodError(InvalidRequestError):
    """기간 입력이 규칙에 맞지 않는다. tool에서는 LLM에 오류로 돌아간다."""


class Period(BaseModel):
    start: date
    end: date
    label: str  # 코드가 만든 한국어 표기. 답에 그대로 쓴다
    in_progress: bool  # 끝일이 오늘이면 아직 진행 중인 기간


# --- 분석의 기간 입력 ---


class CalendarName(StrEnum):
    THIS_MONTH = "this_month"
    LAST_MONTH = "last_month"
    THIS_YEAR = "this_year"
    LAST_YEAR = "last_year"


class RecentUnit(StrEnum):
    DAY = "day"
    WEEK = "week"
    MONTH = "month"


class SpokenYear(StrEnum):
    THIS_YEAR = "this_year"
    LAST_YEAR = "last_year"


RECENT_MAX = 1000
MonthNumber = Annotated[int, Field(ge=1, le=12)]
YearNumber = Annotated[int, Field(ge=2000, le=2100)]
YEAR_DESCRIPTION = (
    "담당자가 말한 연도 그대로. 말하지 않았으면 null, 올해 this_year, 작년 last_year, "
    "'2025년'처럼 말했으면 그 숫자"
)
Year = Annotated[YearNumber | SpokenYear | None, Field(description=YEAR_DESCRIPTION)]


class _Input(BaseModel):
    """LLM의 strict 스키마에 맞게 기본값을 두지 않고 정하지 않은 값을 받지 않는다."""

    model_config = ConfigDict(extra="forbid")


class CalendarPeriod(_Input):
    """이번 달, 지난달, 올해, 작년."""

    kind: Literal["calendar"]
    name: CalendarName


class RecentPeriod(_Input):
    """최근 N일·N주·N달. 1년은 12달이다."""

    kind: Literal["recent"]
    count: int = Field(ge=1, le=RECENT_MAX)
    unit: RecentUnit


class MonthPeriod(_Input):
    """달 하나("9월", "작년 9월")."""

    kind: Literal["month"]
    month: MonthNumber
    year: Year


class PeriodPoint(_Input):
    year: Year
    month: MonthNumber
    day: Annotated[int, Field(ge=1, le=31)] | None = Field(
        description="일. 달만 말했으면 null(시작은 1일, 끝은 말일)"
    )


class RangePeriod(_Input):
    """시작과 끝("3월부터 5월까지", "10월 1일부터 15일까지")."""

    kind: Literal["range"]
    start: PeriodPoint
    end: PeriodPoint


def _any_of(schema: dict[str, Any]) -> None:
    """LLM의 strict 스키마는 `oneOf`와 `discriminator`를 받지 않는다. 검증은 `kind`로 나눈다."""
    schema["anyOf"] = schema.pop("oneOf")
    schema.pop("discriminator", None)


PeriodInput = Annotated[
    CalendarPeriod | RecentPeriod | MonthPeriod | RangePeriod,
    Field(discriminator="kind", json_schema_extra=_any_of),
]


# --- 날짜 계산 ---


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _last_days(today: date, days: int) -> tuple[date, date]:
    return today - timedelta(days=days - 1), today


def _last_months(today: date, months: int) -> tuple[date, date]:
    """N달 앞의 같은 날(없으면 그달 말일) 다음 날부터 오늘까지. 달력으로 꼭 N달이다."""
    year, month = divmod(today.year * 12 + today.month - 1 - months, 12)
    end = _month_end(year, month + 1)
    return end.replace(day=min(today.day, end.day)) + timedelta(days=1), today


def _calendar_range(name: str, today: date) -> tuple[date, date]:
    match CalendarName(name):
        case CalendarName.THIS_MONTH:
            return today.replace(day=1), today
        case CalendarName.LAST_MONTH:
            last = today.replace(day=1) - timedelta(days=1)
            return last.replace(day=1), last
        case CalendarName.THIS_YEAR:
            return date(today.year, 1, 1), today
        case CalendarName.LAST_YEAR:
            return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)


def _recent_range(recent: RecentPeriod, today: date) -> tuple[date, date]:
    match recent.unit:
        case RecentUnit.DAY:
            return _last_days(today, recent.count)
        case RecentUnit.WEEK:
            return _last_days(today, recent.count * 7)
        case RecentUnit.MONTH:
            return _last_months(today, recent.count)


def _year(year: int | SpokenYear | None, today: date) -> int | None:
    match year:
        case SpokenYear.THIS_YEAR:
            return today.year
        case SpokenYear.LAST_YEAR:
            return today.year - 1
        case _:
            return year


def _date(year: int, month: int, day: int) -> date:
    try:
        return date(year, month, day)
    except ValueError as exc:
        raise PeriodError(f"{year}년 {month}월에는 {day}일이 없어요") from exc


def _latest_year(month: int, day: int, today: date) -> int:
    """연도를 말하지 않은 날: 미래가 아닌 가장 최근의 해."""
    return today.year if (month, day) <= (today.month, today.day) else today.year - 1


def _month_range(month: MonthPeriod, today: date) -> tuple[date, date]:
    year = _year(month.year, today) or _latest_year(month.month, 1, today)
    return date(year, month.month, 1), _month_end(year, month.month)


def _end_date(point: PeriodPoint, year: int) -> date:
    if point.day is None:
        return _month_end(year, point.month)
    return _date(year, point.month, point.day)


def _range(period: RangePeriod, today: date) -> tuple[date, date]:
    first, last = period.start, period.end
    first_day = first.day or 1
    start_year = _year(first.year, today) or _latest_year(first.month, first_day, today)
    start = _date(start_year, first.month, first_day)
    end_year = _year(last.year, today)
    if end_year is not None:
        return start, _end_date(last, end_year)
    end = _end_date(last, start.year)
    if end < start:
        # 해를 넘긴 기간("11월부터 2월까지"). 다음 해의 그때가 아직 오지 않았으면 거꾸로 말한 것으로
        # 본다. 오늘까지로 자르면 거꾸로 된 기간이 조용히 긴 기간의 답이 된다
        next_year = _end_date(last, start.year + 1)
        if _date(next_year.year, last.month, last.day or 1) <= today:
            return start, next_year
    return start, end


def _label(start: date, end: date) -> str:
    if start.year == end.year and start.month == end.month:
        if start.day == end.day:
            return f"{start.year}년 {start.month}월 {start.day}일"
        return f"{start.year}년 {start.month}월 {start.day}일~{end.day}일"
    if start.year == end.year:
        return f"{start.year}년 {start.month}월 {start.day}일~{end.month}월 {end.day}일"
    return f"{start.year}년 {start.month}월 {start.day}일~{end.year}년 {end.month}월 {end.day}일"


def _period(start: date, end: date, today: date) -> Period:
    if start > today:
        raise PeriodError("시작이 미래예요. 오늘까지의 기간만 볼 수 있어요")
    if end < start:
        raise PeriodError(
            "시작과 끝의 순서가 거꾸로예요. 해를 넘기는 기간이면 시작과 끝에 연도를 함께 주세요"
        )
    end = min(end, today)
    return Period(start=start, end=end, label=_label(start, end), in_progress=end == today)


def resolve_period(period: PeriodInput, today: date) -> Period:
    """분석의 기간 입력을 날짜로 바꾼다."""
    match period:
        case CalendarPeriod():
            start, end = _calendar_range(period.name, today)
        case RecentPeriod():
            start, end = _recent_range(period, today)
        case MonthPeriod():
            start, end = _month_range(period, today)
        case RangePeriod():
            start, end = _range(period, today)
    return _period(start, end, today)


_PRESET_DAYS = {
    PeriodPreset.LAST_30_DAYS: 30,
    PeriodPreset.LAST_90_DAYS: 90,
    PeriodPreset.LAST_365_DAYS: 365,
}


def resolve_preset(preset: PeriodPreset, today: date) -> Period:
    """구매 후보의 프리셋을 날짜로 바꾼다."""
    days = _PRESET_DAYS.get(preset)
    start, end = _last_days(today, days) if days else _calendar_range(preset.value, today)
    return _period(start, end, today)
