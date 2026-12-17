"""벡터 준비 service: 관리자 화면이 새로 등록한 책의 벡터를 몇 권씩 이어서 만든다.

요구사항은 catalog/book-embeddings 스펙. 운영자의 `scripts/embed_books.py`와 같은 적재 함수를 책 한
권으로 좁혀 부르므로 글과 해시가 같고, 나중의 증분 적재가 다시 인코딩하지 않는다. 값이 바뀐 책은
여기서 찾지 않는다(해시 비교는 운영자의 증분 적재가 한다).
"""

import asyncio
from dataclasses import dataclass, field
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.embedding import Embedder, EmbeddingError, EmbeddingFailure, EmbeddingRun
from app.central.official_embeddings import run_official_embedding
from app.core.config import get_settings
from app.library.models.catalog import LibraryBook
from app.library.recommendation.embeddings import (
    IN_LIBRARY_LAYER,
    run_library_embedding,
    without_vector,
)

BUILD_BATCH = 5  # 요청 하나에 만드는 권수(약 8초). 화면이 이어서 부른다


class BuildStop(StrEnum):
    UNAVAILABLE = "unavailable"  # 꺼짐, 시간 초과, 오류 응답, 끈 설정
    WRONG_MODEL = "wrong_model"  # 서버가 설정과 다른 모델로 떠 있다


@dataclass
class VectorBuilder:
    """문서 인코더와, 같은 책을 두 요청이 겹쳐 만들지 않게 하는 잠금. 앱에 하나다."""

    embedder: Embedder
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


@dataclass
class BuildSummary:
    built: int = 0
    remaining: int = 0
    stopped_reason: BuildStop | None = None


async def count_without_vector(session: AsyncSession, library_id: int) -> int:
    missing = without_vector(library_id, get_settings().embedding_model).subquery()
    return await session.scalar(select(func.count()).select_from(missing)) or 0


async def _next_books(session: AsyncSession, library_id: int) -> list[tuple[int, bool]]:
    """(기관 도서 id, 기관 도서 층인지). 먼저 등록한 것부터 준다."""
    missing = without_vector(library_id, get_settings().embedding_model)
    rows = await session.execute(
        missing.add_columns(IN_LIBRARY_LAYER).order_by(LibraryBook.id).limit(BUILD_BATCH)
    )
    return [(book_id, own) for book_id, own in rows]


async def _build_one(
    session: AsyncSession, embedder: Embedder, library_id: int, book_id: int, own: bool
) -> EmbeddingRun:
    """책 한 권을 속한 층에 적재한다. 한 권씩이라 그 사이에 이용자의 질의가 끼어들 수 있다."""
    if own:
        return await run_library_embedding(
            session,
            embedder,
            full=False,
            library_id=library_id,
            within=select(LibraryBook.id).where(LibraryBook.id == book_id),
        )
    return await run_official_embedding(
        session,
        embedder,
        full=False,
        within=select(LibraryBook.book_id).where(
            LibraryBook.library_id == library_id, LibraryBook.id == book_id
        ),
    )


def _reason(error: EmbeddingError) -> BuildStop:
    wrong = error.failure is EmbeddingFailure.MODEL_MISMATCH
    return BuildStop.WRONG_MODEL if wrong else BuildStop.UNAVAILABLE


async def build_vectors(
    session: AsyncSession, library_id: int, builder: VectorBuilder | None
) -> BuildSummary:
    """벡터가 없는 책을 5권까지 만든다. 책마다 커밋해 멈춰도 끝난 책은 남는다.

    인코더가 없거나 실패하면 오류 대신 중단 사유를 돌려준다. 등록은 이미 끝났고 다시 부르면 된다.
    """
    summary = BuildSummary()
    await session.commit()  # 줄을 서는 동안 트랜잭션을 잡지 않는다
    if builder is None:
        summary.remaining = await count_without_vector(session, library_id)
        summary.stopped_reason = BuildStop.UNAVAILABLE if summary.remaining else None
        return summary
    async with builder.lock:
        books = await _next_books(session, library_id)
        await session.commit()
        try:
            if books:
                await builder.embedder.check()
            for book_id, own in books:
                run = await _build_one(session, builder.embedder, library_id, book_id, own)
                if run.stopped is not None:
                    raise run.stopped
                summary.built += run.encoded
        except EmbeddingError as exc:
            summary.stopped_reason = _reason(exc)
    summary.remaining = await count_without_vector(session, library_id)
    return summary
