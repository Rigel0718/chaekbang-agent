"""저장된 평가 실행을 Langfuse에 올려 프롬프트 버전을 나란히 본다. LLM과 DB를 쓰지 않는다.

    uv run python -m evals.admin_agent.langfuse_upload <실행 폴더> ...
    uv run --group langfuse python -m evals.admin_agent.langfuse_upload <실행 폴더> ... --upload

앞은 미리 보기이고 아무것도 보내지 않는다.

가상 평가 기관으로 돌린 실행(`data/runs` 바로 아래)만 받는다. 벤치와 AI 사서 대화 평가에는 실제
서지가 있어 밖으로 보내지 않는다. 시나리오는 데이터셋 항목, 실행 하나는 실험 하나다. 점수는 지금
채점으로 다시 잰 값이고(`rescore.py`), 그때 판정은 결과의 `then`에 둔다.

SDK는 전송이 실패해도 오류를 내지 않는다. 그래서 보낸 뒤 실험을 다시 읽어 수를 맞춰 본다.
"""

import argparse
import re
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.core.config import Settings, get_settings
from evals.admin_agent.__main__ import METRIC_NAMES, METRICS, RUNS_DIR, expected_record
from evals.admin_agent.rescore import Rescored, rescore
from evals.admin_agent.scenarios import SCENARIOS
from evals.admin_agent.score import Score

DATASET = "admin-agent"
PASSED = "passed"
SCORE_NAMES = (*METRICS, PASSED)
# 시나리오 하나의 사용 단위: trace 1, SDK가 만드는 기록 4, 토큰 기록 1, 점수. 여기에 tool 호출 수
BASE_UNITS = 6 + len(SCORE_NAMES)
VISIBLE_DAYS = 30  # 무료 요금제에서 볼 수 있는 기간
POLL_SECONDS = 5  # 조회 API는 분당 30번까지다
POLL_TRIES = 24
PAGE = 100  # 조회 API의 한 쪽 최대 항목 수

_STAMP = re.compile(r"^\d{8}-\d{6}")
_HEAD = re.compile(r"^모델: (?P<model>[^,]+), 프로필: admin (?P<profile>v\d+),")
_SUFFIX = re.compile(r"^[a-z0-9-]+$")


class UploadError(Exception):
    """보낼 수 없거나 보낸 결과가 맞지 않음. 문구를 그대로 보여 준다."""


@dataclass(frozen=True)
class Run:
    name: str  # 실험 이름
    folder: str
    profile: str
    model: str
    rows: dict[str, Rescored]  # 시나리오 id → 다시 채점한 결과

    @property
    def units(self) -> int:
        return sum(BASE_UNITS + len(tool_calls(r)) for r in self.rows.values())


# ---- 올릴 모양 (SDK를 모른다) ----


def read_run(folder: Path, suffix: str | None = None, runs_dir: Path = RUNS_DIR) -> Run:
    path = folder.resolve()
    if not path.is_dir() or path.parent != runs_dir.resolve():
        raise UploadError(
            f"운영 에이전트 평가의 실행 폴더({runs_dir} 바로 아래)가 아닙니다: {folder}"
        )
    stamp = _STAMP.match(path.name)
    summary = path / "summary.md"
    head = _HEAD.match(summary.read_text(encoding="utf-8")) if summary.is_file() else None
    if stamp is None or head is None:
        raise UploadError(f"실행 시각이나 프로필 버전을 읽을 수 없습니다: {folder}")
    rows = {r.id: r for r in rescore(path)}
    if not rows:
        raise UploadError(f"올릴 시나리오가 없습니다: {folder}")
    name = "-".join(filter(None, ("admin", head["profile"], stamp[0], suffix)))
    return Run(name, path.name, head["profile"], head["model"], rows)


def item_id(scenario_id: str) -> str:
    return f"{DATASET}:{scenario_id}"


def item_fields(row: Rescored) -> dict[str, Any]:
    """데이터셋 항목. 실행마다 다른 값은 넣지 않는다(다시 올리면 덮어쓴다)."""
    [scenario] = [s for s in SCENARIOS if s.id == row.id]
    return {
        "id": item_id(row.id),
        "input": {"before": list(scenario.before), "question": scenario.question},
        "expected_output": expected_record(scenario),
        "metadata": {"scenario": row.id, "traces": list(scenario.traces)},
    }


