"""[library/staff-auth] 로그인과 토큰, 토큰 검증과 로그아웃."""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.login_limit import STAFF_LOGIN_LIMITER
from tests.conftest import Tenant, make_client
from tests.helpers import TEST_PASSWORD, add_staff_session

DEACTIVATE_KIOSK = text("UPDATE staff_users SET is_active = false WHERE login_id = 'a-kiosk'")


async def _login(client: AsyncClient, login_id: str, password: str = TEST_PASSWORD):
    return await client.post("/auth/login", json={"login_id": login_id, "password": password})


async def test_login(client: AsyncClient, library_a: Tenant) -> None:
    """[library/staff-auth] 로그인과 토큰 / 정상 로그인"""
    before = clock.now()
    res = await _login(client, "a-admin")
    assert res.status_code == 200
    body = res.json()
    assert body["token"]
    assert body["role"] == "admin"
    # 관리자 토큰은 설정의 12시간 뒤 만료
    expires = datetime.fromisoformat(body["expires_at"])
    assert before + timedelta(hours=11) < expires < before + timedelta(hours=13)

    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {body['token']}"})
    assert me.status_code == 200


async def test_kiosk_token_lasts_longer(client: AsyncClient, library_a: Tenant) -> None:
    """[library/staff-auth] 로그인과 토큰 (토큰 만료 시간은 역할마다 다름)"""
    before = clock.now()
    body = (await _login(client, "a-kiosk")).json()
    assert body["role"] == "kiosk"
    assert datetime.fromisoformat(body["expires_at"]) > before + timedelta(days=29)


async def test_wrong_password_and_unknown_id(client: AsyncClient, library_a: Tenant) -> None:
    """[library/staff-auth] 로그인과 토큰 / 틀린 비밀번호와 없는 아이디"""
    wrong = await _login(client, "a-admin", "wrong-password")
    unknown = await _login(client, "nobody")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


