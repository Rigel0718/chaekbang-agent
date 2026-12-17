"""관련 책: 비슷한 책과 대화 세션의 최근 기록. REST(`GET /catalog/books/{id}/similar`)와 AI 사서
tool(`find_related_books`)이 이 함수만 부른다(설계 원칙 1). LLM을 쓰지 않는다.

- 추천 실험이 정한 기본 설정(`SimilarSettings()`, `HistorySettings()`)을 그대로 쓴다. 여기서 설정을
  다시 고르지 않는다. 기본값이 바뀌면 제품도 따라간다.
- 저장된 벡터만 쓴다. 질의를 인코딩하지 않아 임베딩 서버가 없어도 돈다. 모델 이름은 설정의 임베딩
  모델이다.
- 최근 기록이 모자라면 우리 도서관 인기, 그다음 저장된 전국 인기(`app/central/popular_loans.py`)로
  채운다. 묶음 이름은 부르는 쪽이 넘긴다. 저장된 순위가 없으면 우리 도서관 인기에서 끝난다. 요청
  중에 정보나루를 부르지 않는다. 함께 대출은 저장하지 않아 그 신호는 비어 있다
  (`add-loan-signal-store` 보류).
- 범위는 부르는 쪽 조건(`within`)이 있으면 그것만 건다. 없으면 비슷한 책에는 기관 개별 기능이 등록한
  조건(`hooks.related_scope_conditions`, 기준 책에 따름)을 건다. 최근 기록에는 등록된 조건을 걸지
  않는다. 질의, 실행, 노출 기록을 남기지 않는다.
- 결과에 같은 책의 판본이 여럿이면 앞의 한 권만 남긴다(`merge_editions`). 순위는 정한 권수의 두
  배를 받아 합친 뒤 자른다. 순위 함수는 실험이 그대로 부르므로 거기서 합치지 않는다.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.popular_loans import StoredLoanSignals
from app.core.config import get_settings
from app.library.hooks import related_scope_conditions
from app.library.models.catalog import LibraryBook
from app.library.recommendation.basis import basis_codes, basis_texts
from app.library.recommendation.editions import merge_editions
from app.library.recommendation.lookup import get_findable
from app.library.recommendation.ranking import Ranked
from app.library.recommendation.related import (
    NATIONAL_POPULAR,
    POPULAR_ALL,
    HistorySettings,
    SimilarSettings,
    find_from_history,
    find_similar,
)
from app.library.recommendation.search import Candidate, get_candidates

SESSION_BOOK_LIMIT = 3  # 대화 세션의 책 중 최근 기록으로 쓰는 권수(실험의 기록은 2~3권)
SESSION_BOOKS = "session_book_ids"  # 대화가 관련 책 tool에 넘기는 실행 값의 이름
# 관련 책 tool이 그 턴에 전국 인기로 돌려준 책 id를 적는 실행 값(`set[int]`). 대화가 출처를 정한다
POPULAR_BOOKS = "national_popular_book_ids"


@dataclass(frozen=True)
class RelatedItem:
    candidate: Candidate
    basis: tuple[str, ...]  # 근거 코드(오른 신호 이름) 모두
    basis_text: tuple[str, ...]  # 근거 문구, 두 개까지

    @property
    def nationally_popular(self) -> bool:
        """전국 인기로 고른 책. 이 책을 추천한 답에는 출처를 보인다."""
        return NATIONAL_POPULAR in self.basis


async def _scope(
    session: AsyncSession, library_id: int, base_ids: Sequence[int], within: Select | None
) -> Select | None:
    if within is not None:
        return within
    conditions = await related_scope_conditions(session, library_id, base_ids)
    if not conditions:
        return None
    query = select(LibraryBook.id).where(LibraryBook.library_id == library_id)
    for condition in conditions:
        query = query.where(LibraryBook.id.in_(condition))
    return query


async def _merged(
    session: AsyncSession, library_id: int, ranked: Sequence[Ranked], limit: int
) -> list[Ranked]:
    """같은 책의 판본은 앞의 한 권만 남기고 정한 권수로 자른다."""
    kept = set(await merge_editions(session, library_id, [r.library_book_id for r in ranked]))
    return [r for r in ranked if r.library_book_id in kept][:limit]


async def _items(
    session: AsyncSession, library_id: int, ranked: Sequence[Ranked], *, history: bool
) -> list[RelatedItem]:
    candidates = await get_candidates(session, library_id, [r.library_book_id for r in ranked])
    items = []
    for result in ranked:
        candidate = candidates.get(result.library_book_id)
        if candidate is None:
            continue
        kdc = candidate.library_book.shown("kdc")
        items.append(
            RelatedItem(
                candidate,
                tuple(basis_codes(result.ranks)),
                tuple(basis_texts(result.ranks, kdc=kdc, history=history)),
            )
        )
    return items


async def similar_for_book(
    session: AsyncSession,
    library_id: int,
    library_book_id: int,
    *,
    within: Select | None = None,
    settings: SimilarSettings | None = None,
) -> list[RelatedItem]:
    """기준 책과 비슷한, 그 기관의 추천 가능한 책.

    기준 책이 그 기관의 찾을 수 있는 책이 아니면 NotFoundError다. settings는 설정을 비교하는
    평가(`evals/bench_eval/similar.py`)만 넘긴다.
    """
    await get_findable(session, library_id, library_book_id)
    settings = settings or SimilarSettings()
    ranked = await find_similar(
        session,
        get_settings().embedding_model,
        library_id=library_id,
        library_book_id=library_book_id,
        within=await _scope(session, library_id, [library_book_id], within),
        settings=replace(settings, limit=settings.limit * 2),
        loan_signals=None,
    )
    ranked = await _merged(session, library_id, ranked, settings.limit)
    return await _items(session, library_id, ranked, history=False)


async def related_for_session(
    session: AsyncSession,
    library_id: int,
    session_book_ids: Sequence[int],
    *,
    within: Select | None = None,
    popular_group: str = POPULAR_ALL,
) -> list[RelatedItem]:
    """대화 세션의 책(최신 순)을 기록으로 한 추천.

    모자라면 우리 도서관 인기, 그다음 전국 인기의 `popular_group` 묶음으로 채운다. 책이 없으면
    인기로만 채우고, 그것도 비면 빈 결과다.

    그 기관에서 지금 추천할 수 없는 책(다른 기관의 책, 제적 사본만 남은 책)은 기록에서 건너뛴다.
    """
    wanted = list(dict.fromkeys(session_book_ids))
    candidates = await get_candidates(session, library_id, wanted)
    bases = [i for i in wanted if i in candidates and candidates[i].recommendable]
    bases = bases[:SESSION_BOOK_LIMIT]
    settings = HistorySettings()
    ranked = await find_from_history(
        session,
        get_settings().embedding_model,
        library_id=library_id,
        library_book_ids=bases,
        within=within,
        settings=replace(settings, limit=settings.limit * 2),
        loan_signals=StoredLoanSignals(session),
        popular_group=popular_group,
    )
    ranked = await _merged(session, library_id, ranked, settings.limit)
    return await _items(session, library_id, ranked, history=True)
