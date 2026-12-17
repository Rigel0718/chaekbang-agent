"""[platform/operator-auth] 운영자 계정, 로그인과 토큰, 토큰 검증과 로그아웃."""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.main import app
from tests.conftest import Tenant, make_client
from tests.helpers import TEST_PASSWORD
from tests.operator.helpers import add_operator, add_operator_session

# 운영자 API의 GET 경로. 직원 토큰이 401인지 함께 본다.
OPERATOR_GET_PATHS = [
    "/operator/auth/me",
    "/operator/libraries",
    "/operator/catalog",
    "/operator/agents",
]


async def _login(client: AsyncClient, login_id: str = "ops", password: str = TEST_PASSWORD):
    return await client.post(
        "/operator/auth/login", json={"login_id": login_id, "password": password}
    )


async def test_password_not_stored(session: AsyncSession) -> None:
    """[platform/operator-auth] 운영자 계정 / 비밀번호 원문 미저장"""
    await add_operator(session, "ops", "operator-pass-1")
    rows = (await session.execute(text("SELECT * FROM operator_users"))).mappings().all()
    assert rows
    assert all("operator-pass-1" not in str(value) for row in rows for value in row.values())


async def test_operator_cannot_login_as_staff(client: AsyncClient, session: AsyncSession) -> None:
    """[platform/operator-auth] 운영자 계정 / 운영자 계정으로 직원 로그인"""
    await add_operator(session, "ops")
    res = await client.post("/auth/login", json={"login_id": "ops", "password": TEST_PASSWORD})
    assert res.status_code == 401


async def test_staff_cannot_login_as_operator(client: AsyncClient, library_a: Tenant) -> None:
    """[platform/operator-auth] 운영자 계정 / 직원 계정으로 운영자 로그인"""
    res = await _login(client, "a-admin")
    assert res.status_code == 401


async def test_login(client: AsyncClient, session: AsyncSession) -> None:
    """[platform/operator-auth] 로그인과 토큰 / 정상 로그인"""
    await add_operator(session, "ops")
    before = clock.now()
    res = await _login(client)
    assert res.status_code == 200
    body = res.json()
    assert body["token"]
    expires = datetime.fromisoformat(body["expires_at"])
    assert before + timedelta(hours=11) < expires < before + timedelta(hours=13)
    stored = (await session.execute(text("SELECT * FROM operator_sessions"))).mappings().all()
    assert len(stored) == 1
    assert all(body["token"] not in str(value) for value in stored[0].values())


async def test_login_failures_look_the_same(client: AsyncClient, session: AsyncSession) -> None:
    """[platform/operator-auth] 로그인과 토큰 / 실패 사유를 나누지 않음"""
    await add_operator(session, "ops")
    await add_operator(session, "stopped", is_active=False)
    unknown = await _login(client, "nobody")
    wrong = await _login(client, "ops", "wrong-password")
    inactive = await _login(client, "stopped")
    assert unknown.status_code == wrong.status_code == inactive.status_code == 401
    assert unknown.json() == wrong.json() == inactive.json()


async def test_me(_app: None, session: AsyncSession) -> None:
    """[platform/operator-auth] 운영자 토큰 검증과 로그아웃 / 내 정보"""
    operator = await add_operator(session, "ops")
    token = await add_operator_session(session, operator)
    async with make_client(token) as operator_client:
        res = await operator_client.get("/operator/auth/me")
    assert res.status_code == 200
    assert res.json() == {"login_id": "ops"}


async def test_no_or_unknown_token(client: AsyncClient) -> None:
    """[platform/operator-auth] 운영자 토큰 검증과 로그아웃 / 토큰 없이 호출"""
    assert (await client.get("/operator/auth/me")).status_code == 401
    res = await client.get("/operator/auth/me", headers={"Authorization": "Bearer not-real"})
    assert res.status_code == 401


async def test_logged_out_token(_app: None, client: AsyncClient, session: AsyncSession) -> None:
    """[platform/operator-auth] 운영자 토큰 검증과 로그아웃 / 로그아웃한 토큰"""
    await add_operator(session, "ops")
    token = (await _login(client)).json()["token"]
    async with make_client(token) as operator_client:
        assert (await operator_client.post("/operator/auth/logout")).status_code == 204
        assert (await operator_client.get("/operator/auth/me")).status_code == 401


async def test_expired_token(_app: None, client: AsyncClient, session: AsyncSession) -> None:
    """[platform/operator-auth] 운영자 토큰 검증과 로그아웃 / 만료된 토큰"""
    await add_operator(session, "ops")
    token = (await _login(client)).json()["token"]
    await session.execute(
        text("UPDATE operator_sessions SET expires_at = :past"),
        {"past": clock.now() - timedelta(seconds=1)},
    )
    async with make_client(token) as operator_client:
        assert (await operator_client.get("/operator/auth/me")).status_code == 401