async def test_inactive_account_login(
    client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/staff-auth] 로그인과 토큰 / 사용 중지된 계정"""
    await session.execute(DEACTIVATE_KIOSK)
    res = await _login(client, "a-kiosk")
    assert res.status_code == 401
    assert res.json() == (await _login(client, "nobody")).json()


async def test_me(admin_client: AsyncClient) -> None:
    """[library/staff-auth] 로그인과 토큰 / 내 정보 조회"""
    res = await admin_client.get("/auth/me")
    assert res.status_code == 200
    body = res.json()
    assert (body["login_id"], body["role"], body["library_name"]) == (
        "a-admin",
        "admin",
        "A 작은도서관",
    )


async def test_no_token(client: AsyncClient) -> None:
    """[library/staff-auth] 토큰 검증과 로그아웃 / 토큰 없이 호출 (모르는 토큰 포함)"""
    assert (await client.get("/auth/me")).status_code == 401
    res = await client.get("/auth/me", headers={"Authorization": "Bearer not-a-real-token"})
    assert res.status_code == 401


async def test_expired_token(_app, session: AsyncSession, library_a: Tenant) -> None:
    """[library/staff-auth] 토큰 검증과 로그아웃 / 만료된 토큰"""
    token = await add_staff_session(session, library_a.admin, expires_in=timedelta(seconds=-1))
    async with make_client(token) as c:
        assert (await c.get("/auth/me")).status_code == 401


async def test_logout(admin_client: AsyncClient) -> None:
    """[library/staff-auth] 토큰 검증과 로그아웃 / 로그아웃한 토큰"""
    assert (await admin_client.post("/auth/logout")).status_code == 204
    assert (await admin_client.get("/auth/me")).status_code == 401


async def test_logout_only_ends_that_token(
    _app, admin_client: AsyncClient, library_a: Tenant, session: AsyncSession
) -> None:
    """[library/staff-auth] 토큰 검증과 로그아웃 (다른 세션은 유지)"""
    other = await add_staff_session(session, library_a.admin)
    await admin_client.post("/auth/logout")
    async with make_client(other) as c:
        assert (await c.get("/auth/me")).status_code == 200


async def test_token_after_deactivation(kiosk_client: AsyncClient, session: AsyncSession) -> None:
    """[library/staff-auth] 토큰 검증과 로그아웃 / 사용 중지 후 기존 토큰 (DB에서 사용 중지)"""
    assert (await kiosk_client.get("/auth/me")).status_code == 200
    await session.execute(DEACTIVATE_KIOSK)
    assert (await kiosk_client.get("/auth/me")).status_code == 401


# ---- 로그인 연속 실패 제한 ----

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


async def _codes(client: AsyncClient, login_id: str, times: int, password: str = "wrong-pass-1"):
    return [(await _login(client, login_id, password)).status_code for _ in range(times)]


async def _session_count(session: AsyncSession) -> int:
    return await session.scalar(text("SELECT count(*) FROM staff_sessions"))


async def test_login_locks_at_fifth_failure(
    client: AsyncClient, library_a: Tenant, now: _Clock
) -> None:
    """[library/staff-auth] 로그인 연속 실패 제한 / 다섯 번째 실패에서 막힘"""
    assert await _codes(client, "a-admin", 4) == [401] * 4
    res = await _login(client, "a-admin", "wrong-pass-1")
    assert res.status_code == 429
    assert res.json()["detail"] == LOCKED


async def test_unknown_id_locks_the_same(
    client: AsyncClient, library_a: Tenant, now: _Clock
) -> None:
    """[library/staff-auth] 로그인 연속 실패 제한 / 없는 아이디도 같음"""
    known = [await _login(client, "a-admin", "wrong-pass-1") for _ in range(5)]
    unknown = [await _login(client, "nobody", "wrong-pass-1") for _ in range(5)]
    assert [r.status_code for r in unknown] == [r.status_code for r in known] == [401] * 4 + [429]
    assert [r.json() for r in unknown] == [r.json() for r in known]


async def test_inactive_account_failures_lock(
    client: AsyncClient, session: AsyncSession, library_a: Tenant, now: _Clock
) -> None:
    """[library/staff-auth] 로그인 연속 실패 제한 / 사용 중지된 계정의 실패"""
    await session.execute(DEACTIVATE_KIOSK)
    assert await _codes(client, "a-kiosk", 5, TEST_PASSWORD) == [401] * 4 + [429]


async def test_failures_older_than_window_restart(
    client: AsyncClient, library_a: Tenant, now: _Clock
) -> None:
    """[library/staff-auth] 로그인 연속 실패 제한 / 15분이 지난 실패"""
    await _codes(client, "a-admin", 4)
    now.forward(minutes=15)
    assert await _codes(client, "a-admin", 1) == [401]


async def test_failures_count_per_login_id(
    client: AsyncClient, library_a: Tenant, now: _Clock
) -> None:
    """[library/staff-auth] 로그인 연속 실패 제한 / 아이디마다 따로 셈"""
    assert await _codes(client, "a-admin", 4) == [401] * 4
    assert await _codes(client, "a-kiosk", 4) == [401] * 4
    assert (await _login(client, "a-admin")).status_code == 200
    assert (await _login(client, "a-kiosk")).status_code == 200


async def test_locked_rejects_right_password(
    client: AsyncClient, session: AsyncSession, library_a: Tenant, now: _Clock
) -> None:
    """[library/staff-auth] 막힌 동안의 로그인 / 막힌 동안 맞는 비밀번호"""
    await _codes(client, "a-admin", 5)
    before = await _session_count(session)
    res = await _login(client, "a-admin")
    assert res.status_code == 429
    assert res.json()["detail"] == LOCKED
    assert await _session_count(session) == before


async def test_login_after_lock_ends(client: AsyncClient, library_a: Tenant, now: _Clock) -> None:
    """[library/staff-auth] 막힌 동안의 로그인 / 막힘이 끝난 뒤"""
    await _codes(client, "a-admin", 5)
    now.forward(minutes=14)
    assert (await _login(client, "a-admin")).status_code == 429
    now.forward(minutes=1)
    assert (await _login(client, "a-admin")).status_code == 200


async def test_failure_after_lock_ends(client: AsyncClient, library_a: Tenant, now: _Clock) -> None:
    """[library/staff-auth] 막힌 동안의 로그인 / 막힘이 끝난 뒤의 실패"""
    await _codes(client, "a-admin", 5)
    now.forward(minutes=15)
    assert await _codes(client, "a-admin", 1) == [401]


async def test_success_clears_failures(client: AsyncClient, library_a: Tenant, now: _Clock) -> None:
    """[library/staff-auth] 막힌 동안의 로그인 / 성공하면 기록을 지움"""
    await _codes(client, "a-admin", 4)
    assert (await _login(client, "a-admin")).status_code == 200
    assert await _codes(client, "a-admin", 4) == [401] * 4


async def test_existing_token_survives_lock(
    client: AsyncClient, library_a: Tenant, now: _Clock
) -> None:
    """[library/staff-auth] 막힌 동안의 로그인 / 이미 받은 토큰"""
    token = (await _login(client, "a-admin")).json()["token"]
    await _codes(client, "a-admin", 5)
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200


async def test_failures_are_not_written_to_db(
    client: AsyncClient, session: AsyncSession, library_a: Tenant, now: _Clock
) -> None:
    """[library/staff-auth] 실패 기록의 보관 / DB에 쓰지 않음"""
    tables = (
        await session.scalars(
            text(
                "SELECT quote_ident(table_name) FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
            )
        )
    ).all()

    async def counts() -> dict[str, int]:
        return {t: await session.scalar(text(f"SELECT count(*) FROM {t}")) for t in tables}

    before = await counts()
    assert await _codes(client, "a-admin", 5) == [401] * 4 + [429]
    assert await counts() == before


async def test_login_id_too_long(client: AsyncClient, library_a: Tenant) -> None:
    """[library/staff-auth] 로그인과 토큰 / 너무 긴 로그인 아이디"""
    res = await _login(client, "a" * 101)
    assert res.status_code == 422
    assert len(STAFF_LOGIN_LIMITER) == 0
