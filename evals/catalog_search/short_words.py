"""바른 짧은 말 표: 바르게 친 한두 글자에 무관한 책이 섞이는 정도.

오타 표는 찾던 책이 나오는지만 잰다. 이 표는 바르게 친 말의 결과에 관계없는 책이 섞이는지를 본다.
무관한 책은 친 말이 표시 도서명·저자의 낱말 첫머리나 한 낱말 안에 온 글자로 들어 있지 않은 책이다.
찾기 코드(`lookup.py`)를 부르지 않고 글자 그대로 비교해 판단한다.
"""

import random
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from app.core.text import compact, strip_edition
from evals.catalog_search.metrics import TOP
from evals.catalog_search.queries import Book

WORDS_PER_KIND = 100
SHOWN_FIRST = 2  # 이용자 화면의 위 단 "이 책을 찾으시나요?"에 보이는 권수
TITLE_ONE, TITLE_TWO, AUTHOR_TWO = "도서명 한 글자", "도서명 두 글자", "저자 두 글자"
ROLE_WORDS = frozenset(
    [
        "지음",
        "옮김",
        "그림",
        "엮음",
        "감수",
        "사진",
        "원작",
        "공저",
        "편저",
        "기획",
        "편집",
        "역음",
        "글씨",
        "만화",
        "번역",
        "구성",
    ]
)
HEADER = (
    "| 바른 짧은 말 | 질의 | 앞 다섯 권 중 무관한 책 | 무관한 책이 있는 질의 "
    "| 앞 두 권에 무관한 책이 있는 질의 | 결과 없음 |"
)
_HANGUL = re.compile(r"[가-힣]+")


@dataclass(frozen=True)
class ShortWord:
    kind: str
    text: str


@dataclass(frozen=True)
class ShortOutcome:
    kind: str
    text: str
    ranked: tuple[int, ...]


@dataclass(frozen=True)
class ShortScore:
    kind: str
    count: int
    unrelated: float  # 앞 다섯 권에 나온 책 중 무관한 책
    mixed: float  # 앞 다섯 권에 무관한 책이 있는 질의
    mixed_first: float  # 앞 두 권에 무관한 책이 있는 질의
    empty: float


def _hangul(words: Sequence[str], length: int) -> set[str]:
    return {w for w in words if len(w) == length and _HANGUL.fullmatch(w)}


def pick_words(
    books: Sequence[Book], seed: int | str, size: int = WORDS_PER_KIND
) -> list[ShortWord]:
    """찾을 수 있는 책 전체에서 종류마다 `size`개까지 고른다. 책 순서와 상관없이 같다."""
    titles = [w for b in books for w in strip_edition(b.title).split()]
    authors = [w for b in books for w in re.split(r"[\s,/;·]+", b.author)]
    kinds = (
        (TITLE_ONE, _hangul(titles, 1)),
        (TITLE_TWO, _hangul(titles, 2)),
        (AUTHOR_TWO, _hangul(authors, 2) - ROLE_WORDS),
    )
    picked = []
    for kind, words in kinds:
        chosen = random.Random(f"{seed}-{kind}").sample(sorted(words), min(size, len(words)))
        picked += [ShortWord(kind, w) for w in sorted(chosen)]
    return picked


def related(word: str, title: str, author: str) -> bool:
    """친 말이 낱말 첫머리에서 시작하거나(다음 낱말로 이어져도 된다) 한 낱말 안에 있다."""
    key = compact(word)
    for field in (title, author):
        words = [compact(w) for w in strip_edition(field).split()]
        if any(key in w for w in words):
            return True
        if any("".join(words[i:]).startswith(key) for i in range(len(words))):
            return True
    return False


async def short_outcomes(
    words: Sequence[ShortWord], find: Callable[[str], Awaitable[Sequence[int]]]
) -> list[ShortOutcome]:
    return [ShortOutcome(w.kind, w.text, tuple(await find(w.text))) for w in words]


def short_scores(outcomes: Sequence[ShortOutcome], books: Sequence[Book]) -> list[ShortScore]:
    by_id = {b.library_book_id: b for b in books}
    scores = []
    for kind in (TITLE_ONE, TITLE_TWO, AUTHOR_TWO):
        items = [o for o in outcomes if o.kind == kind]
        if not items:
            continue
        wrong = [
            [not related(o.text, by_id[i].title, by_id[i].author) for i in o.ranked[:TOP]]
            for o in items
        ]
        n = len(items)
        shown = sum(len(w) for w in wrong)
        scores.append(
            ShortScore(
                kind=kind,
                count=n,
                unrelated=sum(sum(w) for w in wrong) / shown if shown else 0.0,
                mixed=sum(any(w) for w in wrong) / n,
                mixed_first=sum(any(w[:SHOWN_FIRST]) for w in wrong) / n,
                empty=sum(not o.ranked for o in items) / n,
            )
        )
    return scores


def short_table_lines(outcomes: Sequence[ShortOutcome], books: Sequence[Book]) -> list[str]:
    scores = short_scores(outcomes, books)
    if not scores:
        return []
    return [
        "바르게 친 한두 글자에 무관한 책이 섞인 정도(낮을수록 좋다):",
        "",
        HEADER,
        "|" + " --- |" * 6,
        *(
            f"| {s.kind} | {s.count} | {s.unrelated * 100:.1f}% | {s.mixed * 100:.1f}% "
            f"| {s.mixed_first * 100:.1f}% | {s.empty * 100:.1f}% |"
            for s in scores
        ),
    ]
