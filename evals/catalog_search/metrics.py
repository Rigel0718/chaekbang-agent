"""검색 평가 지표: 1위 적중, 5위 안 적중, MRR(찾는 책 순위의 역수 평균), 찾음 비율, 오탐 비율.

`summarize`는 질의를 만든 책 한 권만 정답으로 본다. 오타 질의는 같은 낱말이 든 책이 많으면 정답이
하나가 아니므로, 오타를 내기 전 낱말이 도서명에 든 책을 모두 정답(정답 묶음)으로 보는 표를 따로
낸다(`typo_scores`). 정답 묶음은 도서명만 보고 구하고 검색 결과를 쓰지 않는다.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.core.text import compact

TOP = 5
TYPO_KIND_ORDER = ("vowel", "final", "key")
LENGTHS = ("2글자 이하", "3글자", "4글자", "5글자 이상")


@dataclass(frozen=True)
class Outcome:
    kind: str
    text: str
    target: int | None
    ranked: tuple[int, ...]  # 결과 순서대로의 기관 도서 id
    base: str | None = None  # 오타를 내기 전 낱말. 오타 질의에만 있다


@dataclass(frozen=True)
class Score:
    kind: str
    count: int
    hit1: float
    hit5: float
    mrr: float
    found: float  # 찾는 책이 결과 어딘가에 있는 비율(자동완성 8개, 찾은 책 3권)
    any_rate: float  # 결과가 하나라도 있는 비율(오탐 문장은 낮아야 한다)


def rank(target: int | None, ranked: Sequence[int]) -> int | None:
    """1부터 센 순위. 없으면 None."""
    if target is None:
        return None
    return ranked.index(target) + 1 if target in ranked else None


def summarize(outcomes: Sequence[Outcome]) -> list[Score]:
    kinds: dict[str, list[Outcome]] = {}
    for outcome in outcomes:
        kinds.setdefault(outcome.kind, []).append(outcome)
    scores = []
    for kind, items in kinds.items():
        ranks = [rank(o.target, o.ranked) for o in items]
        n = len(items)
        scores.append(
            Score(
                kind=kind,
                count=n,
                hit1=sum(r == 1 for r in ranks) / n,
                hit5=sum(r is not None and r <= 5 for r in ranks) / n,
                mrr=sum(1 / r for r in ranks if r is not None) / n,
                found=sum(r is not None for r in ranks) / n,
                any_rate=sum(bool(o.ranked) for o in items) / n,
            )
        )
    return scores


def misses(outcomes: Sequence[Outcome], limit: int = 5) -> list[Outcome]:
    """5위 안에 들지 못한 질의(찾는 책이 있는 경우). 원인을 볼 때 쓴다."""
    missed = [o for o in outcomes if o.target is not None and (rank(o.target, o.ranked) or 99) > 5]
    return missed[:limit] if limit else missed


@dataclass(frozen=True)
class TypoScore:
    label: str
    count: int
    hit1: float  # 1위가 정답 묶음의 책
    hit5: float  # 5위 안에 정답 묶음의 책이 하나라도
    fill: float  # 5위 안의 정답 수 / min(5, 정답 묶음의 크기)
    target_hit5: float  # 질의를 만든 책 한 권이 5위 안


@dataclass(frozen=True)
class TypoMiss:
    kind: str
    base: str
    text: str
    target: int | None
    answers: int  # 정답 묶음의 크기
    ranked: tuple[int, ...]


def title_keys(titles: Mapping[int, str]) -> dict[int, str]:
    return {i: compact(title) for i, title in titles.items()}


def answer_set(base: str, keys: Mapping[int, str]) -> frozenset[int]:
    """치려던 낱말이 도서명에 든 책. `keys`는 그 기관의 찾을 수 있는 책 전체의 `title_keys`다."""
    word = compact(base)
    return frozenset(i for i, key in keys.items() if word in key)


def length_label(base: str) -> str:
    return LENGTHS[min(max(len(compact(base)), 2), 5) - 2]


def _typos(
    outcomes: Sequence[Outcome], keys: Mapping[int, str]
) -> list[tuple[Outcome, str, frozenset[int]]]:
    return [(o, o.base, answer_set(o.base, keys)) for o in outcomes if o.base is not None]


def typo_scores(outcomes: Sequence[Outcome], titles: Mapping[int, str]) -> list[TypoScore]:
    """오타 질의만 전체, 종류별, 낱말 길이별로 잰다. 질의가 없는 줄은 내지 않는다."""
    typos = _typos(outcomes, title_keys(titles))
    groups = [("전체", typos)]
    groups += [(kind, [t for t in typos if t[0].kind == kind]) for kind in TYPO_KIND_ORDER]
    groups += [(label, [t for t in typos if length_label(t[1]) == label]) for label in LENGTHS]
    scores = []
    for label, items in groups:
        if not items:
            continue
        n = len(items)
        tops = [(len(answers & set(o.ranked[:TOP])), len(answers)) for o, _, answers in items]
        scores.append(
            TypoScore(
                label=label,
                count=n,
                hit1=sum(bool(o.ranked) and o.ranked[0] in answers for o, _, answers in items) / n,
                hit5=sum(hits > 0 for hits, _ in tops) / n,
                fill=sum(hits / min(TOP, size) for hits, size in tops if size) / n,
                target_hit5=sum(o.target in o.ranked[:TOP] for o, _, _ in items) / n,
            )
        )
    return scores


def typo_misses(outcomes: Sequence[Outcome], titles: Mapping[int, str]) -> list[TypoMiss]:
    """정답 묶음의 책이 5위 안에 하나도 없는 오타 질의."""
    return [
        TypoMiss(o.kind, base, o.text, o.target, len(answers), o.ranked)
        for o, base, answers in _typos(outcomes, title_keys(titles))
        if not answers & set(o.ranked[:TOP])
    ]


def typo_in_titles(outcomes: Sequence[Outcome], titles: Mapping[int, str]) -> int:
    """오타 낸 글자가 그대로 다른 도서명에 든 질의 수(`당신` → `강신`과 `강신주의 감정수업`)."""
    keys = title_keys(titles).values()
    return sum(any(compact(o.text) in key for key in keys) for o in outcomes if o.base is not None)
