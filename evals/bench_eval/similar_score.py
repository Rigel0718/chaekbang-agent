"""비슷한 책 채점과 요약. DB와 LLM을 모르는 순수 함수다. 라벨 대상, 설정별 결과, 라벨만 읽는다.

- 설정마다 기관별 평균 nDCG@5와 앞 5권의 등급별 권수를 낸다. 이상적 순위는 그 기준 책의 라벨
  대상(설정들의 책을 합친 것) 전체로 만든다.
- 첫 설정이 기준이다. 나머지 설정은 기준 책별 차이로 이김·비김·짐과 평균 차이의 95% 구간을 낸다
  (`evals/recommendation/metrics.py`).
- 라벨 없는 책이 있으면 점수를 내지 않는다(`unlabeled`만 센다).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from evals.bench_eval.common import LIBRARY_NAMES
from evals.bench_eval.fit_score import REDO_RATIO, SAMPLE_SIZE
from evals.recommendation.labels import GRADES, Labels
from evals.recommendation.metrics import TOP, Comparison, compare, mean, ndcg
from evals.recommendation.sample import sample_line, sample_stats

Results = Mapping[str, Mapping[str, Sequence[Mapping[str, Any]]]]  # 항목 id → 설정 → 책들


@dataclass(frozen=True)
class ItemScore:
    code: str
    id: str
    title: str  # 기준 책 도서명
    child: bool
    ndcg: dict[str, float]  # 설정 → nDCG@5
    grades: dict[str, list[int]]  # 설정 → 앞 5권의 등급, 순위대로


@dataclass(frozen=True)
class Part:
    """기관 하나, 또는 두 기관 합."""

    code: str
    items: int
    ndcg: dict[str, float]
    grades: dict[str, dict[int, int]]  # 설정 → 등급 → 권수
    versus: dict[str, Comparison]  # 기준이 아닌 설정 → 기준과 비교


@dataclass(frozen=True)
class Report:
    settings: list[str]
    scores: list[ItemScore]
    libraries: list[Part]
    total: Part | None
    unlabeled: int
    sample_line: str
    redo: bool


def item_score(
    item: Mapping[str, Any],
    ranked: Mapping[str, Sequence[Mapping[str, Any]]],
    labels: Mapping[str, int],
) -> ItemScore:
    labeled = [labels[key] for key in item["books"]]
    grades = {name: [labels[row["key"]] for row in rows][:TOP] for name, rows in ranked.items()}
    return ItemScore(
        code=item["code"],
        id=item["id"],
        title=item["bases"][0]["title"],
        child=item["children_expected"],
        ndcg={name: ndcg(part, labeled) for name, part in grades.items()},
        grades=grades,
    )


def part(code: str, scores: Sequence[ItemScore], settings: Sequence[str]) -> Part:
    values = {name: [s.ndcg[name] for s in scores] for name in settings}
    counts = {}
    for name in settings:
        all_grades = [grade for s in scores for grade in s.grades[name]]
        counts[name] = {g: all_grades.count(g) for g in sorted(GRADES, reverse=True)}
    base, *others = settings
    return Part(
        code=code,
        items=len(scores),
        ndcg={name: mean(values[name]) for name in settings},
        grades=counts,
        versus={name: compare(values[base], values[name]) for name in others},
    )


def build(items: Sequence[Mapping[str, Any]], results: Results, labels: Labels) -> Report:
    pairs = {(item["id"], key) for item in items for key in item["books"]}
    unlabeled = sum(labels.grade(item_id, key) is None for item_id, key in pairs)
    settings = list(results[items[0]["id"]]) if items else []
    line = sample_line(labels, SAMPLE_SIZE, pairs)
    stats = sample_stats(labels, SAMPLE_SIZE, pairs)
    redo = bool(stats["size"]) and stats["changed"] >= REDO_RATIO * stats["size"]
    if unlabeled or not items:
        return Report(settings, [], [], None, unlabeled, line, redo)
    scores = [item_score(i, results[i["id"]], labels.grades(i["id"])) for i in items]
    codes = list(dict.fromkeys(s.code for s in scores))
    return Report(
        settings=settings,
        scores=scores,
        libraries=[part(c, [s for s in scores if s.code == c], settings) for c in codes],
        total=part("합계", scores, settings),
        unlabeled=0,
        sample_line=line,
        redo=redo,
    )


def _versus(c: Comparison | None) -> str:
    if c is None:
        return "기준 | -"
    return f"{c.wins}·{c.ties}·{c.losses} | {c.mean_diff:+.3f} [{c.low:+.3f}, {c.high:+.3f}]"


def summary(run: str, report: Report) -> str:
    lines: list[str] = []
    if report.redo:
        lines += ["**기준 다시 맞추기**: 사람이 표본의 30% 이상을 고쳤다. 점수를 쓰지 않는다.", ""]
    lines += [
        f"벤치 비슷한 책 어울림. 실행 {run}",
        "",
        report.sample_line,
        "- nDCG@5의 이상적 순위는 설정들의 책을 합친 라벨 대상 안에서만 만든다.",
        "",
        "| 기관 | 설정 | 기준 책 | nDCG@5 | 등급 2/1/0 | 이김·비김·짐 | 평균 차이 [95% 구간] |",
        "| --- | --- | ---: | ---: | --- | --- | --- |",
    ]
    for p in (*report.libraries, *([report.total] if report.total else [])):
        for name in report.settings:
            lines.append(
                f"| {LIBRARY_NAMES.get(p.code, p.code)} | {name} | {p.items} | {p.ndcg[name]:.3f} "
                f"| {'/'.join(map(str, p.grades[name].values()))} "
                f"| {_versus(p.versus.get(name))} |"
            )
    lines += [
        "",
        "| 항목 | 기준 책 | " + " | ".join(f"{n} nDCG@5 (등급)" for n in report.settings) + " |",
        "|" + " --- |" * (2 + len(report.settings)),
    ]
    for s in report.scores:
        cells = [f"{s.ndcg[n]:.3f} ({''.join(map(str, s.grades[n]))})" for n in report.settings]
        child = " [어린이]" if s.child else ""
        lines.append(f"| {s.id} | {s.title}{child} | {' | '.join(cells)} |")
    return "\n".join(lines) + "\n"
