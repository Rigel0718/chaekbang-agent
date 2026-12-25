"""도서명·저자 찾기와 자동완성. 이용자가 아는 책을 LLM 없이 찾는다.

찾을 수 있는 책은 추천 가능 조건과 같다(대출 가능이나 대출 중 사본). 어린이 구분으로 거르지 않는다.
이용자가 직접 찾는 책이고 추천이 아니기 때문이다. 비교는 DB가 계산해 둔 낱말 시작 키
(`title_jamo_starts`, `author_jamo_starts`. 규칙은 `app/core/text.py`의 `jamo_starts`)로 하고,
오타는 자모 편집 거리(`fuzzystrmatch`의 `levenshtein`)로 본다. 방식을 고른 근거는
`openspec/changes/add-catalog-search/design.md`의 2·3절에 있다.

공백을 뺀 두 글자 이하 질의는 자모만 비교하면 관계없는 책이 많이 걸려 규칙이 따로 있다
(`_find_short`, change `improve-short-title-search`). 자동완성과 문장 속 도서명에는 쓰지 않는다.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import NamedTuple

from sqlalchemy import (
    ColumnElement,
    Integer,
    Select,
    Text,
    case,
    func,
    literal,
    select,
    type_coerce,
    union_all,
)
from sqlalchemy.dialects.postgresql import ARRAY, distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.models import Book
from app.core.errors import NotFoundError
from app.core.tenancy import not_found_message
from app.core.text import (
    FIRST_TWO_PATTERN,
    SYLLABLE_END_PATTERN,
    compact,
    compact_sql,
    has_loose_jamo,
    jamo,
    jamo_starts,
    korean_order,
    strip_edition,
)
from app.library.models.catalog import LibraryBook
from app.library.recommendation.search import LABEL, Candidate, _counts, get_candidates

FIND_LIMIT = 10
SUGGEST_LIMIT = 8
FOUND_LIMIT = 3
# 오타 점수의 문턱. 값은 검색 평가(`evals/catalog_search`)로 정한다.
FUZZY_THRESHOLD = 0.7
FOUND_THRESHOLD = 0.85  # 문장 속 도서명은 더 엄격하게 본다
FUZZY_MIN_JAMO = 4  # 이보다 짧은 질의는 오타로 비교하지 않는다(한 음절은 잡음이 크다)
SHORT_QUERY = 2  # 공백을 뺀 글자 수가 이 이하면 짧은 질의 규칙을 쓴다
FIRST_TWO_JAMO = 16  # 두 글자의 자모(최대 10개)와 글자 끝을 볼 자모까지 넉넉한 길이
FOUND_MIN_TITLE = 2  # 문장 속 도서명으로 볼 도서명의 최소 글자 수(공백 제외)


class Stage:
    """찾기 결과의 맞은 방식. 작을수록 앞이다."""

    TITLE_EXACT = 1
    TITLE_PREFIX = 2
    TITLE_CONTAINS = 3
    AUTHOR_CONTAINS = 4
    FUZZY = 5


@dataclass(frozen=True)
class Found:
    candidate: Candidate
    stage: int
    score: float
    similar_text: str | None = None  # 오타 유사로 맞은 책에서 질의와 가장 비슷한 부분


class _Row(NamedTuple):
    id: int
    stage: int
    score: float
    word: str | None = None  # 짧은 질의의 유사 순서를 정한 낱말(첫 두 글자의 자모 키)


@dataclass(frozen=True)
class Suggestion:
    library_book_id: int
    title: str
    author: str


def _like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


Starts = ARRAY(Text)


def _starts(field: str) -> ColumnElement:
    """표시 값의 낱말 시작 키: 공식 서지 키를 먼저 쓴다(표시 값 `coalesce`와 같은 규칙)."""
    official = getattr(Book, f"{field}_jamo_starts")
    own = getattr(LibraryBook, f"{field}_jamo_starts")
    return type_coerce(func.coalesce(official, own, literal([], Starts)), Starts)


def _keyed(library_id: int, within: Select | None = None):
    """그 기관의 찾을 수 있는 책과 도서명·저자의 낱말 시작 키."""
    counts = _counts(library_id)
    query = (
        select(
            LibraryBook.id.label("id"),
            func.coalesce(Book.title, LibraryBook.title).label("title"),
            func.coalesce(Book.author, LibraryBook.author).label("author"),
            _starts("title").label("title_starts"),
            _starts("author").label("author_starts"),
            (counts.c.available > 0).label("has_available"),
        )
        .join(counts, counts.c.library_book_id == LibraryBook.id)
        .outerjoin(Book, Book.id == LibraryBook.book_id)
        .where(LibraryBook.library_id == library_id)
    )
    if within is not None:
        query = query.where(LibraryBook.id.in_(within))
    return query.subquery()


def _key(starts: ColumnElement) -> ColumnElement:
    """첫 낱말 시작 키가 공백 없는 자모 키(`jamo`)다."""
    return func.coalesce(type_coerce(starts, Starts)[1], "")


def _similarity(
    query: ColumnElement, target: ColumnElement, n: ColumnElement, threshold: float
) -> ColumnElement:
    """1 - (질의와 대상 앞부분 길이 n-1, n, n+1의 편집 거리 중 가장 작은 값) / n.

    문턱을 넘을 수 없는 거리에서는 계산을 멈춘다(`levenshtein_less_equal`). 이 함수는 상한을 넘으면
    "상한+1"을 돌려주므로, 그 값은 점수 0으로 본다. 상한은 부동소수 오차로 한 칸 작아지지 않게
    작은 여유를 더해 내림한다.
    """
    most = func.floor(n * (1 - threshold) + 1e-9).cast(Integer)
    distance = func.least(
        *(func.levenshtein_less_equal(query, func.left(target, n + d), most) for d in (-1, 0, 1))
    )
    return case((distance > most, 0.0), else_=1.0 - distance * 1.0 / n)


def _best(
    query: ColumnElement, starts: ColumnElement, n: ColumnElement, threshold: float
) -> ColumnElement:
    """낱말 시작 키마다 잰 유사도 중 가장 높은 값. 각 행에 붙는 부분 질의다."""
    each = func.unnest(starts).table_valued("s").render_derived()
    return (
        select(func.coalesce(func.max(_similarity(query, each.c.s, n, threshold)), 0.0))
        .select_from(each)
        .scalar_subquery()
    )


def _any_prefix(starts: ColumnElement, pattern: str) -> ColumnElement:
    each = func.unnest(starts).table_valued("s").render_derived()
    return select(each.c.s).select_from(each).where(each.c.s.like(pattern, escape="\\")).exists()


def _prefix_distances(query: str, target: str) -> list[int]:
    """`target`의 앞부분 길이(0부터)마다 질의와의 편집 거리."""
    previous = list(range(len(target) + 1))
    for i, q in enumerate(query, 1):
        current = [i]
        for j, t in enumerate(target, 1):
            current.append(min(previous[j] + 1, current[-1] + 1, previous[j - 1] + (q != t)))
        previous = current
    return previous


def similar_text(query: str, title: str, author: str) -> str | None:
    """비슷한 말: 도서명이나 저자의 낱말 첫머리부터 이어지는 곳 중 질의와 자모 차이가 제일 작은 것.

    글자와 띄어쓰기는 표시 값 그대로이고 판본 표기는 뺀다. 차이가 같으면 도서명, 앞쪽, 짧은 쪽이
    먼저다. 이미 고른 책에만 부른다. 찾는 책과 순서는 바꾸지 않는다.
    """
    q = jamo(strip_edition(query))
    best: tuple[int, str] | None = None
    for field in (title, author):
        text = strip_edition(field)
        for start in range(len(text)):
            if text[start] == " " or (start > 0 and text[start - 1] != " "):
                continue
            # 질의 길이의 두 배를 넘는 앞부분은 빈 글자보다 멀다
            distances = _prefix_distances(q, jamo(text[start:])[: len(q) * 2])
            length = 0
            for end in range(start, len(text)):
                length += len(jamo(text[end]))
                if length >= len(distances):
                    break
                if text[end] != " " and (best is None or distances[length] < best[0]):
                    best = (distances[length], text[start : end + 1])
    return best[1] if best else None


def _word_text(word: str, title: str, author: str) -> str | None:
    """첫 두 글자의 자모 키가 `word`인 낱말의 그 두 글자. 글자와 띄어쓰기는 표시 값 그대로다."""
    for field in (title, author):
        text = strip_edition(field)
        for start in range(len(text)):
            if text[start] == " " or (start > 0 and text[start - 1] != " "):
                continue
            end = start
            while end < len(text) and len(compact(text[start:end])) < SHORT_QUERY:
                end += 1
            if jamo(text[start:end]) == word:
                return text[start:end]
    return None


async def _with_candidates(
    session: AsyncSession, library_id: int, query: str, rows: Sequence[_Row]
) -> list[Found]:
    candidates = await get_candidates(session, library_id, [r.id for r in rows])
    found = []
    for row in rows:
        if row.id not in candidates:
            continue
        similar = None
        if row.stage == Stage.FUZZY:
            book = candidates[row.id].library_book
            title, author = book.shown("title"), book.shown("author")
            if row.word is not None:  # 순서를 정한 낱말과 화면에 알리는 말이 어긋나지 않게
                similar = _word_text(row.word, title, author)
            similar = similar or similar_text(query, title, author)
        found.append(Found(candidates[row.id], row.stage, row.score, similar))
    return found


WORD_START, INSIDE_WORD = 2, 1


def _whole_match(starts: ColumnElement, q: str) -> ColumnElement:
    """질의가 온 글자로 맞은 자리: 낱말 첫머리(다음 낱말로 이어져도 된다), 한 낱말 안, 없음(0).

    낱말 시작 키는 그 낱말부터 끝까지라, 다음 키의 길이만큼 뒤를 빼면 그 낱말만 남는다. 공백을 지운
    키만 보면 `한국사 과학`이 `사과`에 맞는다.
    """
    pattern = re.escape(q) + SYLLABLE_END_PATTERN
    each = func.unnest(starts).table_valued("s", with_ordinality="o").render_derived()
    following = type_coerce(starts, Starts)[each.c.o.cast(Integer) + 1]
    word = func.left(
        each.c.s, func.char_length(each.c.s) - func.coalesce(func.char_length(following), 0)
    )
    place = case(
        (each.c.s.op("~")(f"^{pattern}"), WORD_START),
        (word.op("~")(pattern), INSIDE_WORD),
        else_=0,
    )
    return select(func.max(place)).select_from(each).scalar_subquery()


async def _short_contains(
    session: AsyncSession, library_id: int, query: str, q: str, size: int, limit: int
) -> tuple[list[_Row], bool]:
    """짧은 질의의 포함: 온 글자로 맞은 책과, 질의로 시작하는 낱말이 그 기관에 있는지.

    한 글자는 낱말 첫머리만 본다(`별`은 `특별한`에 맞지 않는다).
    """
    least = WORD_START if size == 1 else INSIDE_WORD
    books = _keyed(library_id)
    title, author = _key(books.c.title_starts), _key(books.c.author_starts)
    anywhere = f"%{_like(q)}%"
    in_title, in_author = title.like(anywhere, escape="\\"), author.like(anywhere, escape="\\")
    # 정규식은 느려서 글자가 든 책에만 쓴다. 자리를 여러 번 계산하지 않게 한 번 만들어 둔다
    hits = (
        select(
            books.c.id,
            books.c.title,
            books.c.has_available,
            title.label("key"),
            case((in_title, _whole_match(books.c.title_starts, q)), else_=0).label("title_place"),
            case((in_author, _whole_match(books.c.author_starts, q)), else_=0).label(
                "author_place"
            ),
        )
        .where(in_title | in_author)
        .cte("hits")
        .prefix_with("MATERIALIZED")
    )
    stage = case(
        (hits.c.key == q, Stage.TITLE_EXACT),
        (hits.c.key.op("~")(f"^{re.escape(q)}{SYLLABLE_END_PATTERN}"), Stage.TITLE_PREFIX),
        (hits.c.title_place >= least, Stage.TITLE_CONTAINS),
        (hits.c.author_place >= least, Stage.AUTHOR_CONTAINS),
        else_=None,
    )
    word_start = func.greatest(hits.c.title_place, hits.c.author_place) == WORD_START
    rows = await session.execute(
        select(hits.c.id, stage.label("stage"), func.bool_or(word_start).over())
        .where(stage.is_not(None))
        .order_by(
            stage,
            (compact_sql(hits.c.title) == compact(query)).desc(),
            hits.c.has_available.desc(),
            korean_order(hits.c.title),
            hits.c.id,
        )
        .limit(limit)
    )
    found = rows.all()
    return [_Row(i, s, 1.0) for i, s, _ in found], bool(found) and found[0][2]


async def _short_similar(
    session: AsyncSession, library_id: int, q: str, seen: Sequence[int], limit: int
) -> list[_Row]:
    """두 글자 질의의 유사: 낱말의 첫 두 글자끼리 비교한다.

    자모 차이가 작은 낱말, 도서명에 맞은 책, 도서명에 그 낱말이 든 (그 기관의 찾을 수 있는) 책이
    많은 낱말 순이다. 질의가 낱말의 앞부분이면(`소녀` → `소년`) 차이가 없는 것으로 본다.
    """
    n = len(q)
    most = int(n * (1 - FUZZY_THRESHOLD) + 1e-9)
    books = _keyed(library_id).element.cte("books")
    each = union_all(
        *(
            select(
                books.c.id,
                books.c.title,
                books.c.has_available,
                literal(is_author).label("is_author"),
                func.unnest(starts).label("s"),
            )
            for is_author, starts in (
                (False, books.c.title_starts),
                (True, books.c.author_starts),
            )
        )
    ).subquery()
    # 두 글자를 정규식으로 자르기 전에 멀리 다른 낱말을 거른다. 두 글자의 길이는 질의와 `most`까지
    # 다를 수 있어, 질의 길이로 자른 앞부분과의 거리는 그 두 배까지 본다
    rough = func.levenshtein_less_equal(func.left(each.c.s, n), q, 2 * most) <= 2 * most
    words = (
        select(
            each.c.id,
            each.c.title,
            each.c.has_available,
            each.c.is_author,
            func.substring(func.left(each.c.s, FIRST_TWO_JAMO), FIRST_TWO_PATTERN).label("word"),
        )
        .where(rough)
        .cte("words")
    )
    distance = case(
        (words.c.word.like(f"{_like(q)}%", escape="\\"), 0),
        else_=func.levenshtein_less_equal(words.c.word, q, most),
    )
    in_titles = func.count(words.c.id.distinct()).filter(words.c.is_author.is_(False))
    near = (
        select(words.c.word, distance.label("distance"), in_titles.label("books"))
        .where(words.c.word.is_not(None))
        .group_by(words.c.word)
        .having(distance <= most)
        .subquery()
    )
    word_key = near.c.word.collate("C")  # 자모 키의 순서. 책 수가 같은 낱말을 이어 놓는 데만 쓴다
    order = (near.c.distance, words.c.is_author, near.c.books.desc(), word_key)
    best = (
        select(
            words.c.id,
            words.c.title,
            words.c.has_available,
            words.c.is_author,
            near.c.word,
            near.c.distance,
            near.c.books,
        )
        .join(near, near.c.word == words.c.word)
        .where(words.c.id.not_in(seen))
        .ext(distinct_on(words.c.id))
        .order_by(words.c.id, *order)
        .subquery()
    )
    rows = await session.execute(
        select(best.c.id, best.c.distance, best.c.word)
        .order_by(
            best.c.distance,
            best.c.is_author,
            best.c.books.desc(),
            best.c.word.collate("C"),
            best.c.has_available.desc(),
            korean_order(best.c.title),
            best.c.id,
        )
        .limit(limit)
    )
    return [_Row(i, Stage.FUZZY, 1 - d / n, word) for i, d, word in rows.all()]


async def _find_short(
    session: AsyncSession, library_id: int, query: str, q: str, size: int, limit: int
) -> list[_Row]:
    """공백을 뺀 `size`글자(두 글자 이하) 질의.

    질의로 시작하는 낱말이 있으면 바르게 친 것으로 보고 유사를 더하지 않는다. 한 글자에는 유사를
    쓰지 않는다.
    """
    rows, typed_right = await _short_contains(session, library_id, query, q, size, limit)
    if len(rows) < limit and not typed_right and size == SHORT_QUERY:
        seen = [r.id for r in rows]
        rows += await _short_similar(session, library_id, q, seen, limit - len(rows))
    return rows


async def find_books(
    session: AsyncSession, library_id: int, query: str, *, limit: int = FIND_LIMIT
) -> list[Found]:
    """도서명·저자로 찾는다. 도서명 전체, 도서명 앞부분, 도서명 포함, 저자 포함, 오타 유사 순이다.

    공백을 뺀 두 글자 이하 질의는 `_find_short`의 규칙을 쓴다.
    """
    q = jamo(strip_edition(query))  # 이용자가 판본 표기까지 쳐도 키와 같은 규칙으로 맞춘다
    if not q:
        return []
    limit = min(limit, FIND_LIMIT)
    typed = strip_edition(query)
    size = len(compact(typed))
    if size <= SHORT_QUERY and not has_loose_jamo(typed):
        short = await _find_short(session, library_id, query, q, size, limit)
        return await _with_candidates(session, library_id, query, short)
    books = _keyed(library_id)
    title, author = _key(books.c.title_starts), _key(books.c.author_starts)
    pattern = _like(q)
    stage = case(
        (title == q, Stage.TITLE_EXACT),
        (title.like(f"{pattern}%", escape="\\"), Stage.TITLE_PREFIX),
        (title.like(f"%{pattern}%", escape="\\"), Stage.TITLE_CONTAINS),
        (author.like(f"%{pattern}%", escape="\\"), Stage.AUTHOR_CONTAINS),
        else_=None,
    ).label("stage")
    # 판본 표기를 지우면 같아지는 책(`… 그림책`, `… 그림책 (완전판)`) 중에서는 원래 도서명이 질의와
    # 그대로 같은 책이 더 닮았다. 같은 방식 안에서 먼저 둔다.
    as_typed = compact_sql(books.c.title) == compact(query)
    exact = (
        select(books.c.id, stage, literal(1.0).label("score"))
        .where(stage.is_not(None))
        .order_by(
            stage,
            as_typed.desc(),
            books.c.has_available.desc(),
            korean_order(books.c.title),
            books.c.id,
        )
        .limit(limit)
    )
    rows = [_Row(i, s, sc) for i, s, sc in (await session.execute(exact)).all()]
    if len(rows) < limit and len(q) >= FUZZY_MIN_JAMO:
        n = literal(len(q))
        score = func.greatest(
            _best(literal(q), books.c.title_starts, n, FUZZY_THRESHOLD),
            _best(literal(q), books.c.author_starts, n, FUZZY_THRESHOLD),
        )
        scored = select(books.c.id, books.c.title, books.c.has_available, score.label("score"))
        if rows:
            scored = scored.where(books.c.id.not_in([r.id for r in rows]))
        inner = scored.subquery()
        similar = (
            select(inner.c.id, literal(Stage.FUZZY), inner.c.score)
            .where(inner.c.score >= FUZZY_THRESHOLD)
            .order_by(
                inner.c.score.desc(),
                inner.c.has_available.desc(),
                korean_order(inner.c.title),
                inner.c.id,
            )
            .limit(limit - len(rows))
        )
        rows += [_Row(i, s, sc) for i, s, sc in (await session.execute(similar)).all()]
    return await _with_candidates(session, library_id, query, rows)


async def suggest_books(
    session: AsyncSession, library_id: int, query: str, *, limit: int = SUGGEST_LIMIT
) -> list[Suggestion]:
    """자동완성: 도서명 앞부분, 도서명 낱말 앞부분, 저자(낱말) 앞부분 순이다. 오타는 보지 않는다."""
    q = jamo(strip_edition(query))  # 이용자가 판본 표기까지 쳐도 키와 같은 규칙으로 맞춘다
    if not q:
        return []
    books = _keyed(library_id)
    prefix = f"{_like(q)}%"
    stage = case(
        (_key(books.c.title_starts).like(prefix, escape="\\"), 1),
        (_any_prefix(books.c.title_starts, prefix), 2),
        (_any_prefix(books.c.author_starts, prefix), 3),
        else_=None,
    ).label("stage")
    rows = await session.execute(
        select(books.c.id, books.c.title, books.c.author)
        .where(stage.is_not(None))
        .order_by(stage, korean_order(books.c.title), books.c.id)
        .limit(min(limit, SUGGEST_LIMIT))
    )
    return [Suggestion(i, t, a) for i, t, a in rows.all()]


async def get_findable(session: AsyncSession, library_id: int, library_book_id: int) -> Candidate:
    """고른 책 확인. 그 기관의 찾을 수 있는 책이 아니면 NotFoundError다."""
    candidate = (await get_candidates(session, library_id, [library_book_id])).get(library_book_id)
    if candidate is None or not candidate.recommendable:
        raise NotFoundError(not_found_message(LABEL))
    return candidate


async def found_in_text(
    session: AsyncSession, library_id: int, text: str, *, limit: int = FOUND_LIMIT
) -> list[Candidate]:
    """문장 속 도서명. 도서명 전체가 문장에 들어 있거나, 한 글자 안팎의 차이로 들어 있는 책."""
    message, message_starts = jamo(text), jamo_starts(text)
    if not message:
        return []
    books = _keyed(library_id)
    title = _key(books.c.title_starts)
    long_enough = func.char_length(compact_sql(books.c.title)) >= FOUND_MIN_TITLE
    order = (func.char_length(title).desc(), korean_order(books.c.title), books.c.id)
    contained = (
        select(books.c.id)
        .where(long_enough, func.strpos(literal(message), title) > 0)
        .order_by(*order)
        .limit(limit)
    )
    ids = list(await session.scalars(contained))
    if not ids:
        n = func.char_length(title)
        score = _best(title, literal(message_starts, Starts), n, FOUND_THRESHOLD)
        scored = select(books.c.id, books.c.title, title.label("key"), score.label("score")).where(
            long_enough, func.char_length(title) >= FUZZY_MIN_JAMO
        )
        inner = scored.subquery()
        similar = (
            select(inner.c.id)
            .where(inner.c.score >= FOUND_THRESHOLD)
            .order_by(func.char_length(inner.c.key).desc(), korean_order(inner.c.title), inner.c.id)
            .limit(limit)
        )
        ids = list(await session.scalars(similar))
    candidates = await get_candidates(session, library_id, ids)
    return [candidates[i] for i in ids if i in candidates]
