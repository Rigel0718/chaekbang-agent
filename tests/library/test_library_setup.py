"""platform/library-setup 스펙 테스트: 기관 만들기 service와 운영자 스크립트."""

import argparse
import asyncio
from collections.abc import AsyncIterator
from datetime import time

import pytest
from alembic import command
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.errors import ConflictError
from app.core.migrations import alembic_config
from app.library.models.library import LoanMode
from app.library.services.setup import create_library
from scripts import create_library as script
from tests.conftest import Tenant, make_client
from tests.helpers import add_library, add_staff

HOURS_OF = (
    "SELECT weekday, opens_at, closes_at FROM library_opening_hours"
    " WHERE library_id = :lib ORDER BY id"
)
ADMIN_PASSWORD = "admin-pass-1234"
KIOSK_PASSWORD = "kiosk-pass-5678"


async def _create(session: AsyncSession, **overrides) -> object:
    values = {
        "name": "데모 작은도서관",
        "loan_mode": LoanMode.EXTERNAL,
        "prefix": "demo",
        "admin_password": ADMIN_PASSWORD,
        "kiosk_password": KIOSK_PASSWORD,
    }
    values.update(overrides)
    return await create_library(session, **values)


async def _counts(session: AsyncSession) -> tuple[int, ...]:
    tables = ("libraries", "staff_users", "library_guides", "library_opening_hours")
    return tuple([await session.scalar(text(f"SELECT count(*) FROM {table}")) for table in tables])


