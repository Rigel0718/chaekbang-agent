"""어울림 채점과 요약. DB와 LLM을 모르는 순수 함수다. 라벨 대상(`pool.json`)과 라벨만 읽는다.

- 카드와, 처음 책을 낸 tool 결과의 앞 5권을 Hit@5·Recall@5·nDCG@5로 잰다(대화 추천 평가의
  `score_keys` 그대로). 일반 주제는 일반 책 안에서만 다시 찾은 앞 5권을 참고로 함께 잰다.
- 카드가 없으면 세 지표 모두 0이다. 라벨 없는 책은 0으로 센다.
- 위 세 지표는 맞지 않는 책이 카드 끝에 더 들어가도 거의 떨어지지 않는다. 그래서 카드 수와 등급을
  따로 센다(`picks`). 맞는 책은 그 항목의 모든 tool 결과에서 등급 2인 책이다.
- 어린이 책 비율은 어린이 요청이 아닌 모든 항목("아무거나" 포함)에서 겹친 책을 한 번만 세어 낸다.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from evals.bench_eval.common import LIBRARY_NAMES
from evals.conversation.score import Score, score_keys
from evals.recommendation.labels import GRADES, Labels
from evals.recommendation.metrics import TOP, mean
from evals.recommendation.sample import sample_line, sample_stats

SAMPLE_SIZE = 24  # 사람이 보는 고정 표본(약 15분)
REDO_RATIO = 0.3  # 표본의 이만큼 이상을 고치면 점수를 쓰지 않는다
ALL = "전체"
GENERAL_TOPIC = "일반 주제"
CHILDREN = "어린이 주제·요청"
SIMILAR_GENERAL = "비슷한 책(일반)"
SIMILAR_CHILDREN = "비슷한 책(어린이)"
FIT = 2  # 맞는 책의 등급
ENOUGH = 4  # 맞는 책이 이만큼이면 카드도 이만큼 나와야 한다
GROUPS = (GENERAL_TOPIC, CHILDREN, SIMILAR_GENERAL, SIMILAR_CHILDREN)


def group_of(item: Mapping[str, Any]) -> str | None:
    """채점 묶음. "아무거나"는 채점하지 않아 None이다."""
    if item["set_name"] == "anything":
        return None
    if item["set_name"] == "similar":
        return SIMILAR_CHILDREN if item["children_expected"] else SIMILAR_GENERAL
    return CHILDREN if item["children_expected"] else GENERAL_TOPIC


@dataclass(frozen=True)
class ItemScore:
    code: str
    id: str
    text: str
    group: str
    cards: Score
    tool: Score
    general: Score | None  # 일반 책 안에서만 찾은 앞 5권(일반 주제만)
    card_grades: list[int]  # 카드마다의 등급, 라벨 없는 책은 0
    fit_books: int  # 모든 tool 결과의 맞는 책 수(겹친 책은 한 번)


@dataclass(frozen=True)
class Picks:
    """카드 수와 등급. 모두 수라서 여러 실행을 더해 읽을 수 있다."""

    cards: int
    grades: dict[int, int]  # 등급별 카드 수
    enough: int  # 맞는 책이 4권 이상인 항목
    enough_shown: int  # 그중 카드가 4장 이상인 항목
    few: int  # 맞는 책이 3권 이하인 항목
    few_unfit: int  # 그 항목들의 등급 0·1 카드
    sizes: dict[int, int]  # 카드 수별 항목 수


@dataclass(frozen=True)
class Share:
    """일반 요청 항목의 어린이 도서 수 / 책 수."""

    code: str
    id: str
    text: str
    found_child: int
    found: int
    card_child: int
    cards: int


@dataclass(frozen=True)
class Report:
    scores: list[ItemScore]
    shares: list[Share]
    unlabeled: int
    grades: dict[int, int]
    by: dict[str, int]
    sample_line: str
    redo: bool


def item_score(item: Mapping[str, Any], labels: Mapping[str, int]) -> ItemScore:
    first = next((part for part in item["tools"] if part), [])
    general = item["general"][0] if item["general"] else None
    return ItemScore(
        code=item["code"],
        id=item["id"],
        text=item["text"],
        group=group_of(item) or "",
        cards=score_keys(item["cards"], labels),
        tool=score_keys(first[:TOP], labels),
        general=score_keys(general[:TOP], labels) if general is not None else None,
        card_grades=[labels.get(key, 0) for key in item["cards"]],
        fit_books=sum(labels.get(key) == FIT for key in {k for p in item["tools"] for k in p}),
    )


def picks(scores: Sequence[ItemScore]) -> Picks:
    grades = [grade for s in scores for grade in s.card_grades]
    enough = [s for s in scores if s.fit_books >= ENOUGH]
    few = [s for s in scores if s.fit_books < ENOUGH]
    sizes = [len(s.card_grades) for s in scores]
    return Picks(
        cards=len(grades),
        grades={g: grades.count(g) for g in sorted(GRADES, reverse=True)},
        enough=len(enough),
        enough_shown=sum(len(s.card_grades) >= ENOUGH for s in enough),
        few=len(few),
        few_unfit=sum(grade != FIT for s in few for grade in s.card_grades),
        sizes={n: sizes.count(n) for n in range(TOP + 1)},
    )


def share(item: Mapping[str, Any]) -> Share:
    found = {key for part in item["tools"] for key in part}
    child = {key for key, book in item["books"].items() if book["child"]}
    return Share(
        code=item["code"],
        id=item["id"],
        text=item["text"],
        found_child=len(found & child),
        found=len(found),
        card_child=sum(key in child for key in item["cards"]),
        cards=len(item["cards"]),
    )


def build(items: Sequence[Mapping[str, Any]], labels: Labels) -> Report:
    targets = [item for item in items if item["scored"]]
    pairs = {(item["id"], key) for item in targets for key in item["books"]}
    grades = dict.fromkeys(GRADES, 0)
    by: dict[str, int] = {}
    unlabeled = 0
    for item_id, key in pairs:
        grade = labels.grade(item_id, key)
        if grade is None:
            unlabeled += 1
            continue
        grades[grade] += 1
        who = labels.labeler(item_id, key) or ""
        by[who] = by.get(who, 0) + 1
    stats = sample_stats(labels, SAMPLE_SIZE, pairs)
    return Report(
        scores=[item_score(item, labels.grades(item["id"])) for item in targets],
        shares=[share(item) for item in items if not item["children_expected"]],
        unlabeled=unlabeled,
        grades=grades,
        by=dict(sorted(by.items())),
        sample_line=sample_line(labels, SAMPLE_SIZE, pairs),
        redo=bool(stats["size"]) and stats["changed"] >= REDO_RATIO * stats["size"],
    )


def _mean(scores: Sequence[Score]) -> str:
    return " | ".join(f"{mean([getattr(s, m) for s in scores]):.3f}" for m in _METRICS)


_METRICS = ("hit", "recall", "ndcg")


def _table(scores: Sequence[ItemScore]) -> list[str]:
    lines = [
        "| 묶음 | 항목 | 카드 Hit@5 | 카드 Recall@5 | 카드 nDCG@5 | tool 앞 5권 Hit@5 | Recall@5 "
        "| nDCG@5 | 카드 없음 |",
        "|" + " --- |" * 9,
    ]
    for name in (ALL, *GROUPS):
        rows = [s for s in scores if name in (ALL, s.group)]
        if rows:
            lines.append(
                f"| {name} | {len(rows)} | {_mean([s.cards for s in rows])} "
                f"| {_mean([s.tool for s in rows])} | {sum(not s.cards.count for s in rows)} |"
            )
    return lines


def _ratio(n: int, total: int) -> str:
    return f"{n}/{total}({n / total:.0%})" if total else f"{n}/{total}(-)"


def _picks_lines(scores: Sequence[ItemScore]) -> list[str]:
    lines = [
        "### 카드 수와 등급",
        "",
        f"맞는 책은 그 항목의 모든 tool 결과에서 등급 {FIT}인 책이다. "
        "여러 실행은 수를 더해 읽는다.",
        "",
        f"| 기관 | 카드 | 등급 2/1/0 | 등급 2 비율 | 맞는 책 {ENOUGH}권 이상인 항목 중 카드 "
        f"{ENOUGH}장 이상 | 맞는 책 {ENOUGH - 1}권 이하인 항목의 등급 0·1 카드 "
        "| 카드 0·1·2·3·4·5장 항목 |",
        "|" + " --- |" * 7,
    ]
    codes = list(dict.fromkeys(s.code for s in scores))
    rows = [(LIBRARY_NAMES.get(c, c), [s for s in scores if s.code == c]) for c in codes]
    for name, part in (*rows, ("합계", scores)):
        p = picks(part)
        mean_unfit = f"{p.few_unfit / p.few:.2f}" if p.few else "-"
        lines.append(
            f"| {name} | {p.cards} | {'/'.join(map(str, p.grades.values()))} "
            f"| {_ratio(p.grades[FIT], p.cards)} | {_ratio(p.enough_shown, p.enough)} "
            f"| {p.few_unfit}장/{p.few}항목({mean_unfit}) "
            f"| {'·'.join(map(str, p.sizes.values()))} |"
        )
    return lines


def _share_lines(shares: Sequence[Share]) -> list[str]:
    lines = [
        "일반 요청의 어린이 책(겹친 책은 한 번만 셈, 규칙 위반 아님):",
        "",
        "| 항목 | 문장 | 후보 | 카드 |",
        "| --- | --- | --- | --- |",
    ]
    lines += [
        f"| {s.id} | {s.text} | {s.found_child}/{s.found} | {s.card_child}/{s.cards} |"
        for s in shares
    ]
    lines.append(
        f"| 합계 | | {sum(s.found_child for s in shares)}/{sum(s.found for s in shares)} "
        f"| {sum(s.card_child for s in shares)}/{sum(s.cards for s in shares)} |"
    )
    return lines


def summary(run: str, report: Report) -> str:
    lines: list[str] = []
    if report.unlabeled:
        lines += [f"**라벨 보충 전**: 라벨 없는 책 {report.unlabeled}권(0으로 셈).", ""]
    if report.redo:
        lines += ["**기준 다시 맞추기**: 사람이 표본의 30% 이상을 고쳤다. 점수를 쓰지 않는다.", ""]
    lines += [
        f"벤치 대화 추천 어울림. 실행 {run}",
        "",
        f"- 라벨: 등급별 {report.grades}, 단 쪽별 {report.by}",
        report.sample_line,
        "- Recall@5는 라벨을 단 책 안에서만 계산했다. 소장 도서 전체 기준이 아니다.",
        "- 한 번 실행한 결과다. 작은 차이는 읽지 않고, 같은 라벨에서 버전끼리 비교할 때만 쓴다.",
        "",
        *_picks_lines(report.scores),
        "",
    ]
    for code in dict.fromkeys(s.code for s in report.scores):
        scores = [s for s in report.scores if s.code == code]
        lines += [f"### {LIBRARY_NAMES.get(code, code)} `{code}`", "", *_table(scores), ""]
        general = [s.general for s in scores if s.general is not None]
        if general:
            lines += [
                f"참고: 일반 주제 {len(general)}개를 일반 책 안에서만 찾은 앞 5권 "
                f"Hit@5 | Recall@5 | nDCG@5 = {_mean(general)}",
                "",
            ]
        lines += ["| 항목 | 문장 | 카드 nDCG@5 | tool nDCG@5 | 일반 책만 |", "|" + " --- |" * 5]
        for s in scores:
            ref = f"{s.general.ndcg:.3f}" if s.general is not None else "-"
            lines.append(f"| {s.id} | {s.text} | {s.cards.ndcg:.3f} | {s.tool.ndcg:.3f} | {ref} |")
        lines += ["", *_share_lines([s for s in report.shares if s.code == code]), ""]
    return "\n".join(lines)
