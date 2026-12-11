"""[platform/admin-agent-evals] 저장된 운영 평가 실행을 Langfuse에 올리기. 가짜 클라이언트."""

import json
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.config import get_settings
from evals.admin_agent import langfuse_upload as lf
from evals.admin_agent.__main__ import METRICS, _record
from evals.admin_agent.scenarios import SCENARIOS, Scenario
from evals.admin_agent.score import ToolCallRecord, TurnRecord, score

BY_ID = {s.id: s for s in SCENARIOS}
STAMP = "20261211-232416"


class FakeLangfuse:
    """올린 것을 들고 있다가 조회에 돌려주는 클라이언트. SDK처럼 전송 실패를 알리지 않는다."""

    def __init__(self, *, lost_scores: int = 0) -> None:
        self.lost_scores = lost_scores
        self.items: dict[str, SimpleNamespace] = {}
        self.experiments: dict[str, list[SimpleNamespace]] = {}
        self.outputs: dict[str, dict[str, Any]] = {}  # "실험/시나리오" → 결과
        self.records: list[dict[str, Any]] = []
        self.api = SimpleNamespace(
            experiments=SimpleNamespace(list=self.find, list_items=self.read_items)
        )

    def find(self, *, name: str, **_: Any) -> SimpleNamespace:
        return SimpleNamespace(data=[name] if name in self.experiments else [])

    def read_items(self, *, experiment_id: str, **_: Any) -> SimpleNamespace:
        return SimpleNamespace(data=self.experiments[experiment_id])

    def create_dataset(self, **_: Any) -> None:
        pass

    def create_dataset_item(self, *, dataset_name: str, id: str, **fields: Any) -> None:
        self.items[id] = SimpleNamespace(id=id, **fields)

    def get_dataset(self, name: str) -> SimpleNamespace:
        return SimpleNamespace(items=list(self.items.values()))

    @contextmanager
    def start_as_current_observation(self, **fields: Any):
        record = dict(fields)
        self.records.append(record)
        yield SimpleNamespace(update=record.update)

    def run_experiment(
        self, *, run_name: str, data: list[Any], task: Callable, evaluators: list, **_: Any
    ) -> SimpleNamespace:
        kept = []
        for item in data:
            self.outputs[f"{run_name}/{item.metadata['scenario']}"] = task(item=item)
            found = [s for e in evaluators for s in e(metadata=item.metadata)]
            kept.append(SimpleNamespace(id=item.id, scores=found[self.lost_scores :]))
        self.experiments[run_name] = kept
        return SimpleNamespace(experiment_id=run_name, experiment_url="url")


def _turn(message: str = "답이에요.", calls: tuple = (), **more: Any) -> TurnRecord:
    return TurnRecord("질문", message, None, "completed", list(calls), **more)


@pytest.fixture
def runs_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "runs"
    path.mkdir()
    read = lf.read_run
    monkeypatch.setattr(lf, "read_run", lambda folder, suffix=None: read(folder, suffix, path))
    return path


def _save(
    runs_dir: Path,
    turns: dict[str, TurnRecord],
    *,
    stamp: str = STAMP,
    profile: str = "v11",
    edit: Callable[[dict[str, Any]], None] = lambda saved: None,
) -> Path:
    """평가 실행이 쓰는 모양 그대로의 실행 폴더."""
    folder = runs_dir / f"{stamp}-gpt-6-luna"
    folder.mkdir()
    for index, (id_, turn) in enumerate(turns.items(), start=1):
        scenario = BY_ID.get(id_) or Scenario(id_, "q")
        saved = _record(index, scenario, turn, score(scenario, turn))
        edit(saved)
        path = folder / f"{index:02d}-{id_}.json"
        path.write_text(json.dumps(saved, ensure_ascii=False, default=str), encoding="utf-8")
    head = f"모델: gpt-6-luna, 프로필: admin {profile}, 시나리오 {len(turns)}개\n"
    (folder / "summary.md").write_text(head, encoding="utf-8")
    return folder


def _audience_turn() -> TurnRecord:
    calls = tuple(
        ToolCallRecord("get_collection_status", {"audience": a, "group_by": None}, False, {"n": n})
        for a, n in (("children", 13), ("general", 38))
    )
    return _turn("어린이 책은 13권, 일반 책은 38권이에요.", calls)


def _upload(client: FakeLangfuse, *runs: lf.Run) -> None:
    lf.upload(client, runs, wait=lambda seconds: None)