async def _login(client: AsyncClient, login_id: str, password: str) -> dict:
    response = await client.post("/auth/login", json={"login_id": login_id, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


async def test_create_external_library(session: AsyncSession, client: AsyncClient) -> None:
    """[platform/library-setup] 기관 만들기 / 새 외부 대출 기관"""
    created = await _create(session)
    assert (created.admin_login_id, created.kiosk_login_id) == ("demo-admin", "demo-kiosk")
    library = (
        (
            await session.execute(
                text("SELECT * FROM libraries WHERE id = :id"), {"id": created.library_id}
            )
        )
        .mappings()
        .one()
    )
    assert library["name"] == "데모 작은도서관"
    assert library["type"] == "small_library"
    assert library["loan_mode"] == "external"
    assert library["default_loan_days"] == 14

    for login_id, password, role in (
        ("demo-admin", ADMIN_PASSWORD, "admin"),
        ("demo-kiosk", KIOSK_PASSWORD, "kiosk"),
    ):
        login = await _login(client, login_id, password)
        assert login["role"] == role
        async with make_client(login["token"]) as staff_client:
            me = await staff_client.get("/library")
        assert me.status_code == 200
        assert me.json()["id"] == created.library_id


async def test_create_internal_library_with_loan_days(session: AsyncSession) -> None:
    """[platform/library-setup] 기관 만들기 / 대출 기간"""
    created = await _create(session, loan_mode=LoanMode.INTERNAL, loan_days=21)
    mode, days = (
        await session.execute(
            text("SELECT loan_mode, default_loan_days FROM libraries WHERE id = :id"),
            {"id": created.library_id},
        )
    ).one()
    assert (mode, days) == ("internal", 21)


async def test_initial_guide(session: AsyncSession, client: AsyncClient) -> None:
    """[platform/library-setup] 운영 시간 처음 값 / 처음 안내"""
    await _create(session)
    token = (await _login(client, "demo-admin", ADMIN_PASSWORD))["token"]
    async with make_client(token) as admin:
        response = await admin.get("/library/guide")
    assert response.status_code == 200
    guide = response.json()
    assert guide["registered"] is True
    assert guide["closed_on_public_holidays"] is True
    assert guide["contact_phone"] is None
    assert guide["loan_limit"] is None
    assert guide["entries"] == []
    spans = {day["weekday"]: day["spans"] for day in guide["weekly_hours"]}
    for weekday in range(1, 6):  # 화–토
        assert spans[weekday] == [{"opens_at": "10:00:00", "closes_at": "18:00:00"}]
    assert spans[0] == [] and spans[6] == []  # 월·일 정기 휴관
    closures = await session.scalar(text("SELECT count(*) FROM library_closures"))
    assert closures == 0


async def test_other_library_guide_untouched(session: AsyncSession, library_a: Tenant) -> None:
    """[platform/library-setup] 운영 시간 처음 값 / 다른 기관에는 안 생긴다"""
    await session.execute(
        text(
            "INSERT INTO library_opening_hours (library_id, weekday, opens_at, closes_at)"
            " VALUES (:lib, 0, :a, :b)"
        ),
        {"lib": library_a.id, "a": time(9), "b": time(12)},
    )
    before = (
        await session.execute(
            text(HOURS_OF),
            {"lib": library_a.id},
        )
    ).all()
    created = await _create(session)
    after = (
        await session.execute(
            text(HOURS_OF),
            {"lib": library_a.id},
        )
    ).all()
    assert after == before
    guides = await session.scalar(
        text("SELECT count(*) FROM library_guides WHERE library_id = :lib"), {"lib": library_a.id}
    )
    assert guides == 0
    new_rows = await session.scalar(
        text("SELECT count(*) FROM library_opening_hours WHERE library_id = :lib"),
        {"lib": created.library_id},
    )
    assert new_rows == 5


async def test_duplicate_name_writes_nothing(session: AsyncSession) -> None:
    """[platform/library-setup] 겹침과 전제 조건 / 이름이 겹친다"""
    await add_library(session, name="데모 작은도서관")
    before = await _counts(session)
    with pytest.raises(ConflictError):
        await _create(session)
    assert await _counts(session) == before


async def test_duplicate_login_id_writes_nothing(session: AsyncSession) -> None:
    """[platform/library-setup] 겹침과 전제 조건 / 로그인 아이디가 겹친다"""
    other = await add_library(session, name="햇살 작은도서관")
    await add_staff(session, other["id"], "sunny-admin")
    before = await _counts(session)
    with pytest.raises(ConflictError, match="sunny-admin"):
        await _create(session, name="새 작은도서관", prefix="sunny")
    assert await _counts(session) == before


# --- 운영자 스크립트 (임시 DB. 스크립트가 커밋하므로 테스트 트랜잭션 밖이다) ---

SETUP_DB = "chaekbang_setup_test"
EMPTY_DB = "chaekbang_setup_empty_test"


async def _recreate(admin_url: str, name: str) -> str:
    admin = create_async_engine(admin_url, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
        await conn.execute(text(f"CREATE DATABASE {name}"))
    await admin.dispose()
    return make_url(admin_url).set(database=name).render_as_string(hide_password=False)


async def _drop(admin_url: str, name: str) -> None:
    admin = create_async_engine(admin_url, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
    await admin.dispose()


@pytest.fixture(scope="module")
async def setup_db_url(migrated_db: str) -> AsyncIterator[str]:
    """마이그레이션을 적용한 임시 DB. 테스트마다 다른 이름·접두어를 쓰고 모듈이 끝나면 지운다."""
    url = await _recreate(migrated_db, SETUP_DB)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    try:
        yield url
    finally:
        await _drop(migrated_db, SETUP_DB)


async def _db_counts(url: str) -> tuple[int, ...]:
    engine = create_async_engine(url, poolclass=NullPool)
    async with engine.connect() as conn:
        counts = tuple(
            [
                await conn.scalar(text(f"SELECT count(*) FROM {table}"))
                for table in ("libraries", "staff_users", "library_guides")
            ]
        )
    await engine.dispose()
    return counts


def _args(name: str, prefix: str, loan_mode: str = "external") -> argparse.Namespace:
    return script.parse_args(["--name", name, "--loan-mode", loan_mode, "--prefix", prefix])


def _prompt(*answers: str) -> script.Prompt:
    it = iter(answers)
    return lambda _label: next(it)


async def test_script_short_password(setup_db_url: str, capsys: pytest.CaptureFixture) -> None:
    """[platform/library-setup] 비밀번호는 실행할 때만 / 짧은 비밀번호"""
    before = await _db_counts(setup_db_url)
    code = await script.run(
        _args("짧은 비밀번호 도서관", "short"), setup_db_url, prompt=_prompt("1234567")
    )
    err = capsys.readouterr().err
    assert code == 1
    assert len(err.strip().splitlines()) == 1
    assert "8자 이상" in err
    assert "1234567" not in err
    assert await _db_counts(setup_db_url) == before


async def test_script_mismatched_confirmation(
    setup_db_url: str, capsys: pytest.CaptureFixture
) -> None:
    """[platform/library-setup] 비밀번호는 실행할 때만 / 두 입력이 다르다"""
    before = await _db_counts(setup_db_url)
    prompt = _prompt(ADMIN_PASSWORD, ADMIN_PASSWORD, KIOSK_PASSWORD, "kiosk-pass-9999")
    code = await script.run(_args("확인 다른 도서관", "mismatch"), setup_db_url, prompt=prompt)
    err = capsys.readouterr().err
    assert code == 1
    assert "mismatch-kiosk" in err
    assert await _db_counts(setup_db_url) == before


async def test_script_success_hides_passwords(
    setup_db_url: str, capsys: pytest.CaptureFixture
) -> None:
    """[platform/library-setup] 비밀번호는 실행할 때만 / 출력에 비밀번호가 없다"""
    prompt = _prompt(ADMIN_PASSWORD, ADMIN_PASSWORD, KIOSK_PASSWORD, KIOSK_PASSWORD)
    code = await script.run(_args("데모 작은도서관", "demo"), setup_db_url, prompt=prompt)
    out, err = capsys.readouterr()
    assert code == 0, err
    assert "데모 작은도서관" in out
    assert "demo-admin" in out and "demo-kiosk" in out
    assert "id " in out
    for password in (ADMIN_PASSWORD, KIOSK_PASSWORD):
        assert password not in out and password not in err


async def test_script_duplicate_name_before_password(
    setup_db_url: str, capsys: pytest.CaptureFixture
) -> None:
    """[platform/library-setup] 겹침과 전제 조건 / 이름이 겹친다 (스크립트, 비밀번호 전)"""
    prompt = _prompt(ADMIN_PASSWORD, ADMIN_PASSWORD, KIOSK_PASSWORD, KIOSK_PASSWORD)
    assert await script.run(_args("겹침 도서관", "dup"), setup_db_url, prompt=prompt) == 0
    capsys.readouterr()
    before = await _db_counts(setup_db_url)

    def never(_label: str) -> str:
        raise AssertionError("겹치면 비밀번호를 묻지 않는다")

    code = await script.run(_args("겹침 도서관", "dup2"), setup_db_url, prompt=never)
    err = capsys.readouterr().err
    assert code == 1
    assert "Traceback" not in err
    assert len(err.strip().splitlines()) == 1
    assert await _db_counts(setup_db_url) == before


async def test_script_before_migration(migrated_db: str, capsys: pytest.CaptureFixture) -> None:
    """[platform/library-setup] 겹침과 전제 조건 / 마이그레이션 전"""
    url = await _recreate(migrated_db, EMPTY_DB)
    try:
        code = await script.run(_args("빈 DB 도서관", "empty"), url, prompt=_prompt())
        err = capsys.readouterr().err
        assert code == 1
        assert "alembic upgrade head" in err
        assert "Traceback" not in err
        engine = create_async_engine(url, poolclass=NullPool)
        async with engine.connect() as conn:
            tables = await conn.scalar(
                text("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")
            )
        await engine.dispose()
        assert tables == 0
    finally:
        await _drop(migrated_db, EMPTY_DB)


def test_script_reads_password_only_from_prompt() -> None:
    """[platform/library-setup] 비밀번호는 실행할 때만 (인자로 받지 않는다)"""
    with pytest.raises(SystemExit) as exit_info:
        script.parse_args(
            ["--name", "a", "--loan-mode", "external", "--prefix", "a", "--password", "x"]
        )
    assert exit_info.value.code == 1