async def test_deactivated_account_token(
    _app: None, client: AsyncClient, session: AsyncSession
) -> None:
    """[platform/operator-auth] 운영자 토큰 검증과 로그아웃 / 사용 중지된 계정의 토큰"""
    await add_operator(session, "ops")
    token = (await _login(client)).json()["token"]
    await session.execute(text("UPDATE operator_users SET is_active = false"))
    async with make_client(token) as operator_client:
        assert (await operator_client.get("/operator/auth/me")).status_code == 401


async def test_staff_tokens_rejected_by_operator_api(_app: None, library_a: Tenant) -> None:
    """[platform/operator-auth] 운영자 토큰 검증과 로그아웃 / 직원 토큰으로 운영자 API"""
    for token in (library_a.admin_token, library_a.kiosk_token):
        async with make_client(token) as staff_client:
            for path in OPERATOR_GET_PATHS:
                assert (await staff_client.get(path)).status_code == 401, path
            assert (await staff_client.post("/operator/auth/logout")).status_code == 401


async def test_operator_token_rejected_by_library_api(
    _app: None, session: AsyncSession, library_a: Tenant
) -> None:
    """[platform/operator-auth] 운영자 토큰 검증과 로그아웃 / 운영자 토큰으로 기관 API"""
    operator = await add_operator(session, "ops")
    token = await add_operator_session(session, operator)
    async with make_client(token) as operator_client:
        assert (await operator_client.get("/library")).status_code == 401
        assert (await operator_client.get("/holdings")).status_code == 401
        assert (await operator_client.get("/auth/me")).status_code == 401


def test_no_operator_account_management_api() -> None:
    """[platform/operator-auth] 운영자 계정 만들기 스크립트 / 만드는 API 없음"""
    methods = {
        (method, path)
        for path, item in app.openapi()["paths"].items()
        if path.startswith("/operator")
        for method in item
    }
    writes = {pair for pair in methods if pair[0] != "get"}
    assert writes == {
        ("post", "/operator/auth/login"),
        ("post", "/operator/auth/logout"),
        ("post", "/operator/popular-books/refresh"),
    }
    assert not any("account" in path or "user" in path for _, path in methods)


# ---- 운영자 로그인 연속 실패 제한 ----

LOCKED = "로그인을 여러 번 실패해서 잠시 막았어요. 15분 뒤에 다시 해 주세요."
START = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)


class _Clock:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.at = START
        monkeypatch.setattr(clock, "now", lambda: self.at)

    def forward(self, **kwargs: float) -> None:
        self.at += timedelta(**kwargs)


@pytest.fixture
def now(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    return _Clock(monkeypatch)


async def _wrong(client: AsyncClient, times: int, login_id: str = "ops") -> list[int]:
    return [(await _login(client, login_id, "wrong-pass-1")).status_code for _ in range(times)]


async def test_operator_login_locks_at_fifth_failure(
    client: AsyncClient, session: AsyncSession, now: _Clock
) -> None:
    """[platform/operator-auth] 운영자 로그인 연속 실패 제한 / 다섯 번째 실패에서 막힘"""
    await add_operator(session, "ops")
    assert await _wrong(client, 4) == [401] * 4
    res = await _login(client, "ops", "wrong-pass-1")
    assert res.status_code == 429
    assert res.json()["detail"] == LOCKED


async def test_operator_locked_rejects_right_password(
    client: AsyncClient, session: AsyncSession, now: _Clock
) -> None:
    """[platform/operator-auth] 운영자 로그인 연속 실패 제한 / 막힌 동안 맞는 비밀번호"""
    await add_operator(session, "ops")
    await _wrong(client, 5)
    count = text("SELECT count(*) FROM operator_sessions")
    before = await session.scalar(count)
    assert (await _login(client)).status_code == 429
    assert await session.scalar(count) == before


async def test_operator_login_after_lock_ends(
    client: AsyncClient, session: AsyncSession, now: _Clock
) -> None:
    """[platform/operator-auth] 운영자 로그인 연속 실패 제한 / 막힘이 끝난 뒤"""
    await add_operator(session, "ops")
    await _wrong(client, 5)
    now.forward(minutes=15)
    assert (await _login(client)).status_code == 200


async def test_operator_and_staff_count_apart(
    client: AsyncClient, session: AsyncSession, now: _Clock
) -> None:
    """[platform/operator-auth] 운영자 로그인 연속 실패 제한 / 직원 로그인과 따로 셈"""
    await add_operator(session, "ops")
    staff = [
        (await client.post("/auth/login", json={"login_id": "ops", "password": "x"})).status_code
        for _ in range(5)
    ]
    assert staff == [401] * 4 + [429]
    assert (await _login(client)).status_code == 200


async def test_operator_login_id_too_long(client: AsyncClient) -> None:
    """[platform/operator-auth] 운영자 로그인과 토큰 / 너무 긴 로그인 아이디"""
    assert (await _login(client, "a" * 101)).status_code == 422
