"""[platform/bench-collection] 도서관 목록 받기, 고르기, 도서 받기. 가짜 정보나루로 돈다."""

import json
from pathlib import Path

import httpx
import pytest

from app.central.external.data4library.client import library_items, library_list
from evals.bench import fetch as fetch_module
from evals.bench import libraries as libraries_module
from evals.bench import plan as plan_module
from evals.bench.fetch import fetch_items, is_done, load_state, remaining_calls
from evals.bench.libraries import fetch_libraries
from evals.bench.plan import Bucket, choose, expected_calls, run_plan
from tests.helpers import make_isbn
from tests.source_helpers import (
    TEST_D4L_KEY,
    d4l_error,
    d4l_item,
    d4l_item_page,
    d4l_library,
    d4l_library_page,
    make_d4l_client,
)

EXIT_OK, EXIT_PRECONDITION, EXIT_STOPPED = 0, 1, 2
LIMIT = "일일 호출 한도를 초과하였습니다."


class FakeBench:
    """도서관 목록과 도서관마다의 소장 도서를 쪽으로 잘라 답하고 호출을 기록한다."""

    def __init__(
        self,
        libraries: list[dict] | None = None,
        items: dict[str, list[dict]] | None = None,
    ) -> None:
        self.libraries = libraries or []
        self.items = items or {}
        self.failures: dict[tuple, httpx.Response | Exception] = {}  # (경로 끝, 코드, 쪽)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        params = request.url.params
        page, size = int(params["pageNo"]), int(params["pageSize"])
        kind = request.url.path.rsplit("/", 1)[-1]
        code = params.get("libCode", "")
        failure = self.failures.get((kind, code, page))
        if isinstance(failure, Exception):
            raise failure
        if failure is not None:
            return failure
        rows = self.libraries if kind == "libSrch" else self.items[code]
        cut = rows[(page - 1) * size : page * size]
        make = d4l_library_page if kind == "libSrch" else d4l_item_page
        return make(cut, total=len(rows))

    def calls(self, kind: str) -> list[tuple[str, int]]:
        return [
            (r.url.params.get("libCode", ""), int(r.url.params["pageNo"]))
            for r in self.requests
            if r.url.path.endswith(kind)
        ]

    def client(self):
        return make_d4l_client(self)


def _libraries(count: int, book_count: int = 1200) -> list[dict]:
    return [d4l_library(f"{100000 + i}", book_count=str(book_count)) for i in range(count)]


def _items(start: int, count: int) -> list[dict]:
    return [d4l_item(make_isbn(start + i)) for i in range(count)]


def _write_libraries(path: Path, rows: list[tuple[str, int | None]]) -> None:
    libraries = [{"code": code, "name": f"도서관 {code}", "book_count": n} for code, n in rows]
    document = {"fetched_on": "2026-12-08", "total": len(rows), "libraries": libraries}
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")


def _write_plan(path: Path, rows: list[tuple[str, int]]) -> None:
    libraries = [
        {"code": code, "name": f"도서관 {code}", "book_count": n, "bucket": "small"}
        for code, n in rows
    ]
    path.write_text(json.dumps({"stage": "t", "seed": 1, "libraries": libraries}), encoding="utf-8")