def tool_calls(row: Rescored) -> list[dict[str, Any]]:
    """앞 질문의 턴부터 부른 순서대로."""
    turn = row.saved["turn"]
    return [call for t in (*turn.get("earlier", []), turn) for call in t["calls"]]


def output(row: Rescored) -> dict[str, Any]:
    turn = row.saved["turn"]
    return {
        "message": turn["message"],
        "unsupported": turn["unsupported"],
        "status": turn["status"],
        "then": {
            **{m: getattr(row.then, m) for m in METRICS},
            PASSED: row.then.passed,
            "old_label": row.old_label,
        },
    }


def _reasons(now: Score) -> dict[str, str]:
    notes = {
        "tool_ok": {"빠진 호출": now.missing_calls},
        "numbers_ok": {
            "빠진 값": now.missing_say,
            "결과에 없는 숫자": now.invented,
            "없어야 할 값": now.present_absent,
        },
        "draft_ok": {"초안": now.draft_notes},
    }
    return {
        metric: "; ".join(f"{name} {value}" for name, value in found.items() if value)
        for metric, found in notes.items()
    }


def scores(row: Rescored) -> list[dict[str, Any]]:
    reasons = _reasons(row.now)
    return [
        {
            "name": name,
            "value": int(getattr(row.now, name)),
            "data_type": "BOOLEAN",
            "comment": reasons.get(name) or None,
        }
        for name in SCORE_NAMES
    ]


# ---- 미리 보기 ----


def preview(runs: Sequence[Run]) -> list[str]:
    lines = [
        f"- {run.name}: 시나리오 {len(run.rows)}개, "
        f"모두 맞음 {sum(r.now.passed for r in run.rows.values())}개"
        for run in runs
    ]
    lines.append(f"보낼 단위는 약 {sum(run.units for run in runs):,}개입니다.")
    if len(runs) > 1:
        lines += ["", *comparison(runs)]
    return lines


def comparison(runs: Sequence[Run]) -> list[str]:
    """실행마다 시나리오 수가 달라 모든 실행에 있는 것만 센다."""
    common = set.intersection(*(set(run.rows) for run in runs))
    lines = [
        f"공통 시나리오 {len(common)}개에서 맞은 수",
        "",
        "| 실험 | " + " | ".join([*METRIC_NAMES.values(), "모두 맞음"]) + " |",
        "| --- |" + " --- |" * len(SCORE_NAMES),
    ]
    for run in runs:
        counts = [sum(getattr(run.rows[i].now, name) for i in common) for name in SCORE_NAMES]
        lines.append(f"| {run.name} | " + " | ".join(map(str, counts)) + " |")
    return lines


# ---- 보내기 ----


def connect(settings: Settings) -> Any:
    keys = {
        "LANGFUSE_PUBLIC_KEY": settings.langfuse_public_key,
        "LANGFUSE_SECRET_KEY": settings.langfuse_secret_key,
    }
    missing = [name for name, key in keys.items() if not (key and key.get_secret_value())]
    if missing:
        raise UploadError(f".env에 키가 없습니다: {', '.join(missing)}")
    try:
        from langfuse import Langfuse
    except ImportError as exc:
        raise UploadError("uv run --group langfuse 로 실행해 주세요.") from exc

    public, secret = (key.get_secret_value() for key in keys.values())
    return Langfuse(public_key=public, secret_key=secret, base_url=settings.langfuse_base_url)


