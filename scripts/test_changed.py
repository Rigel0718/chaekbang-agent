"""커밋 전에 고친 곳과 관련된 테스트만 돌린다: uv run python scripts/test_changed.py

아직 커밋하지 않은 변경(새 파일 포함)을 보고 아래 표(`RULES`)로 테스트를 고른다. 표에 없는 파일이
하나라도 있으면 전체를 돌린다. 전체 테스트는 pull request의 CI가 맡는다. 여기서 빠진 것은 거기서
걸린다.

    uv run python scripts/test_changed.py --dry-run       # 고른 테스트만 보기
    uv run python scripts/test_changed.py --base main     # main에서 갈라진 뒤의 변경 전체
    uv run python scripts/test_changed.py -- -x -q        # -- 뒤는 pytest에 넘긴다
"""

import argparse
import subprocess
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 앱 코드를 고치면 늘 같이 도는 테스트. 패키지와 상관없이 app/ 전체를 읽는 검사다.
APP_WIDE = ("tests/platform/test_package_layers.py", "tests/platform/test_ui_copy.py")

# 경로 앞부분 → 테스트. 위에서부터 처음 맞는 줄 하나만 쓴다. 빈 값은 돌릴 테스트가 없다는 뜻이다.
# 여러 패키지가 함께 쓰는 곳(app/core, app/central, app/agent, migrations 등)은 일부러 적지 않는다.
# 적지 않은 곳은 전체를 돌린다.
RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("app/features/", ("tests/features", *APP_WIDE)),
    ("app/operator/", ("tests/operator", *APP_WIDE)),
    ("app/web/", ("tests/platform",)),
    (
        "app/library/",
        (
            "tests/library",
            "tests/features",
            "tests/catalog",
            "tests/circulation",
            "tests/importing",
            *APP_WIDE,
        ),
    ),
    ("evals/", ("tests/evals", "tests/importing", "tests/samples")),
    ("deploy/", ("tests/platform/test_backup.py", "tests/platform/test_deployment.py")),
    (".github/", ("tests/platform/test_deployment.py",)),
    # 평가 시나리오가 스펙(진행 중인 change의 delta 포함)에 있는지 보는 테스트
    ("openspec/", ("tests/evals/test_librarian_eval.py",)),
    ("scripts/test_changed.py", ("tests/platform/test_changed_tests.py",)),
    ("docs/", ()),
    ("api-guides/", ()),
    ("README.md", ()),
    ("CLAUDE.md", ()),
)


def select_tests(paths: Iterable[str]) -> list[str] | None:
    """바뀐 파일(저장소 기준 경로)로 pytest 대상을 고른다. None은 전체, 빈 목록은 돌릴 것 없음."""
    selected: set[str] = set()
    for path in paths:
        if path.startswith("tests/"):
            # 테스트 파일은 그 파일만. 여러 폴더가 함께 쓰는 도우미와 conftest는 전체.
            name = path.rsplit("/", 1)[-1]
            if not (name.startswith("test_") and name.endswith(".py")):
                return None
            if (ROOT / path).exists():
                selected.add(path)
            continue
        targets = next((tests for prefix, tests in RULES if path.startswith(prefix)), None)
        if targets is None:
            return None
        selected.update(targets)
    # 이미 고른 폴더 안의 파일은 뺀다
    return sorted(t for t in selected if not any(t.startswith(f"{other}/") for other in selected))


def changed_files(base: str | None = None, root: Path = ROOT) -> list[str]:
    """커밋하지 않은 변경과 새 파일. base를 주면 base에서 갈라진 뒤의 커밋도 넣는다."""

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=root, check=True, capture_output=True, text=True
        ).stdout

    start = git("merge-base", base, "HEAD").strip() if base else "HEAD"
    # 옮긴 파일은 옛 경로와 새 경로를 모두 본다(--no-renames)
    diff = git("diff", "--name-only", "--no-renames", "-z", start)
    new = git("ls-files", "--others", "--exclude-standard", "-z")
    return sorted({path for path in (diff + new).split("\0") if path})


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="고친 곳과 관련된 테스트만 돌린다")
    parser.add_argument("--base", help="이 브랜치에서 갈라진 뒤의 변경 전체를 본다")
    parser.add_argument("--dry-run", action="store_true", help="고른 테스트만 보여 준다")
    parser.add_argument("pytest_args", nargs="*", help="-- 뒤에 적은 것은 pytest에 넘긴다")
    args = parser.parse_args(argv)

    paths = changed_files(args.base)
    tests = select_tests(paths)
    print(f"바뀐 파일 {len(paths)}개")
    if tests == []:
        print("돌릴 테스트가 없습니다.")
        return 0
    print("전체 테스트" if tests is None else "\n".join(tests), flush=True)
    if args.dry_run:
        return 0
    command = [sys.executable, "-m", "pytest", *(tests or []), *args.pytest_args]
    return subprocess.run(command, cwd=ROOT).returncode


if __name__ == "__main__":
    sys.exit(main())