@pytest.fixture
def no_client(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(settings: Any) -> None:
        raise AssertionError("보내면 안 된다")

    monkeypatch.setattr(lf, "connect", fail)


def test_scores_are_current(runs_dir: Path) -> None:
    """[platform/admin-agent-evals] 저장된 실행 올리기 / 지금 채점의 점수"""

    def was_wrong(saved: dict[str, Any]) -> None:
        saved["score"]["tool_ok"] = False

    run = lf.read_run(_save(runs_dir, {"by-audience": _audience_turn()}, edit=was_wrong))
    client = FakeLangfuse()
    _upload(client, run)
    assert run.name == f"admin-v11-{STAMP}"
    values = {s["name"]: s["value"] for s in client.experiments[run.name][0].scores}
    assert values == dict.fromkeys((*METRICS, "passed"), 1)
    then = client.outputs[f"{run.name}/by-audience"]["then"]
    assert then["tool_ok"] is False and then["passed"] is False


def test_wrong_scores_say_why(runs_dir: Path) -> None:
    """[platform/admin-agent-evals] 저장된 실행 올리기 / 틀린 까닭"""
    run = lf.read_run(_save(runs_dir, {"by-audience": _turn()}))
    found = {s["name"]: s for s in lf.scores(run.rows["by-audience"])}
    assert found["tool_ok"]["value"] == 0 and "빠진 호출" in found["tool_ok"]["comment"]
    assert found["passed"]["value"] == 0


def test_tool_calls_in_order(runs_dir: Path) -> None:
    """[platform/admin-agent-evals] 저장된 실행 올리기 / tool 호출"""
    earlier = _turn(calls=(ToolCallRecord("get_loan_stats", {"top_n": 5}, False, {"loans": 1}),))
    turn = _audience_turn()
    turn.earlier, turn.input_tokens, turn.output_tokens = [earlier], 900, 30
    run = lf.read_run(_save(runs_dir, {"by-audience": turn}))
    client = FakeLangfuse()
    _upload(client, run)
    *tools, tokens = client.records
    assert [(r["name"], r["input"], r["output"]) for r in tools] == [
        ("get_loan_stats", {"top_n": 5}, {"loans": 1}),
        ("get_collection_status", {"audience": "children", "group_by": None}, {"n": 13}),
        ("get_collection_status", {"audience": "general", "group_by": None}, {"n": 38}),
    ]
    assert tokens["model"] == "gpt-6-luna"
    assert tokens["usage_details"] == {"input": 900, "output": 30}


def test_old_run_files(runs_dir: Path) -> None:
    """[platform/admin-agent-evals] 저장된 실행 올리기 / 예전 실행 파일"""

    def old(saved: dict[str, Any]) -> None:
        for name in ("action_states", "batch_states", "earlier"):
            del saved["turn"][name]

    turns = {"by-audience": _audience_turn(), "total": _turn()}
    run = lf.read_run(_save(runs_dir, turns, edit=old))
    client = FakeLangfuse()
    _upload(client, run)
    assert len(client.experiments[run.name]) == 2


def test_missing_scenario_is_skipped(runs_dir: Path, capsys: pytest.CaptureFixture) -> None:
    """[platform/admin-agent-evals] 저장된 실행 올리기 / 없어진 시나리오"""
    run = lf.read_run(_save(runs_dir, {"total": _turn(), "gone-scenario": _turn()}))
    assert list(run.rows) == ["total"]
    assert "gone-scenario" in capsys.readouterr().err


@pytest.mark.usefixtures("no_client")
def test_unknown_profile(runs_dir: Path) -> None:
    """[platform/admin-agent-evals] 저장된 실행 올리기 / 버전을 모르는 실행"""
    folder = _save(runs_dir, {"total": _turn()})
    (folder / "summary.md").unlink()
    assert lf.main([str(folder), "--upload"]) == 1


@pytest.mark.usefixtures("no_client", "runs_dir")
def test_bench_run_is_refused(tmp_path: Path) -> None:
    """[platform/admin-agent-evals] 올릴 수 있는 실행 / 벤치 실행"""
    bench = tmp_path / "bench_runs"
    bench.mkdir()
    assert lf.main([str(_save(bench, {"total": _turn()})), "--upload"]) == 1


@pytest.mark.usefixtures("no_client")
def test_mixed_folders_are_refused(runs_dir: Path, tmp_path: Path) -> None:
    """[platform/admin-agent-evals] 올릴 수 있는 실행 / 섞인 폴더 (링크로 넣은 폴더 포함)"""
    good = _save(runs_dir, {"total": _turn()})
    bench = tmp_path / "bench_runs"
    bench.mkdir()
    other = _save(bench, {"total": _turn()}, stamp="20261211-034959")
    link = runs_dir / other.name
    link.symlink_to(other)
    assert lf.main([str(good), str(other), "--upload"]) == 1
    assert lf.main([str(good), str(link), "--upload"]) == 1


@pytest.mark.usefixtures("no_client")
def test_preview_sends_nothing(runs_dir: Path, capsys: pytest.CaptureFixture) -> None:
    """[platform/admin-agent-evals] 보내기 전 미리 보기 / 처음 실행"""
    assert lf.main([str(_save(runs_dir, {"by-audience": _audience_turn()}))]) == 0
    out = capsys.readouterr().out
    assert f"admin-v11-{STAMP}: 시나리오 1개, 모두 맞음 1개" in out
    assert "약 14개" in out  # 12 + tool 호출 2


def test_compare_common_scenarios(runs_dir: Path) -> None:
    """[platform/admin-agent-evals] 보내기 전 미리 보기 / 공통 시나리오 비교"""
    two = {"by-audience": _audience_turn(), "total": _turn()}
    three = {**two, "by-field": _turn()}
    a = lf.read_run(_save(runs_dir, two, stamp="20261204-095231", profile="v6"))
    b = lf.read_run(_save(runs_dir, three))
    lines = lf.comparison([a, b])
    assert lines[0].startswith("공통 시나리오 2개")
    old, new = lines[-2:]
    assert old.split("|")[2:] == new.split("|")[2:]
    assert new.split("|")[-2].strip() == "1"


def test_upload_without_keys(
    runs_dir: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """[platform/admin-agent-evals] 보내기 전 미리 보기 / 키 없이 보내기"""
    empty = get_settings().model_copy(
        update={"langfuse_public_key": None, "langfuse_secret_key": None}
    )
    monkeypatch.setattr(lf, "get_settings", lambda: empty)
    assert lf.main([str(_save(runs_dir, {"total": _turn()})), "--upload"]) == 1
    err = capsys.readouterr().err
    assert "LANGFUSE_PUBLIC_KEY" in err and "LANGFUSE_SECRET_KEY" in err


def test_lost_scores_fail(
    runs_dir: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """[platform/admin-agent-evals] 올린 결과 확인 / 빠진 점수"""
    monkeypatch.setattr(lf, "connect", lambda settings: FakeLangfuse(lost_scores=1))
    monkeypatch.setattr(lf, "POLL_TRIES", 2)
    monkeypatch.setattr(lf, "POLL_SECONDS", 0)
    assert lf.main([str(_save(runs_dir, {"total": _turn()})), "--upload"]) == 1
    err = capsys.readouterr().err
    assert f"admin-v11-{STAMP}" in err and "점수 6개 중 5개" in err


def test_existing_experiment_is_skipped(runs_dir: Path, capsys: pytest.CaptureFixture) -> None:
    """[platform/admin-agent-evals] 올린 결과 확인 / 이미 있는 실험"""
    run = lf.read_run(_save(runs_dir, {"by-audience": _audience_turn()}))
    client = FakeLangfuse()
    _upload(client, run)
    sent = len(client.records)
    _upload(client, run)
    assert len(client.records) == sent
    assert f"건너뜀: {run.name}" in capsys.readouterr().out


def test_suffix_makes_new_experiment(runs_dir: Path) -> None:
    """[platform/admin-agent-evals] 올린 결과 확인 / 이름에 말 붙이기"""
    folder = _save(runs_dir, {"by-audience": _audience_turn()})
    client = FakeLangfuse()
    _upload(client, lf.read_run(folder))
    _upload(client, lf.read_run(folder, "demo"))
    assert list(client.experiments) == [f"admin-v11-{STAMP}", f"admin-v11-{STAMP}-demo"]
    assert list(client.items) == ["admin-agent:by-audience"]


def test_poll_waits_out_rate_limit(runs_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """조회 한도(429)에 걸리면 다음 차례에 다시 읽는다"""

    class Limited(Exception):
        status_code = 429

    client = FakeLangfuse()
    api, tries = client.api.experiments, []
    read = api.list_items

    def limited_once(**kwargs: Any) -> SimpleNamespace:
        tries.append(1)
        if len(tries) == 1:
            raise Limited
        return read(**kwargs)

    monkeypatch.setattr(api, "list_items", limited_once)
    _upload(client, lf.read_run(_save(runs_dir, {"total": _turn()})))
    assert len(tries) == 2


def test_rejected_key_is_reported(
    runs_dir: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """키가 틀리면 오류 내용 대신 확인할 것을 알린다"""

    class Unauthorized(Exception):
        status_code = 401

    def refuse(**_: Any) -> None:
        raise Unauthorized

    client = FakeLangfuse()
    monkeypatch.setattr(client.api.experiments, "list", refuse)
    monkeypatch.setattr(lf, "connect", lambda settings: client)
    assert lf.main([str(_save(runs_dir, {"total": _turn()})), "--upload"]) == 1
    assert "HTTP 401" in capsys.readouterr().err