def _lines(items_dir: Path, code: str) -> list[dict]:
    text = (items_dir / f"{code}.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


async def _fetch(fake: FakeBench, plan: Path, items_dir: Path, max_calls: int, size: int = 500):
    client = fake.client()
    return await fetch_items(
        lambda code, page: library_items(client, code, page, size),
        plan,
        items_dir,
        max_calls=max_calls,
        page_size=size,
    )


# --- 공개 도서관 목록 받기 ---


async def test_libraries_all_pages(tmp_path: Path) -> None:
    """[platform/bench-collection] 공개 도서관 목록 받기 / 여러 쪽을 끝까지 받음"""
    fake = FakeBench(_libraries(1200))
    path = tmp_path / "libraries.json"
    client = fake.client()
    code = await fetch_libraries(lambda page: library_list(client, page, 500), path)
    assert code == EXIT_OK
    assert fake.calls("libSrch") == [("", 1), ("", 2), ("", 3)]
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["total"] == 1200 and len(document["libraries"]) == 1200
    assert document["fetched_on"]
    assert document["libraries"][0] == {
        "code": "100000",
        "name": "도서관 100000",
        "book_count": 1200,
    }


async def test_libraries_file_exists(tmp_path: Path) -> None:
    """[platform/bench-collection] 공개 도서관 목록 받기 / 파일이 이미 있음"""
    fake = FakeBench(_libraries(3))
    path = tmp_path / "libraries.json"
    path.write_text("그대로", encoding="utf-8")
    client = fake.client()
    code = await fetch_libraries(lambda page: library_list(client, page, 500), path)
    assert code == EXIT_PRECONDITION
    assert fake.requests == []
    assert path.read_text(encoding="utf-8") == "그대로"


async def test_libraries_stopped_midway(tmp_path: Path, capsys) -> None:
    """[platform/bench-collection] 공개 도서관 목록 받기 / 중간에 외부 장애"""
    fake = FakeBench(_libraries(1200))
    fake.failures[("libSrch", "", 2)] = d4l_error(LIMIT)
    path = tmp_path / "libraries.json"
    client = fake.client()
    code = await fetch_libraries(lambda page: library_list(client, page, 500), path)
    assert code == EXIT_STOPPED
    assert not path.exists()
    assert "rate_limited" in capsys.readouterr().err


async def test_libraries_without_book_count(tmp_path: Path) -> None:
    """[platform/bench-collection] 공개 도서관 목록 받기 / 소장 권수가 없는 도서관"""
    rows = [d4l_library("1", book_count=""), d4l_library("2", book_count="모름"), d4l_library("3")]
    fake = FakeBench(rows)
    path = tmp_path / "libraries.json"
    client = fake.client()
    assert await fetch_libraries(lambda page: library_list(client, page, 500), path) == EXIT_OK
    saved = json.loads(path.read_text(encoding="utf-8"))["libraries"]
    assert [(row["code"], row["book_count"]) for row in saved] == [
        ("1", None),
        ("2", None),
        ("3", 1200),
    ]
    bucket = (Bucket("any", 0, 10**9, 5),)
    chosen, _ = choose(saved, bucket, seed=1)
    assert [row["code"] for row in chosen] == ["3"]


async def test_libraries_dry_run_and_missing_key(monkeypatch, tmp_path: Path, capsys) -> None:
    """[platform/bench-collection] 공개 도서관 목록 받기 (미리 보기·키 없음은 부르지 않음)"""
    monkeypatch.setattr(libraries_module, "LIBRARIES_FILE", tmp_path / "libraries.json")
    assert await libraries_module.run(["--dry-run"]) == EXIT_OK
    assert "외부 호출 없음" in capsys.readouterr().out
    monkeypatch.setattr(libraries_module, "api_key", lambda: "")
    assert await libraries_module.run([]) == EXIT_PRECONDITION
    assert not (tmp_path / "libraries.json").exists()


# --- 받을 도서관 고르기 ---

_MIXED = [("a1", 1000), ("a2", 2500), ("a3", 4999), ("b1", 5000), ("b2", 14999), ("c1", 15000)]


def test_plan_follows_buckets(tmp_path: Path) -> None:
    """[platform/bench-collection] 받을 도서관 고르기 / 묶음대로 고름"""
    libraries, plan = tmp_path / "libraries.json", tmp_path / "plan_t.json"
    _write_libraries(libraries, _MIXED + [("z", None), ("tiny", 999)])
    buckets = (Bucket("small", 1000, 5000, 2), Bucket("medium", 5000, 15000, 1))
    assert run_plan("t", 7, libraries, plan, buckets=buckets) == EXIT_OK
    chosen = json.loads(plan.read_text(encoding="utf-8"))["libraries"]
    assert len(chosen) == 3
    for row in chosen:
        low, high = {"small": (1000, 5000), "medium": (5000, 15000)}[row["bucket"]]
        assert low <= row["book_count"] < high
    assert [row["bucket"] for row in chosen] == ["small", "small", "medium"]


def test_plan_same_seed_same_result(tmp_path: Path) -> None:
    """[platform/bench-collection] 받을 도서관 고르기 / 같은 씨앗 값이면 같은 결과"""
    rows = [{"code": f"{i:03d}", "name": "n", "book_count": 1000 + i} for i in range(200)]
    buckets = (Bucket("small", 1000, 5000, 10),)
    first, _ = choose(rows, buckets, seed=42)
    second, _ = choose(list(reversed(rows)), buckets, seed=42)
    other, _ = choose(rows, buckets, seed=43)
    codes = [row["code"] for row in first]
    assert codes == [row["code"] for row in second]
    assert codes != [row["code"] for row in other]
    assert codes != sorted(codes)  # 코드 순서가 아니라 섞은 순서다


def test_plan_short_bucket(tmp_path: Path, capsys) -> None:
    """[platform/bench-collection] 받을 도서관 고르기 / 묶음에 도서관이 모자람"""
    libraries, plan = tmp_path / "libraries.json", tmp_path / "plan_t.json"
    _write_libraries(libraries, [("a1", 1000), ("a2", 2000), ("b1", 9000)])
    buckets = (Bucket("small", 1000, 5000, 3), Bucket("medium", 5000, 15000, 1))
    assert run_plan("t", 1, libraries, plan, buckets=buckets) == EXIT_OK
    saved = json.loads(plan.read_text(encoding="utf-8"))
    assert sorted(row["code"] for row in saved["libraries"]) == ["a1", "a2", "b1"]
    assert "1곳 모자랍니다" in capsys.readouterr().out


def test_plan_expected_calls(tmp_path: Path, capsys) -> None:
    """[platform/bench-collection] 받을 도서관 고르기 / 예상 호출 수"""
    libraries, plan = tmp_path / "libraries.json", tmp_path / "plan_t.json"
    _write_libraries(libraries, [("a1", 1200), ("a2", 500)])
    buckets = (Bucket("all", 0, 5000, 2),)
    assert run_plan("t", 1, libraries, plan, buckets=buckets, page_size=500) == EXIT_OK
    assert "예상 호출 4회" in capsys.readouterr().out
    assert json.loads(plan.read_text(encoding="utf-8"))["expected_calls"] == 4
    assert expected_calls([{"book_count": 1}, {"book_count": 501}], 500) == 3


def test_plan_without_libraries_file(tmp_path: Path) -> None:
    """[platform/bench-collection] 받을 도서관 고르기 / 목록 파일이 없음"""
    plan = tmp_path / "plan_s.json"
    assert run_plan("s", 1, tmp_path / "libraries.json", plan) == EXIT_PRECONDITION
    assert not plan.exists()


def test_plan_stage_s_buckets() -> None:
    """[platform/bench-collection] 받을 도서관 고르기 (작은 단계의 묶음은 design D4의 값)"""
    assert [(b.low, b.high, b.count) for b in plan_module.STAGES["s"]] == [
        (1000, 5000, 6),
        (5000, 15000, 3),
        (15000, 30000, 1),
    ]


def test_plan_stage_m_extends_stage_s() -> None:
    """[platform/bench-collection] 받을 도서관 고르기 (가운데 단계는 작은 단계를 품는다)"""
    assert [(b.key, b.low, b.high, b.count) for b in plan_module.STAGES["m"]] == [
        ("small", 1000, 5000, 6),
        ("medium", 5000, 15000, 13),
        ("large", 15000, 30000, 11),
        ("xlarge", 30000, 60000, 5),
    ]
    rows = [{"code": f"{i:04d}", "name": "n", "book_count": 1000 + i * 60} for i in range(1000)]
    small, _ = choose(rows, plan_module.STAGES["s"], seed=5)
    middle, shortages = choose(rows, plan_module.STAGES["m"], seed=5)
    assert shortages == {} and len(middle) == 35
    for key in ("small", "medium", "large"):
        first = [row["code"] for row in small if row["bucket"] == key]
        second = [row["code"] for row in middle if row["bucket"] == key]
        assert second[: len(first)] == first  # 이미 고른 도서관이 그대로 앞에 온다


# --- 도서를 도서관마다 통째로 받기 ---


async def test_fetch_to_the_end(tmp_path: Path) -> None:
    """[platform/bench-collection] 도서를 도서관마다 통째로 받기 / 한 도서관을 끝까지 받음"""
    fake = FakeBench(items={"L1": _items(0, 1200)})
    plan = tmp_path / "plan.json"
    _write_plan(plan, [("L1", 1200)])
    result = await _fetch(fake, plan, tmp_path / "items", max_calls=10)
    assert result.exit_code == EXIT_OK
    assert fake.calls("itemSrch") == [("L1", 1), ("L1", 2), ("L1", 3)]
    rows = _lines(tmp_path / "items", "L1")
    assert len(rows) == 1200 and len({row["isbn13"] for row in rows}) == 1200
    state = load_state(tmp_path / "items", "L1")
    assert (state.done, state.total, state.pages, state.items) == (True, 1200, 3, 1200)


async def test_fetch_stops_at_max_calls(tmp_path: Path) -> None:
    """[platform/bench-collection] 도서를 도서관마다 통째로 받기 / 호출 상한에서 멈춤"""
    fake = FakeBench(items={"L1": _items(0, 1200)})
    plan = tmp_path / "plan.json"
    _write_plan(plan, [("L1", 1200)])
    result = await _fetch(fake, plan, tmp_path / "items", max_calls=2)
    assert result.exit_code == EXIT_STOPPED
    assert len(fake.requests) == 2
    assert len(_lines(tmp_path / "items", "L1")) == 1000
    assert load_state(tmp_path / "items", "L1").done is False


async def test_fetch_resumes(tmp_path: Path) -> None:
    """[platform/bench-collection] 도서를 도서관마다 통째로 받기 / 이어 받기"""
    fake = FakeBench(items={"L1": _items(0, 1200)})
    plan = tmp_path / "plan.json"
    _write_plan(plan, [("L1", 1200)])
    await _fetch(fake, plan, tmp_path / "items", max_calls=2)
    fake.requests.clear()
    result = await _fetch(fake, plan, tmp_path / "items", max_calls=5)
    assert result.exit_code == EXIT_OK
    assert fake.calls("itemSrch") == [("L1", 3)]
    assert load_state(tmp_path / "items", "L1").done is True
    rows = _lines(tmp_path / "items", "L1")
    assert [row["isbn13"] for row in rows] == [make_isbn(i) for i in range(1200)]


async def test_fetch_does_not_call_finished_libraries(tmp_path: Path) -> None:
    """[platform/bench-collection] 도서를 도서관마다 통째로 받기 / 다 받은 도서관은 다시 부르지 않음

    다시 실행해도 외부 호출이 없다.
    """
    fake = FakeBench(items={"L1": _items(0, 3), "L2": _items(10, 2)})
    plan = tmp_path / "plan.json"
    _write_plan(plan, [("L1", 3), ("L2", 2)])
    assert (await _fetch(fake, plan, tmp_path / "items", max_calls=5)).exit_code == EXIT_OK
    fake.requests.clear()
    result = await _fetch(fake, plan, tmp_path / "items", max_calls=5)
    assert result.exit_code == EXIT_OK
    assert fake.requests == [] and result.calls == 0


async def test_fetch_stopped_by_upstream(tmp_path: Path, capsys) -> None:
    """[platform/bench-collection] 도서를 도서관마다 통째로 받기 / 중간에 외부 장애"""
    fake = FakeBench(items={"L1": _items(0, 3), "L2": _items(10, 2)})
    fake.failures[("itemSrch", "L2", 1)] = d4l_error(LIMIT)
    plan = tmp_path / "plan.json"
    _write_plan(plan, [("L1", 3), ("L2", 2)])
    result = await _fetch(fake, plan, tmp_path / "items", max_calls=5)
    assert result.exit_code == EXIT_STOPPED
    assert len(_lines(tmp_path / "items", "L1")) == 3
    assert is_done(tmp_path / "items", "L1") is True
    assert is_done(tmp_path / "items", "L2") is False  # 시작하지 못해 상태 파일도 없다
    assert "rate_limited" in capsys.readouterr().err


async def test_fetch_empty_body_keeps_page_unfetched(tmp_path: Path) -> None:
    """[platform/bench-collection] 도서를 도서관마다 통째로 받기 (빈 응답은 안 받은 쪽으로 남음)"""
    fake = FakeBench(items={"L1": _items(0, 1200)})
    fake.failures[("itemSrch", "L1", 2)] = httpx.Response(200, content=b"")
    plan = tmp_path / "plan.json"
    _write_plan(plan, [("L1", 1200)])
    result = await _fetch(fake, plan, tmp_path / "items", max_calls=5)
    assert result.exit_code == EXIT_STOPPED
    state = load_state(tmp_path / "items", "L1")
    assert (state.pages, state.items, state.done) == (1, 500, False)


async def test_fetch_restarts_when_total_changes(tmp_path: Path) -> None:
    """[platform/bench-collection] 도서를 도서관마다 통째로 받기 / 받는 중에 전체 건수가 바뀜"""
    fake = FakeBench(items={"L1": _items(0, 1200)})
    plan = tmp_path / "plan.json"
    _write_plan(plan, [("L1", 1200)])
    await _fetch(fake, plan, tmp_path / "items", max_calls=2)
    fake.items["L1"] = _items(5000, 1) + fake.items["L1"]  # 새 책이 앞에 끼어든다
    fake.requests.clear()
    result = await _fetch(fake, plan, tmp_path / "items", max_calls=10)
    assert result.exit_code == EXIT_OK
    assert fake.calls("itemSrch") == [("L1", 3), ("L1", 1), ("L1", 2), ("L1", 3)]
    rows = _lines(tmp_path / "items", "L1")
    assert len(rows) == 1201 and len({row["isbn13"] for row in rows}) == 1201
    assert rows[0]["isbn13"] == make_isbn(5000)


async def test_fetch_drops_lines_not_in_state(tmp_path: Path) -> None:
    """[platform/bench-collection] 도서를 도서관마다 통째로 받기 / 이어 받기 (상태 밖 줄은 버림)"""
    fake = FakeBench(items={"L1": _items(0, 1200)})
    plan = tmp_path / "plan.json"
    _write_plan(plan, [("L1", 1200)])
    await _fetch(fake, plan, tmp_path / "items", max_calls=1)
    with (tmp_path / "items" / "L1.jsonl").open("a", encoding="utf-8") as file:
        file.write(json.dumps({"isbn13": "쓰다 만 쪽"}) + "\n")
    assert (await _fetch(fake, plan, tmp_path / "items", max_calls=5)).exit_code == EXIT_OK
    rows = _lines(tmp_path / "items", "L1")
    assert [row["isbn13"] for row in rows] == [make_isbn(i) for i in range(1200)]


async def test_fetch_skips_named_library(monkeypatch, tmp_path: Path, capsys) -> None:
    """[platform/bench-collection] 도서를 도서관마다 통째로 받기 / 건너뛸 도서관"""
    fake = FakeBench(items={"L1": _items(0, 1200), "L2": _items(2000, 3)})
    fake.failures[("itemSrch", "L1", 2)] = httpx.Response(200, content=b"")
    plan, items_dir = tmp_path / "plan_s.json", tmp_path / "items"
    _write_plan(plan, [("L1", 1200), ("L2", 3)])
    assert (await _fetch(fake, plan, items_dir, max_calls=5)).exit_code == EXIT_STOPPED
    assert fake.calls("itemSrch") == [("L1", 1), ("L1", 2)]  # 첫째가 뒤를 막는다
    before = (items_dir / "L1.state.json").read_text(encoding="utf-8")
    fake.requests.clear()
    client = fake.client()
    result = await fetch_items(
        lambda code, page: library_items(client, code, page, 500),
        plan,
        items_dir,
        max_calls=5,
        skip=frozenset({"L1"}),
    )
    assert result.exit_code == EXIT_OK
    assert fake.calls("itemSrch") == [("L2", 1)]
    assert is_done(items_dir, "L2") is True and is_done(items_dir, "L1") is False
    assert (items_dir / "L1.state.json").read_text(encoding="utf-8") == before
    assert len(_lines(items_dir, "L1")) == 500
    assert "건너뛴 도서관 1곳" in capsys.readouterr().out
    assert remaining_calls(plan, items_dir, 500, skip=frozenset({"L1"})) == (0, 0)
    assert remaining_calls(plan, items_dir, 500) == (1, 2)
    monkeypatch.setattr(fetch_module, "DATA_DIR", tmp_path)
    assert await fetch_module.run(["--dry-run", "--skip", "L1"]) == EXIT_OK
    assert "남은 도서관 0곳" in capsys.readouterr().out


async def test_fetch_dry_run(monkeypatch, tmp_path: Path, capsys) -> None:
    """[platform/bench-collection] 도서를 도서관마다 통째로 받기 / 미리 보기"""
    fake = FakeBench(items={"L1": _items(0, 1200), "L2": _items(2000, 3)})
    plan = tmp_path / "plan_s.json"
    _write_plan(plan, [("L1", 1400), ("L2", 3), ("L3", 700)])
    await _fetch(fake, plan, tmp_path / "items", max_calls=1)  # L1의 첫 쪽만
    # L1: 실제 전체 1,200건의 남은 2쪽, L2: 1쪽, L3: 2쪽
    assert remaining_calls(plan, tmp_path / "items", 500) == (3, 5)
    fake.requests.clear()
    monkeypatch.setattr(fetch_module, "DATA_DIR", tmp_path)
    monkeypatch.setattr(fetch_module, "api_key", lambda: pytest.fail("키를 읽으면 안 된다"))
    assert await fetch_module.run(["--dry-run"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "남은 도서관 3곳" in out and "남은 예상 호출 5회" in out
    assert fake.requests == []


async def test_fetch_preconditions(monkeypatch, tmp_path: Path) -> None:
    """[platform/bench-collection] 도서를 도서관마다 통째로 받기 (고른 결과·키·상한이 없으면 1)"""
    monkeypatch.setattr(fetch_module, "DATA_DIR", tmp_path)
    monkeypatch.setattr(fetch_module, "api_key", lambda: TEST_D4L_KEY)
    assert await fetch_module.run(["--max-calls", "3"]) == EXIT_PRECONDITION  # 고른 결과 없음
    _write_plan(tmp_path / "plan_s.json", [("L1", 3)])
    assert await fetch_module.run([]) == EXIT_PRECONDITION  # --max-calls 없음
    monkeypatch.setattr(fetch_module, "api_key", lambda: "")
    assert await fetch_module.run(["--max-calls", "3"]) == EXIT_PRECONDITION  # 키 없음
    assert not (tmp_path / "items").exists()


async def test_fetched_file_has_no_cover_or_key(tmp_path: Path) -> None:
    """[platform/bench-collection] 받은 파일에 남기지 않는 값 / 표지 주소 미저장"""
    fake = FakeBench(items={"L1": _items(0, 3)})
    assert "image.example" in json.dumps(fake.items)  # 응답에는 표지 주소가 있다
    plan = tmp_path / "plan.json"
    _write_plan(plan, [("L1", 3)])
    assert (await _fetch(fake, plan, tmp_path / "items", max_calls=5)).exit_code == EXIT_OK
    for path in (tmp_path / "items").iterdir():
        text = path.read_text(encoding="utf-8")
        assert "bookImageURL" not in text and "image.example" not in text
        assert TEST_D4L_KEY not in text


async def test_fetch_output_hides_key(tmp_path: Path, capsys) -> None:
    """[platform/bench-collection] 받은 파일에 남기지 않는 값 / 인증키 미노출 (받기의 출력)"""
    fake = FakeBench(items={"L1": _items(0, 3)})
    fake.failures[("itemSrch", "L1", 1)] = httpx.ConnectError(f"실패 authKey={TEST_D4L_KEY}")
    plan = tmp_path / "plan.json"
    _write_plan(plan, [("L1", 3)])
    result = await _fetch(fake, plan, tmp_path / "items", max_calls=5)
    assert result.exit_code == EXIT_STOPPED
    assert TEST_D4L_KEY not in "".join(capsys.readouterr())
