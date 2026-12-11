"""scripts/test_changed.py: 고친 파일로 돌릴 테스트를 고른다 (개발 도구, 스펙 요구사항 없음)."""

import subprocess
from pathlib import Path

import pytest

from scripts.test_changed import APP_WIDE, ROOT, RULES, changed_files, select_tests


def test_rules_point_to_existing_paths() -> None:
    """폴더 이름이 바뀌면 표도 고쳐야 한다."""
    for prefix, tests in RULES:
        assert (ROOT / prefix).exists(), prefix
        for target in tests:
            assert (ROOT / target).exists(), target


def test_library_change_includes_its_users() -> None:
    tests = select_tests(["app/library/librarian.py"])
    assert tests is not None
    assert {"tests/library", "tests/features", "tests/circulation", *APP_WIDE} <= set(tests)
    assert "tests/evals" not in tests


def test_prompt_file_follows_its_package() -> None:
    """파이썬이 아닌 파일(.md 프롬프트)도 그 패키지의 테스트를 고른다."""
    assert select_tests(["app/library/prompts/admin.md"]) == select_tests(["app/library/tools.py"])


def test_features_change_stays_small() -> None:
    assert select_tests(["app/features/children/tools.py"]) == sorted(["tests/features", *APP_WIDE])


@pytest.mark.parametrize(
    "path",
    [
        "app/core/text.py",
        "app/central/models.py",
        "app/agent/runner.py",
        "app/main.py",
        "migrations/env.py",
        "pyproject.toml",
        "tests/conftest.py",
        "tests/library/librarian_helpers.py",
        "unknown/new_place.py",
    ],
)
def test_shared_or_unknown_runs_everything(path: str) -> None:
    """함께 쓰는 곳과 표에 없는 곳은 다른 파일과 섞여 있어도 전체를 돌린다."""
    assert select_tests([path]) is None
    assert select_tests(["docs/design.md", path]) is None


def test_docs_only_runs_nothing() -> None:
    assert select_tests(["docs/design.md", "README.md", "CLAUDE.md"]) == []
    assert select_tests([]) == []


def test_test_file_runs_itself_once() -> None:
    path = "tests/library/test_librarian.py"
    assert select_tests([path]) == [path]
    folder = select_tests([path, "app/library/librarian.py"])
    assert folder is not None and "tests/library" in folder and path not in folder
    assert select_tests(["tests/library/test_removed.py"]) == []


def test_changed_files_reads_git(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
        subprocess.run(["git", *identity, *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-b", "main")
    for name in ("고친.py", "지운.py", "옛이름.py", "그대로.py", "커밋할.py"):
        (tmp_path / name).write_text(f"{name}\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("무시.py\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "first")
    git("switch", "-c", "work")
    (tmp_path / "커밋할.py").write_text("바뀜\n", encoding="utf-8")
    git("commit", "-am", "second")

    (tmp_path / "고친.py").write_text("바뀜\n", encoding="utf-8")
    (tmp_path / "지운.py").unlink()
    git("mv", "옛이름.py", "새이름.py")
    (tmp_path / "새파일.py").touch()
    (tmp_path / "무시.py").touch()

    expected = {"고친.py", "지운.py", "옛이름.py", "새이름.py", "새파일.py"}
    assert set(changed_files(root=tmp_path)) == expected
    assert set(changed_files("main", root=tmp_path)) == expected | {"커밋할.py"}
