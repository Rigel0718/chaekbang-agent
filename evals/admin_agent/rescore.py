"""저장된 평가 실행을 지금 채점으로 다시 판정한다. LLM과 DB를 쓰지 않고 실행 폴더를 바꾸지 않는다.

    uv run python -m evals.admin_agent.rescore evals/admin_agent/data/runs/<실행>

라벨은 지금 시나리오(`scenarios.py`)의 것을 쓴다. 기대 호출에 기간이 있는 시나리오만 파일에 저장된
그때의 기대 호출을 쓴다. 기간 입력의 모양과 "최근 3개월"의 뜻이 admin v11에서 바뀌어, 지금 라벨로
재면 그때 맞은 답이 틀린 것이 되기 때문이다.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any

from evals.admin_agent.__main__ import METRIC_NAMES, METRICS
from evals.admin_agent.scenarios import SCENARIOS, Call, Scenario
from evals.admin_agent.score import Score, ToolCallRecord, TurnRecord, score

PERIOD_KEYS = {"period", "month"}


@dataclass(frozen=True)
class Rescored:
    id: str
    then: Score
    now: Score
    saved: dict[str, Any]  # 결과 파일 그대로
    old_label: bool  # 파일에 저장된 그때의 기대 호출로 채점했다


def _turn(saved: dict[str, Any]) -> TurnRecord:
    """파일의 턴. JSON은 id 열쇠를 문자열로 바꾸므로 정수로 되돌린다."""
    values = {f.name: saved[f.name] for f in fields(TurnRecord) if f.name in saved}
    values["earlier"] = [_turn(t) for t in saved.get("earlier", [])]
    values["calls"] = [ToolCallRecord(**c) for c in saved["calls"]]
    for name in ("action_states", "batch_states"):
        values[name] = {int(k): v for k, v in saved.get(name, {}).items()}
    return TurnRecord(**values)


def _has_period(call: dict[str, Any]) -> bool:
    return bool(call.get("period") or PERIOD_KEYS & set(call["args"]))


def _labelled(scenario: Scenario, expected: dict[str, Any]) -> Scenario:
    saved = expected["calls"]
    if not any(_has_period(c) for options in saved for c in options):
        return scenario
    return replace(scenario, calls=tuple(tuple(Call(**c) for c in o) for o in saved))


def rescore(folder: Path) -> list[Rescored]:
    """실행 폴더의 시나리오 파일을 차례로 다시 채점한다. 지금 없는 시나리오는 뺀다."""
    current = {s.id: s for s in SCENARIOS}
    rows = []
    for path in sorted(folder.glob("*.json")):
        saved = json.loads(path.read_text(encoding="utf-8"))
        scenario = current.get(saved["id"])
        if scenario is None:
            print(f"지금 없는 시나리오라 뺌: {saved['id']}", file=sys.stderr)
            continue
        label = _labelled(scenario, saved["expected"])
        now = score(label, _turn(saved["turn"]))
        then = Score(**saved["score"])
        rows.append(Rescored(saved["id"], then, now, saved, label is not scenario))
    return rows


def _mark(ok: bool) -> str:
    return "맞음" if ok else "틀림"


def _why(result: Score) -> str:
    notes = {
        "빠진 호출": result.missing_calls,
        "빠진 값": result.missing_say,
        "결과에 없는 숫자": result.invented,
        "없어야 할 값": result.present_absent,
        "초안": result.draft_notes,
    }
    return "; ".join(f"{name} {value}" for name, value in notes.items() if value)


def report(rows: Sequence[Rescored]) -> list[str]:
    total = len(rows)

    def line(name: str, then: int, now: int) -> str:
        return f"- {name}: {now}/{total} (그때 {then}/{total})"

    lines = [
        line(
            METRIC_NAMES[m],
            sum(getattr(r.then, m) for r in rows),
            sum(getattr(r.now, m) for r in rows),
        )
        for m in METRICS
    ]
    lines.append(
        line("모두 맞음", sum(r.then.passed for r in rows), sum(r.now.passed for r in rows))
    )
    lines += ["", "판정이 바뀐 시나리오"]
    changed = []
    for r in rows:
        names = [METRIC_NAMES[m] for m in METRICS if getattr(r.then, m) != getattr(r.now, m)]
        if names:
            why = _why(r.now)
            changed.append(
                f"- {r.id}: {_mark(r.then.passed)} → {_mark(r.now.passed)} ({', '.join(names)})"
                + (f" {why}" if why else "")
            )
    lines += changed or ["- 없음"]
    wrong = [
        f"- {r.id}: {_why(r.now) or '못 하는 분석 분류나 말투'}" for r in rows if not r.now.passed
    ]
    return [*lines, "", "지금 틀린 시나리오", *(wrong or ["- 없음"])]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.admin_agent.rescore")
    parser.add_argument("folder", type=Path, help="data/runs/ 아래의 실행 폴더")
    folder = parser.parse_args(argv).folder
    rows = rescore(folder) if folder.is_dir() else []
    if not rows:
        print(f"다시 채점할 결과 파일이 없습니다: {folder}", file=sys.stderr)
        return 1
    print("\n".join([f"다시 채점: {folder.name} (LLM 호출 없음)", "", *report(rows)]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
