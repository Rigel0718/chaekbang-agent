"""[library/staff-auth] 로그인 연속 실패 제한, 막힌 동안의 로그인, 실패 기록의 보관 (기록 자체)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.core import clock
from app.core.errors import LimitExceededError
from app.core.login_limit import (
    LOCKED_MESSAGE,
    OPERATOR_LOGIN_LIMITER,
    STAFF_LOGIN_LIMITER,
    LoginLimiter,
)

START = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)


class Clock:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.at = START
        monkeypatch.setattr(clock, "now", lambda: self.at)

    def forward(self, **kwargs: float) -> None:
        self.at += timedelta(**kwargs)


@pytest.fixture
def now(monkeypatch: pytest.MonkeyPatch) -> Clock:
    return Clock(monkeypatch)


def _fail(limiter: LoginLimiter, login_id: str, times: int = 1) -> None:
    for _ in range(times):
        limiter.check(login_id)
        limiter.record_attempt(login_id)


def test_locks_at_fifth_attempt(now: Clock) -> None:
    """[library/staff-auth] 로그인 연속 실패 제한 / 다섯 번째 실패에서 막힘"""
    limiter = LoginLimiter()
    _fail(limiter, "a-admin", 4)
    assert not limiter.is_locked("a-admin")
    _fail(limiter, "a-admin")
    assert limiter.is_locked("a-admin")
    with pytest.raises(LimitExceededError) as error:
        limiter.check("a-admin")
    assert error.value.message == LOCKED_MESSAGE


def test_locked_message_is_polite() -> None:
    """[library/staff-auth] 로그인 연속 실패 제한 (해요체 문구)"""
    assert LOCKED_MESSAGE == "로그인을 여러 번 실패해서 잠시 막았어요. 15분 뒤에 다시 해 주세요."


def test_check_while_locked_does_not_extend(now: Clock) -> None:
    """[library/staff-auth] 막힌 동안의 로그인 (막힘을 늘리지 않음)"""
    limiter = LoginLimiter()
    _fail(limiter, "a-admin", 5)
    now.forward(minutes=10)
    with pytest.raises(LimitExceededError):
        limiter.check("a-admin")
    now.forward(minutes=5)
    limiter.check("a-admin")


def test_window_restarts_after_fifteen_minutes(now: Clock) -> None:
    """[library/staff-auth] 로그인 연속 실패 제한 / 15분이 지난 실패"""
    limiter = LoginLimiter()
    _fail(limiter, "a-admin", 4)
    now.forward(minutes=15)
    _fail(limiter, "a-admin")
    assert not limiter.is_locked("a-admin")
    _fail(limiter, "a-admin", 3)
    assert not limiter.is_locked("a-admin")


def test_count_restarts_after_lock_ends(now: Clock) -> None:
    """[library/staff-auth] 막힌 동안의 로그인 / 막힘이 끝난 뒤의 실패"""
    limiter = LoginLimiter()
    _fail(limiter, "a-admin", 5)
    now.forward(minutes=15)
    _fail(limiter, "a-admin")
    assert not limiter.is_locked("a-admin")


def test_clear_forgets(now: Clock) -> None:
    """[library/staff-auth] 막힌 동안의 로그인 / 성공하면 기록을 지움"""
    limiter = LoginLimiter()
    _fail(limiter, "a-admin", 4)
    limiter.clear("a-admin")
    _fail(limiter, "a-admin", 4)
    assert not limiter.is_locked("a-admin")


def test_each_login_id_counts_alone(now: Clock) -> None:
    """[library/staff-auth] 로그인 연속 실패 제한 / 아이디마다 따로 셈"""
    limiter = LoginLimiter()
    _fail(limiter, "a-admin", 4)
    _fail(limiter, "a-kiosk", 4)
    assert not limiter.is_locked("a-admin")
    assert not limiter.is_locked("a-kiosk")


def test_staff_and_operator_records_are_separate(now: Clock) -> None:
    """[library/staff-auth] 실패 기록의 보관 (직원·운영자 기록은 섞이지 않음)"""
    assert STAFF_LOGIN_LIMITER is not OPERATOR_LOGIN_LIMITER
    _fail(STAFF_LOGIN_LIMITER, "ops", 5)
    assert STAFF_LOGIN_LIMITER.is_locked("ops")
    assert not OPERATOR_LOGIN_LIMITER.is_locked("ops")
    assert len(OPERATOR_LOGIN_LIMITER) == 0


def test_expired_records_are_dropped(now: Clock) -> None:
    """[library/staff-auth] 실패 기록의 보관 / 기한이 지난 기록"""
    limiter = LoginLimiter()
    for i in range(20):
        _fail(limiter, f"user-{i}")
    _fail(limiter, "locked", 5)
    now.forward(minutes=15)
    _fail(limiter, "last")
    assert len(limiter) == 1
    assert limiter.ids() == ["last"]


def test_oldest_record_is_dropped_over_cap(now: Clock) -> None:
    """[library/staff-auth] 실패 기록의 보관 / 기록 수 상한"""
    limiter = LoginLimiter(max_entries=3)
    for login_id in ["first", "second", "third", "fourth"]:
        _fail(limiter, login_id)
        now.forward(seconds=1)
    assert len(limiter) == 3
    assert limiter.ids() == ["second", "third", "fourth"]
