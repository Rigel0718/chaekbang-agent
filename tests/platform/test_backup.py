"""platform/backup 스펙 테스트: 매일 백업 스크립트를 가짜 명령으로 돌리고 설정 파일을 읽는다.

실제 버킷 업로드, 권한, 일정, 복원은 확인 절차(check-samples/add-automatic-backup.md)로 본다.
"""

import base64
import hashlib
import json
import os
import re
import stat
import subprocess
from pathlib import Path

from app.core.config import get_settings

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy"
SCRIPT = DEPLOY / "backup.sh"
SERVICE = DEPLOY / "systemd" / "chaekbang-backup@.service"
TIMER = DEPLOY / "systemd" / "chaekbang-backup@.timer"
LIFECYCLE = DEPLOY / "backup-lifecycle.json"

FAKE_SECRET = "fake-secret-do-not-print"
FAKE_TOKEN = "fake-token-do-not-print"
BUCKET = "example-backup-bucket"
DUMP = "dump-bytes"
DAILY_NAME = re.compile(r"chaekbang-daily-\d{8}-\d{6}\.dump")

# 배포용 compose의 db 안에서 부르는 명령 둘(준비 확인, 덤프)을 흉내 낸다
FAKE_DOCKER = """#!/usr/bin/env bash
echo "docker $*" >> "$FAKE_LOG"
case "$*" in
  *pg_isready*)
    count=$(( $(cat "$FAKE_STATE/ready" 2>/dev/null || echo 0) + 1 ))
    echo "$count" > "$FAKE_STATE/ready"
    [ "$count" -gt "${FAKE_NOT_READY:-0}" ] ;;
  *pg_dump*)
    printf '%s' "${FAKE_DUMP-dump-bytes}"
    exit "${FAKE_DUMP_RC:-0}" ;;
esac
"""

# 토큰 받기(메타데이터 서버)와 업로드를 주소로 나눈다. 표준 입력의 설정은 인자와 따로 적는다
FAKE_CURL = """#!/usr/bin/env bash
echo "curl $*" >> "$FAKE_LOG"
case "$*" in
  *metadata.google.internal*)
    [ "${FAKE_TOKEN_RC:-0}" = "0" ] || exit "$FAKE_TOKEN_RC"
    printf '%s' "${FAKE_TOKEN_BODY-{\\"access_token\\":\\"fake-token-do-not-print\\"\\}}" ;;
  *storage.googleapis.com*)
    cat > "$FAKE_STATE/curl-config"
    printf '%s' "${FAKE_HTTP:-200}"
    exit "${FAKE_UPLOAD_RC:-0}" ;;
esac
"""


class _Run:
    def __init__(self, result: subprocess.CompletedProcess[str], home: Path, state: Path) -> None:
        self.code = result.returncode
        self.output = result.stdout + result.stderr
        log = home / "calls.log"
        self.calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        self.names = {path.name for path in (home / "backups").iterdir()}
        self.home = home
        config = state / "curl-config"
        self.curl_config = config.read_text(encoding="utf-8") if config.exists() else ""

    def find(self, needle: str) -> list[int]:
        return [i for i, call in enumerate(self.calls) if needle in call]

    def created(self, before: set[str]) -> set[str]:
        return self.names - before


