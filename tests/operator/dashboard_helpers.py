"""현황 API 테스트 도우미: 운영자 클라이언트, 실행·단계·노출 행 만들기."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.config import get_settings
from app.core.embedding_text import TEXT_VERSION
from tests.conftest import make_client
from tests.helpers import insert
from tests.operator.helpers import add_operator, add_operator_session

TODAY = date(2026, 12, 10)
KST_OFFSET = timedelta(hours=9)


def kst(year: int, month: int, day: int, hour: int = 12, minute: int = 0) -> datetime:
    """기관 시간대(서울) 시각을 UTC로 만든다."""
    return datetime(year, month, day, hour, minute, tzinfo=UTC) - KST_OFFSET


@pytest.fixture
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "today", lambda: TODAY)


@pytest.fixture
async def operator_client(_app: None, session: AsyncSession) -> AsyncIterator[AsyncClient]:
    operator = await add_operator(session, "ops")
    token = await add_operator_session(session, operator)
    async with make_client(token) as client:
        yield client


async def add_run(
    session: AsyncSession,
    library_id: int,
    *,
    profile: str = "librarian",
    status: str = "completed",
    model: str = "gpt-6-luna",
    started_at: datetime | None = None,
    seconds: float | None = 1.0,
    tokens: tuple[int, int, int, int] = (0, 0, 0, 0),
    answer_record: dict[str, Any] | None = None,
) -> Any:
    """실행 행 하나. tokens는 (입력, 캐시 입력, 캐시 쓰기, 출력), seconds가 None이면 안 끝남."""
    started = started_at or kst(2026, 12, 9)
    input_tokens, cached, cache_write, output = tokens
    values: dict[str, Any] = {
        "library_id": library_id,
        "profile": profile,
        "profile_version": "v1",
        "model": model,
        "status": status,
        "input_tokens": input_tokens,
        "cached_input_tokens": cached,
        "cache_write_tokens": cache_write,
        "output_tokens": output,
        "started_at": started,
        "finished_at": None if seconds is None else started + timedelta(seconds=seconds),
    }
    if answer_record is not None:
        values["answer_record"] = json.dumps(answer_record)
    return await _insert_run(session, values)


async def _insert_run(session: AsyncSession, values: dict[str, Any]) -> Any:
    columns = ", ".join(values)
    params = ", ".join(f"CAST(:{k} AS jsonb)" if k == "answer_record" else f":{k}" for k in values)
    result = await session.execute(
        text(f"INSERT INTO agent_runs ({columns}) VALUES ({params}) RETURNING *"), values
    )
    return result.mappings().one()


async def add_step(
    session: AsyncSession, run: Any, seq: int, *, is_error: bool = False, kind: str = "tool"
) -> Any:
    return await insert(
        session,
        "agent_steps",
        library_id=run["library_id"],
        run_id=run["id"],
        seq=seq,
        kind=kind,
        name="search_collection",
        is_error=is_error,
        duration_ms=10,
    )


async def add_shown(
    session: AsyncSession,
    run: Any,
    library_book_id: int,
    position: int,
    *,
    was_available: bool = True,
    shown_at: datetime | None = None,
) -> Any:
    return await insert(
        session,
        "recommendation_events",
        library_id=run["library_id"],
        library_book_id=library_book_id,
        run_id=run["id"],
        position=position,
        was_available=was_available,
        shown_at=shown_at or kst(2026, 12, 9),
    )


_ZERO_VECTOR = "[" + ",".join(["0"] * 1024) + "]"


async def add_official_vector(
    session: AsyncSession,
    book_id: int,
    *,
    model: str | None = None,
    version: int | None = None,
    kind: str = "full",
) -> None:
    """공식 서지 벡터 한 행. 모델·텍스트 버전을 안 주면 지금 값이다."""
    await session.execute(
        text(
            "INSERT INTO official_book_embeddings"
            " (book_id, model_name, text_version, kind, embedding, content_hash)"
            " VALUES (:book_id, :model, :version, :kind, CAST(:vec AS vector), :hash)"
        ),
        {
            "book_id": book_id,
            "model": model or get_settings().embedding_model,
            "version": version or TEXT_VERSION,
            "kind": kind,
            "vec": _ZERO_VECTOR,
            "hash": "0" * 64,
        },
    )


async def add_library_vector(
    session: AsyncSession,
    library_id: int,
    library_book_id: int,
    *,
    model: str | None = None,
    version: int | None = None,
    kind: str = "full",
) -> None:
    """기관 도서 벡터 한 행. 모델·텍스트 버전을 안 주면 지금 값이다."""
    await session.execute(
        text(
            "INSERT INTO book_embeddings"
            " (library_id, library_book_id, model_name, text_version, kind, embedding,"
            " content_hash)"
            " VALUES (:lib, :book, :model, :version, :kind, CAST(:vec AS vector), :hash)"
        ),
        {
            "lib": library_id,
            "book": library_book_id,
            "model": model or get_settings().embedding_model,
            "version": version or TEXT_VERSION,
            "kind": kind,
            "vec": _ZERO_VECTOR,
            "hash": "0" * 64,
        },
    )
