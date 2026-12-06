"""[platform/operator-auth] 운영자 계정 만들기 스크립트와 service."""

import argparse
import asyncio
from collections.abc import AsyncIterator

import pytest
from alembic import command
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.errors import ConflictError
from app.core.migrations import alembic_config
from app.core.security import verify_password
from app.operator.services.auth import create_operator, ensure_available
from scripts import create_operator as script

SCRIPT_DB = "chaekbang_operator_script_test"
PASSWORD = "operator-pass-1234"


async def test_create_operator_can_login(session: AsyncSession, client: AsyncClient) -> None:
    """[platform/operator-auth] 운영자 계정 만들기 스크립트 / 새 운영자 계정 (service)"""
    await create_operator(session, "ops", PASSWORD)
    row = (await session.execute(text("SELECT * FROM operator_users"))).mappings().one()
    assert row["login_id"] == "ops" and row["is_active"] is True
    res = await client.post("/operator/auth/login", json={"login_id": "ops", "password": PASSWORD})
    assert res.status_code == 200


async def test_duplicate_login_id(session: AsyncSession) -> None:
    """[platform/operator-auth] 운영자 계정 만들기 스크립트 / 겹치는 아이디 (service)"""
    await create_operator(session, "ops", PASSWORD)
    with pytest.raises(ConflictError):
        await ensure_available(session, "ops")
    with pytest.raises(ConflictError):
        await create_operator(session, "ops", PASSWORD)
    count = await session.scalar(text("SELECT count(*) FROM operator_users"))
    assert count == 1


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
async def script_db_url(migrated_db: str) -> AsyncIterator[str]:
    """마이그레이션을 적용한 임시 DB. 테스트마다 다른 아이디를 쓰고 모듈이 끝나면 지운다."""
    url = await _recreate(migrated_db, SCRIPT_DB)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    try:
        yield url
    finally:
        await _drop(migrated_db, SCRIPT_DB)


async def _operators(url: str) -> list[tuple[str, str, bool]]:
    engine = create_async_engine(url, poolclass=NullPool)
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT login_id, password_hash, is_active FROM operator_users ORDER BY id")
        )
        found = [(r[0], r[1], r[2]) for r in rows]
    await engine.dispose()
    return found


def _args(login_id: str) -> argparse.Namespace:
    return script.parse_args(["--login-id", login_id])


def _prompt(*answers: str) -> script.Prompt:
    it = iter(answers)
    return lambda _label: next(it)


async def test_script_creates_account(script_db_url: str, capsys: pytest.CaptureFixture) -> None:
    """[platform/operator-auth] 운영자 계정 만들기 스크립트 / 새 운영자 계정"""
    code = await script.run(_args("ops-new"), script_db_url, prompt=_prompt(PASSWORD, PASSWORD))
    out, err = capsys.readouterr()
    assert code == 0, err
    assert "ops-new" in out
    assert PASSWORD not in out and PASSWORD not in err
    (login_id, password_hash, active), *rest = [
        row for row in await _operators(script_db_url) if row[0] == "ops-new"
    ]
    assert not rest and active is True
    assert verify_password(PASSWORD, password_hash)


async def test_script_duplicate_login_id(script_db_url: str, capsys: pytest.CaptureFixture) -> None:
    """[platform/operator-auth] 운영자 계정 만들기 스크립트 / 겹치는 아이디 (비밀번호 전)"""
    assert (
        await script.run(_args("ops-dup"), script_db_url, prompt=_prompt(PASSWORD, PASSWORD)) == 0
    )
    capsys.readouterr()
    before = await _operators(script_db_url)

    def never(_label: str) -> str:
        raise AssertionError("겹치면 비밀번호를 묻지 않는다")

    code = await script.run(_args("ops-dup"), script_db_url, prompt=never)
    err = capsys.readouterr().err
    assert code == 1
    assert "Traceback" not in err
    assert await _operators(script_db_url) == before


@pytest.mark.parametrize(
    ("label", "answers"),
    [("짧은", ("1234567",)), ("확인이 다른", (PASSWORD, "operator-pass-9999"))],
)
async def test_script_bad_password(
    script_db_url: str, capsys: pytest.CaptureFixture, label: str, answers: tuple[str, ...]
) -> None:
    """[platform/operator-auth] 운영자 계정 만들기 스크립트 / 짧거나 다른 비밀번호"""
    before = await _operators(script_db_url)
    code = await script.run(
        _args(f"ops-bad-{len(answers)}"), script_db_url, prompt=_prompt(*answers)
    )
    err = capsys.readouterr().err
    assert code == 1, label
    assert all(answer not in err for answer in answers)
    assert await _operators(script_db_url) == before


def test_script_reads_password_only_from_prompt() -> None:
    """[platform/operator-auth] 운영자 계정 만들기 스크립트 / 비밀번호는 인자로 받지 않는다"""
    with pytest.raises(SystemExit) as exit_info:
        script.parse_args(["--login-id", "ops", "--password", "x"])
    assert exit_info.value.code == 1