def _run(
    tmp_path: Path, *, existing: tuple[str, ...] = (), bucket: str | None = BUCKET, **fake: str
) -> _Run:
    """임시 HOME에서 백업 스크립트를 돌린다. 진짜 Docker와 네트워크는 건드리지 않는다."""
    home, state, bin_dir = tmp_path / "home", tmp_path / "state", tmp_path / "bin"
    (home / "chaekbang-agent" / "deploy").mkdir(parents=True)
    env_lines = [f"POSTGRES_PASSWORD={FAKE_SECRET}", f"OPENAI_API_KEY={FAKE_SECRET}"]
    if bucket is not None:
        env_lines.append(f"BACKUP_BUCKET={bucket}")
    (home / "chaekbang-agent" / "deploy" / ".env").write_text(
        "\n".join(env_lines) + "\n", encoding="utf-8"
    )
    (home / "backups").mkdir()
    for name in existing:
        (home / "backups" / name).write_text("old", encoding="utf-8")
    state.mkdir()
    bin_dir.mkdir()
    for name, body in (("docker", FAKE_DOCKER), ("curl", FAKE_CURL)):
        path = bin_dir / name
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)
    result = subprocess.run(
        ["bash", str(SCRIPT)],
        stdin=subprocess.DEVNULL,
        env={
            "HOME": str(home),
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "FAKE_LOG": str(home / "calls.log"),
            "FAKE_STATE": str(state),
            "BACKUP_READY_TRIES": "3",
            "BACKUP_READY_INTERVAL": "0",
            **fake,
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return _Run(result, home, state)


OLD_DAILY = tuple(f"chaekbang-daily-2020010{day}-030000.dump" for day in range(1, 6))
OLD_DEPLOY = tuple(f"chaekbang-2020010{day}-120000.dump" for day in range(1, 8))
OLD = OLD_DAILY + OLD_DEPLOY


# --- 매일 백업 ---


def test_timer_runs_daily_in_seoul_time() -> None:
    """[platform/backup] 매일 백업 / 일정"""
    timer = TIMER.read_text(encoding="utf-8").splitlines()
    assert "OnCalendar=*-*-* 03:00:00 Asia/Seoul" in timer
    assert "Persistent=true" in timer
    assert [line for line in timer if line.startswith("OnCalendar=")] == [
        "OnCalendar=*-*-* 03:00:00 Asia/Seoul"
    ]
    service = SERVICE.read_text(encoding="utf-8")
    assert "deploy/backup.sh" in service
    assert "User=%i" in service


def test_backup_succeeds_in_order(tmp_path: Path) -> None:
    """[platform/backup] 매일 백업 / 성공하는 백업"""
    run = _run(tmp_path, existing=OLD)
    assert run.code == 0, run.output
    [dump] = run.find("pg_dump -Fc")
    [upload] = run.find("storage.googleapis.com")
    assert dump < upload
    [name] = run.created(set(OLD))
    assert DAILY_NAME.fullmatch(name)
    assert name in run.output
    assert (run.home / "backups" / name).read_text(encoding="utf-8") == DUMP
    # 정리까지 했다(업로드가 실패하면 지우지 않는 것은 아래 테스트가 본다)
    assert OLD_DAILY[0] not in run.names
    for word in (" stop", " down", " restart", " up "):
        assert not run.find(word), word


def test_backup_file_is_owner_only(tmp_path: Path) -> None:
    """[platform/backup] 매일 백업 / 파일은 소유자만 읽음"""
    previous = os.umask(0o002)
    try:
        run = _run(tmp_path)
    finally:
        os.umask(previous)
    assert run.code == 0, run.output
    [name] = run.names
    assert stat.S_IMODE((run.home / "backups" / name).stat().st_mode) == 0o600


def test_backup_waits_for_database(tmp_path: Path) -> None:
    """[platform/backup] 매일 백업 / DB가 늦게 준비됨"""
    run = _run(tmp_path, FAKE_NOT_READY="2")
    assert run.code == 0, run.output
    ready = run.find("pg_isready")
    assert len(ready) == 3
    assert ready[-1] < run.find("pg_dump")[0]


def test_backup_stops_when_database_never_ready(tmp_path: Path) -> None:
    """[platform/backup] 매일 백업: 기다리는 시간이 지나면 백업하지 않고 실패로 끝난다"""
    run = _run(tmp_path, existing=OLD, FAKE_NOT_READY="99")
    assert run.code != 0
    assert not run.find("pg_dump")
    assert run.names == set(OLD)


def test_failed_dump_leaves_nothing(tmp_path: Path) -> None:
    """[platform/backup] 매일 백업 / 백업 명령 실패"""
    run = _run(tmp_path, existing=OLD, FAKE_DUMP_RC="1")
    assert run.code != 0
    assert run.names == set(OLD)
    assert not run.find("curl")


def test_empty_dump_leaves_nothing(tmp_path: Path) -> None:
    """[platform/backup] 매일 백업 / 빈 백업 파일"""
    run = _run(tmp_path, existing=OLD, FAKE_DUMP="")
    assert run.code != 0
    assert run.names == set(OLD)
    assert not run.find("curl")


# --- VM 밖 보관 ---


def test_upload_has_checksum_and_never_overwrites(tmp_path: Path) -> None:
    """[platform/backup] VM 밖 보관 / 체크섬과 덮어쓰기 금지"""
    run = _run(tmp_path)
    [name] = run.names
    upload = run.calls[run.find("storage.googleapis.com")[0]]
    md5 = base64.b64encode(hashlib.md5(DUMP.encode()).digest()).decode()
    assert f"Content-MD5: {md5}" in upload
    assert "x-goog-if-generation-match: 0" in upload
    assert f"https://storage.googleapis.com/{BUCKET}/daily/{name}" in upload
    assert f"Authorization: Bearer {FAKE_TOKEN}" in run.curl_config


def _assert_kept_everything(run: _Run) -> None:
    assert run.code != 0
    assert set(OLD) <= run.names
    [name] = run.created(set(OLD))
    assert DAILY_NAME.fullmatch(name)


def test_rejected_upload_keeps_all_backups(tmp_path: Path) -> None:
    """[platform/backup] VM 밖 보관 / 업로드 실패 (버킷이 거절)"""
    run = _run(tmp_path, existing=OLD, FAKE_HTTP="403")
    _assert_kept_everything(run)
    assert "403" in run.output


def test_unreachable_bucket_keeps_all_backups(tmp_path: Path) -> None:
    """[platform/backup] VM 밖 보관 / 업로드 실패 (응답 없음)"""
    _assert_kept_everything(_run(tmp_path, existing=OLD, FAKE_HTTP="000", FAKE_UPLOAD_RC="28"))


def test_missing_token_skips_upload(tmp_path: Path) -> None:
    """[platform/backup] VM 밖 보관 / 토큰을 받지 못함"""
    for i, fake in enumerate(({"FAKE_TOKEN_RC": "7"}, {"FAKE_TOKEN_BODY": "{}"})):
        case = tmp_path / str(i)
        case.mkdir()
        run = _run(case, existing=OLD, **fake)
        _assert_kept_everything(run)
        assert not run.find("storage.googleapis.com")


def test_missing_bucket_name_is_a_failure(tmp_path: Path) -> None:
    """[platform/backup] VM 밖 보관 / 버킷 이름이 없음"""
    for i, bucket in enumerate((None, "")):
        case = tmp_path / str(i)
        case.mkdir()
        run = _run(case, existing=OLD, bucket=bucket)
        _assert_kept_everything(run)
        assert "BACKUP_BUCKET" in run.output
        assert not run.find("curl")


# --- 오래된 백업 정리 ---


def test_keeps_recent_backups_of_each_kind(tmp_path: Path) -> None:
    """[platform/backup] 오래된 백업 정리 / 종류마다 최근 것만"""
    run = _run(tmp_path, existing=OLD)
    assert run.code == 0, run.output
    [new] = run.created(set(OLD))
    assert run.names == {new, *OLD_DAILY[-2:], *OLD_DEPLOY[-5:]}


def test_leaves_other_files_alone(tmp_path: Path) -> None:
    """[platform/backup] 오래된 백업 정리 / 다른 파일은 그대로"""
    others = (
        "chaekbang-20190101-1200.dump",  # 손 백업(초가 없다)
        "chaekbang-before-move.dump",
        "chaekbang-daily-20190101-030000.dump.bak",
        "memo.txt",
    )
    run = _run(tmp_path, existing=OLD + others)
    assert run.code == 0, run.output
    assert set(others) <= run.names


def test_bucket_deletes_after_thirty_days() -> None:
    """[platform/backup] 오래된 백업 정리 / 버킷의 보관 기간"""
    rules = json.loads(LIFECYCLE.read_text(encoding="utf-8"))["rule"]
    assert rules == [
        {
            "action": {"type": "Delete"},
            "condition": {"age": 30, "matchesPrefix": ["daily/"]},
        }
    ]


# --- 백업의 접근 권한 ---


def test_backup_never_shows_secrets(tmp_path: Path) -> None:
    """[platform/backup] 백업의 접근 권한 / 비밀을 내보내지 않음"""
    cases = ({}, {"FAKE_HTTP": "403"}, {"FAKE_DUMP_RC": "1"})
    for i, fake in enumerate(cases):
        case = tmp_path / str(i)
        case.mkdir()
        run = _run(case, **fake)
        seen = run.output + "\n".join(run.calls)
        for secret in (FAKE_SECRET, FAKE_TOKEN, DUMP):
            assert secret not in seen


# --- 새 DB 서버에 복원 ---


def test_restore_guide_creates_role_first() -> None:
    """[platform/backup] 새 DB 서버에 복원 / 역할을 먼저 만듦"""
    readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
    section = readme.split("## 15. 새 DB 서버에 복원", 1)[1].split("\n## ", 1)[0]
    role = section.index(f"CREATE ROLE {get_settings().analytics_role} NOLOGIN")
    assert role < section.index("pg_restore --exit-on-error")
    assert "deploy/.env" in section
