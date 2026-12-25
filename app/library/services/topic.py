"""제품 경로의 주제로 찾기. AI 사서의 소장 도서 검색 tool이 이 함수만 부른다.

- 낱말이 있으면 추천 실험의 기본 설정(`TopicSettings()`)으로 순위를 만들고 앞 10권을 낸다. 여기서
  순위 설정을 다시 고르지 않는다. 벡터 질의는 기본 설정대로 낱말을 이은 것이다. 이용자 문장은 받지
  않는다.
- 낱말이 없으면 키워드 없는 둘러보기(`search_collection`)다.
- 인코더가 없거나 인코딩이 실패하면(꺼짐, 시간 제한, 다른 모델, 쉬는 중) 키워드 순위만으로 내려간다.
  결과는 같은 낱말의 키워드 검색과 같은 책, 같은 순서다. 로그에는 실패 종류만 남긴다.
- 결과에 같은 책의 판본이 여럿이면 앞의 한 권만 남긴다(`merge_editions`). 순위·내려가기·둘러보기
  모두 결과 수의 두 배를 받아 합친 뒤 자른다. 실험이 부르는 `find_by_topic`에서는 합치지 않는다.
- 실패를 여기서 받는 이유: `find_by_topic`은 실험이 그대로 부르는 함수라, 실험 중의 인코딩 실패가
  조용히 키워드만으로 바뀌면 안 된다.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace

from sqlalchemy import Select
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.embedding import Embedder, EmbeddingError, EmbeddingFailure
from app.core.text import match_key
from app.library.recommendation.editions import merge_editions
from app.library.recommendation.search import (
    SEARCH_LIMIT,
    Candidate,
    clean_keywords,
    get_candidates,
    search_collection,
)
from app.library.recommendation.topic import KEYWORD, TopicSettings, find_by_topic, keyword_ranking

logger = logging.getLogger(__name__)

# 대화 코드가 AI 사서 실행에 넘기는 실행 값의 이름: 질의 인코더(`Embedder | None`)
QUERY_ENCODER = "query_encoder"


@dataclass(frozen=True)
class TopicResult:
    candidates: list[Candidate]
    keyword_matched: bool  # 키워드 순위에 한 권이라도 있음(둘러보기도 참)
    vector_used: bool  # 벡터 순위를 썼음(내려가면 거짓)

    @property
    def keyword_missing(self) -> bool:
        """낱말이 맞는 책이 없어 벡터 순위의 책만 나왔다."""
        return self.vector_used and not self.keyword_matched and bool(self.candidates)


POOL = SEARCH_LIMIT * 2  # 판본을 합치기 전에 받는 권수


async def _ordered(session: AsyncSession, library_id: int, ids: Sequence[int]) -> list[Candidate]:
    """판본을 합치고 결과 수로 잘라 그 순서의 후보로."""
    kept = (await merge_editions(session, library_id, ids))[:SEARCH_LIMIT]
    found = await get_candidates(session, library_id, kept)
    return [found[i] for i in kept if i in found]


async def search_by_topic(
    session: AsyncSession,
    library_id: int,
    keywords: Sequence[str],
    *,
    encoder: Embedder | None,
    within: Select | None = None,
) -> TopicResult:
    if not clean_keywords(keywords):
        browse = await search_collection(session, library_id, keywords, within=within, limit=POOL)
        ids = [c.library_book.id for c in browse]
        return TopicResult(await _ordered(session, library_id, ids), True, vector_used=False)
    if encoder is not None:
        try:
            ranked = await find_by_topic(
                session,
                encoder,
                library_id=library_id,
                text=" ".join(keywords),
                keywords=keywords,
                within=within,
                settings=replace(TopicSettings(), limit=POOL),
            )
        except EmbeddingError as exc:
            level = logging.DEBUG if exc.failure is EmbeddingFailure.PAUSED else logging.WARNING
            logger.log(level, "topic search without vectors: %s", exc.failure.value)
        else:
            ids = [item.library_book_id for item in ranked]
            matched = any(KEYWORD in item.ranks for item in ranked)
            return TopicResult(await _ordered(session, library_id, ids), matched, True)
    ids = await keyword_ranking(session, library_id, keywords, within=within, depth=POOL)
    return TopicResult(await _ordered(session, library_id, ids), bool(ids), vector_used=False)


HINT_MAX_OUTSIDE = 2  # 첫 낱말이 맞는 범위 밖의 책이 이 권수 이하이고
HINT_MIN_INSIDE = 3  # 범위 안의 책이 이 권수 이상이면 범위를 켜 보라고 안내한다


async def scope_hint(
    session: AsyncSession,
    library_id: int,
    keywords: Sequence[str],
    *,
    inside: Select,
    outside: Select,
) -> bool:
    """범위가 꺼진 검색에서 범위를 켜 보라고 안내할지. 첫 낱말이 맞는 책의 권수만 센다."""
    first = clean_keywords(keywords)[:1]
    if not first:
        return False
    found = await keyword_ranking(
        session, library_id, first, within=outside, depth=HINT_MAX_OUTSIDE + 1
    )
    if len(found) > HINT_MAX_OUTSIDE:
        return False
    found = await keyword_ranking(session, library_id, first, within=inside, depth=HINT_MIN_INSIDE)
    return len(found) >= HINT_MIN_INSIDE


async def search_topic_text(
    session: AsyncSession,
    library_id: int,
    text: str,
    *,
    encoder: Embedder | None,
    within: Select | None = None,
) -> TopicResult:
    """이용자가 친 글을 공백으로 나눈 낱말로 `search_by_topic`을 부른다(주제로 찾기 REST).

    글자·숫자가 하나도 없는 낱말(`·`, `!?`)은 뺀다. 낱말이 남지 않으면 둘러보기로 가지 않고 빈
    결과이며 인코더를 부르지 않는다. 화면의 "관련된 책"에 아무 책이나 뜨지 않게 하기 위해서다.
    남은 낱말은 그대로 넘긴다(`C++`의 기호는 도서명 찾기처럼 뜻이 있다).
    """
    keywords = [word for word in text.split() if match_key(word)]
    if not keywords:
        return TopicResult([], keyword_matched=False, vector_used=False)
    return await search_by_topic(session, library_id, keywords, encoder=encoder, within=within)