def upload(client: Any, runs: Sequence[Run], *, wait: Callable[[float], None] = time.sleep) -> None:
    """실행을 차례로 올리고, 하나를 보낼 때마다 다시 읽어 확인한다."""
    since = datetime.now(UTC) - timedelta(days=VISIBLE_DAYS)
    waiting = []
    for run in runs:
        if client.api.experiments.list(from_start_time=since, name=run.name).data:
            print(f"이미 있는 실험이라 건너뜀: {run.name}")
        else:
            waiting.append(run)
    if not waiting:
        return
    client.create_dataset(name=DATASET, description="운영 에이전트 평가 시나리오(가상 기관)")
    for row in {i: r for run in waiting for i, r in run.rows.items()}.values():
        client.create_dataset_item(dataset_name=DATASET, **item_fields(row))
    items = {item.id: item for item in client.get_dataset(DATASET).items}
    for run in waiting:
        started = datetime.now(UTC) - timedelta(minutes=5)  # 시계가 조금 달라도 찾도록
        result = _send(client, run, [items[item_id(i)] for i in run.rows])
        _confirm(client, run, result.experiment_id, started, wait)
        print(f"올림: {run.name} (시나리오 {len(run.rows)}개) {result.experiment_url}")


def _send(client: Any, run: Run, items: list[Any]) -> Any:
    def task(*, item: Any, **_: Any) -> dict[str, Any]:
        row = run.rows[item.metadata["scenario"]]
        for call in tool_calls(row):
            with client.start_as_current_observation(
                name=call["name"],
                as_type="tool",
                input=call["args"],
                level="ERROR" if call["is_error"] else "DEFAULT",
            ) as record:
                record.update(output=call["result"])
        turn = row.saved["turn"]
        usage = {"input": turn["input_tokens"], "output": turn["output_tokens"]}
        with client.start_as_current_observation(
            name="llm-total", as_type="generation", model=run.model, usage_details=usage
        ):
            pass  # 이 시나리오의 LLM 호출을 모두 더한 토큰. 호출마다의 기록은 저장하지 않았다
        return output(row)

    def saved_scores(*, metadata: dict[str, Any], **_: Any) -> list[dict[str, Any]]:
        return scores(run.rows[metadata["scenario"]])

    return client.run_experiment(
        name=DATASET,
        run_name=run.name,
        data=items,
        task=task,
        evaluators=[saved_scores],
        metadata={"profile": run.profile, "model": run.model, "run": run.folder},
    )


def _confirm(
    client: Any, run: Run, experiment_id: str, started: datetime, wait: Callable[[float], None]
) -> None:
    sent = (len(run.rows), len(run.rows) * len(SCORE_NAMES))
    found = (0, 0)
    for _ in range(POLL_TRIES):
        wait(POLL_SECONDS)
        try:
            items = client.api.experiments.list_items(
                from_start_time=started,
                experiment_id=experiment_id,
                fields="core,scores",
                limit=PAGE,
            ).data
        except Exception as exc:
            if getattr(exc, "status_code", None) != 429:  # 한도에 걸리면 다음 차례에 다시 읽는다
                raise
            continue
        found = (len(items), sum(len(item.scores or []) for item in items))
        if found == sent:
            return
    raise UploadError(
        f"보낸 것과 읽은 것이 다릅니다: {run.name} "
        f"시나리오 {sent[0]}개 중 {found[0]}개, 점수 {sent[1]}개 중 {found[1]}개"
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.admin_agent.langfuse_upload")
    parser.add_argument("folders", nargs="+", type=Path, help="data/runs/ 아래의 실행 폴더")
    parser.add_argument("--upload", action="store_true", help="Langfuse로 보낸다. 없으면 미리 보기")
    parser.add_argument("--suffix", help="실험 이름 뒤에 붙일 말(영문 소문자, 숫자, -)")
    args = parser.parse_args(argv)
    if args.suffix and not _SUFFIX.match(args.suffix):
        parser.error("--suffix는 영문 소문자, 숫자, -만 쓴다")
    try:
        runs = [read_run(folder, args.suffix) for folder in dict.fromkeys(args.folders)]
        print("\n".join(preview(runs)))
        if not args.upload:
            print("\n미리 보기입니다. 보내려면 --upload를 붙이세요.")
            return 0
        upload(connect(get_settings()), runs)
    except UploadError as exc:
        print(exc, file=sys.stderr)
        return 1
    except Exception as exc:  # SDK의 API 오류. 요청 내용은 찍지 않는다
        status = getattr(exc, "status_code", None)
        if status is None:
            raise
        print(
            f"Langfuse가 요청을 받지 않았습니다(HTTP {status}). 키와 지역을 확인해 주세요.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
