"""platform/deployment 스펙 테스트: 배포 묶음과 CI 파일을 읽어 검사한다.

실제로 띄워야 보이는 동작(빈 DB 시작, HTTPS, `/` 넘김)은 확인 절차
(check-samples/add-deploy.md)로 본다. 운영자 경로의 IP 제한도 실제로 막히는지는
확인 절차(C10)로 본다.
"""

import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

from app.core.config import ENV_FIELDS

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy"
DEV_COMPOSE = ROOT / "docker-compose.yml"
DEPLOY_COMPOSE = DEPLOY / "docker-compose.yml"
CI = ROOT / ".github" / "workflows" / "ci.yml"


def _yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _lines(path: Path) -> list[str]:
    """주석과 빈 줄을 뺀 줄."""
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            lines.append(stripped)
    return lines


# --- 앱 이미지 ---


def test_dockerfile_installs_locked_runtime_deps() -> None:
    """[platform/deployment] 앱 이미지 / 잠금 파일대로 실행 의존성만"""
    installs = [line for line in _lines(ROOT / "Dockerfile") if "uv sync" in line]
    assert installs, "Dockerfile에 uv sync가 없다"
    for line in installs:
        assert "--frozen" in line or "--locked" in line
        assert "--no-dev" in line
    # 실행 의존성에 torch가 없다(임베딩은 TEI 컨테이너)
    assert 'name = "torch"' not in (ROOT / "uv.lock").read_text(encoding="utf-8")
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    for source in ("app", "migrations", "scripts", "alembic.ini"):
        assert re.search(rf"^COPY {re.escape(source)}\b", text, flags=re.MULTILINE), source
    # base 이미지는 고정 태그
    for image in re.findall(r"^FROM (\S+)", text, flags=re.MULTILINE):
        assert ":" in image and not image.endswith(":latest"), image


def _gitignored_data_dirs() -> set[str]:
    """`.gitignore`가 빼는 데이터 폴더(evals 아래 데이터, 견본·연구 폴더)."""
    entries = set(_lines(ROOT / ".gitignore"))
    return {
        entry
        for entry in entries
        if entry.startswith("evals/")
        or entry in {"study/", "check-samples/", "import-samples/"}
        or entry.endswith("category.json")
    }


def test_dockerignore_excludes_secrets_and_data() -> None:
    """[platform/deployment] 앱 이미지 / 비밀과 제외 데이터는 이미지 밖"""
    ignored = set(_lines(ROOT / ".dockerignore"))
    required = {".env", "check-samples/", "import-samples/", "study/"} | _gitignored_data_dirs()
    assert any(e.startswith("evals/") for e in required)
    missing = required - ignored
    assert not missing, f".dockerignore에 없다: {sorted(missing)}"


def test_start_script_migrates_before_server() -> None:
    """[platform/deployment] 시작할 때 마이그레이션 / 마이그레이션 뒤 서버"""
    lines = _lines(ROOT / "docker" / "app" / "start.sh")
    assert "set -eu" in lines or "set -e" in lines
    migrate = next(i for i, line in enumerate(lines) if line == "alembic upgrade head")
    server = next(i for i, line in enumerate(lines) if "uvicorn app.main:app" in line)
    assert migrate < server
    assert lines[server].startswith("exec ")
    set_e = next(i for i, line in enumerate(lines) if line.startswith("set -e"))
    assert set_e < migrate
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "docker/app/start.sh" in dockerfile and 'CMD ["sh", "/start.sh"]' in dockerfile


# --- 배포용 compose ---


def test_only_front_publishes_ports() -> None:
    """[platform/deployment] 배포용 compose의 서비스와 포트 / 바깥 포트는 앞단만"""
    services = _yaml(DEPLOY_COMPOSE)["services"]
    assert set(services) == {"app", "db", "embedder", "caddy"}
    published = {name: svc.get("ports") for name, svc in services.items() if svc.get("ports")}
    assert set(published) == {"caddy"}
    hosts = {str(port).split("/")[0].split(":")[0] for port in published["caddy"]}
    assert hosts == {"80", "443"}


def test_same_images_as_dev_compose() -> None:
    """[platform/deployment] 배포용 compose의 서비스와 포트 / 개발 compose와 같은 이미지"""
    dev = _yaml(DEV_COMPOSE)["services"]
    deploy = _yaml(DEPLOY_COMPOSE)["services"]
    for name in ("db", "embedder"):
        assert deploy[name]["image"] == dev[name]["image"], name
    for svc in deploy.values():
        if "image" in svc:
            assert ":" in svc["image"] and not svc["image"].endswith(":latest"), svc["image"]


def test_embedder_starts_without_profile() -> None:
    """[platform/deployment] 배포용 compose의 서비스와 포트 / 임베딩 서버가 기본으로 뜬다"""
    services = _yaml(DEPLOY_COMPOSE)["services"]
    assert all("profiles" not in svc for svc in services.values())


def test_app_addresses_are_inside_compose() -> None:
    """[platform/deployment] 배포 환경 값 / compose가 정하는 주소"""
    app = _yaml(DEPLOY_COMPOSE)["services"]["app"]
    env = app["environment"]
    url = env["DATABASE_URL"]
    assert url.startswith("postgresql+asyncpg://")
    assert "@db:5432/" in url
    for key in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB"):
        assert "${" + key in url, key
    assert env["EMBEDDING_BASE_URL"] == "http://embedder:80"
    assert app["env_file"] == ".env"


def test_deploy_compose_closes_api_docs() -> None:
    """[platform/deployment] 배포의 API 설명서 닫기 / compose의 설명서 끄기"""
    env = _yaml(DEPLOY_COMPOSE)["services"]["app"]["environment"]
    assert env["API_DOCS_ENABLED"] == "false"
    text = DEPLOY_COMPOSE.read_text(encoding="utf-8")
    assert re.search(r'^      API_DOCS_ENABLED: "false"$', text, flags=re.MULTILINE)


def test_deploy_env_example_has_no_api_docs_key() -> None:
    """[platform/deployment] 배포의 API 설명서 닫기 / 견본에 없음"""
    text = (DEPLOY / ".env.example").read_text(encoding="utf-8")
    assert "API_DOCS_ENABLED" not in text


# --- HTTPS 앞단 ---


def test_caddy_domain_comes_from_env() -> None:
    """[platform/deployment] HTTPS 앞단 / 도메인은 환경 값"""
    lines = _lines(DEPLOY / "Caddyfile")
    assert lines[0] == "{$DOMAIN} {"
    text = (DEPLOY / "Caddyfile").read_text(encoding="utf-8")
    # 실제 도메인처럼 보이는 문자열(점이 든 호스트 이름)이 없다
    assert not re.search(r"\b[a-z0-9-]+\.(com|net|org|kr|io|dev|app)\b", text)
    caddy = _yaml(DEPLOY_COMPOSE)["services"]["caddy"]
    assert caddy["environment"]["DOMAIN"].startswith("${DOMAIN")


def test_root_redirects_to_login() -> None:
    """[platform/deployment] HTTPS 앞단 / 첫 주소는 로그인 화면"""
    lines = _lines(DEPLOY / "Caddyfile")
    assert "redir / /ui/login/ 302" in lines
    assert "reverse_proxy app:8000" in lines


# --- 운영자 경로의 IP 제한 ---

OPERATOR_PATHS = {"/operator", "/operator/*", "/ui/operator", "/ui/operator/*"}


def _operator_block() -> tuple[str, list[str]]:
    """IP 제한 조건의 이름과 그 블록 안의 줄."""
    text = (DEPLOY / "Caddyfile").read_text(encoding="utf-8")
    blocks = re.findall(r"^\s*(@\w+)\s*\{\n(.*?)^\s*\}", text, flags=re.MULTILINE | re.DOTALL)
    found = [(name, body) for name, body in blocks if "OPERATOR_ALLOWED_IPS" in body]
    assert len(found) == 1, "허용 IP 목록을 쓰는 조건 블록이 하나여야 한다"
    name, body = found[0]
    return name, [line.strip() for line in body.splitlines() if line.strip()]


def test_operator_paths_are_blocked_before_proxy() -> None:
    """[platform/deployment] 운영자 경로의 IP 제한 / 운영자 경로 넷을 모두 막는다"""
    name, body = _operator_block()
    path_lines = [line for line in body if line.startswith("path ")]
    assert len(path_lines) == 1
    assert set(path_lines[0].split()[1:]) == OPERATOR_PATHS
    # 허용 목록에 없는 요청만 고른다
    assert "not remote_ip {$OPERATOR_ALLOWED_IPS}" in body
    # 고른 요청은 404이고, 이 줄이 앱으로 넘기는 줄보다 앞이다
    lines = _lines(DEPLOY / "Caddyfile")
    assert f"respond {name} 404" in lines
    assert lines.index(f"respond {name} 404") < lines.index("reverse_proxy app:8000")


def test_operator_allowed_ips_come_from_env() -> None:
    """[platform/deployment] 운영자 경로의 IP 제한 / 허용 IP는 환경 값"""
    _operator_block()
    text = (DEPLOY / "Caddyfile").read_text(encoding="utf-8")
    # 실제 IP 주소처럼 보이는 문자열(IPv4, IPv6)이 없다
    assert not re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", text)
    assert not re.search(r"\b[0-9a-fA-F]{1,4}(:[0-9a-fA-F]{0,4}){2,}", text)
    caddy = _yaml(DEPLOY_COMPOSE)["services"]["caddy"]
    # 없어도 뜨고(빈 값), 값은 배포 .env에서 온다
    assert caddy["environment"]["OPERATOR_ALLOWED_IPS"] == "${OPERATOR_ALLOWED_IPS:-}"


# --- 배포 환경 값 ---

DEPLOY_ENV_KEYS = {
    "DOMAIN",
    "OPERATOR_ALLOWED_IPS",
    "BACKUP_BUCKET",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_DB",
    "LIBRARY_BIGDATA_KEY",
    "KAKAO_REST_API_KEY",
    "YES24_API_KEY",
    "OPENAI_API_KEY",
    "SEED_ADMIN_PASSWORD",
    "SEED_KIOSK_PASSWORD",
}
# 앱이 읽지 않고 compose, 앞단, 백업 스크립트만 쓰는 키
FRONT_KEYS = {
    "DOMAIN",
    "OPERATOR_ALLOWED_IPS",
    "BACKUP_BUCKET",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_DB",
}
SECRET_KEYS = DEPLOY_ENV_KEYS - {"DOMAIN", "POSTGRES_USER", "POSTGRES_DB"}


def test_deploy_env_example_keys() -> None:
    """[platform/deployment] 배포 환경 값 / 견본 키 집합"""
    text = (DEPLOY / ".env.example").read_text(encoding="utf-8")
    pairs = dict(re.findall(r"^([A-Z][A-Z0-9_]*)=(.*)$", text, flags=re.MULTILINE))
    assert set(pairs) == DEPLOY_ENV_KEYS
    for key in SECRET_KEYS:
        assert pairs[key] == "", key
    # 앱이 읽는 키는 모두 환경 필드다(DB·임베딩 주소는 compose가 정한다)
    app_keys = {key.lower() for key in pairs} & set(ENV_FIELDS)
    assert app_keys == {key.lower() for key in DEPLOY_ENV_KEYS - FRONT_KEYS}


@pytest.mark.skipif(shutil.which("git") is None, reason="git이 없다")
def test_deploy_env_is_gitignored() -> None:
    """[platform/deployment] 배포 환경 값 / 저장소에 배포 `.env`가 없다"""
    result = subprocess.run(
        ["git", "check-ignore", "-q", "deploy/.env"], cwd=ROOT, capture_output=True
    )
    assert result.returncode == 0
    tracked = subprocess.run(
        ["git", "ls-files", "deploy/.env"], cwd=ROOT, capture_output=True, text=True
    )
    assert tracked.stdout.strip() == ""


# --- CI ---


def _ci_steps() -> list[str]:
    job = _yaml(CI)["jobs"]["test"]
    return [step.get("run", "") for step in job["steps"]]


def test_ci_runs_lint_and_tests() -> None:
    """[platform/deployment] CI / CI 작업 내용"""
    workflow = _yaml(CI)
    runs = _ci_steps()
    assert "uv run ruff check ." in runs
    assert "uv run ruff format --check ." in runs
    assert "uv run pytest" in runs
    for name, job in workflow["jobs"].items():
        db = job["services"]["db"]
        assert db["image"] == _yaml(DEV_COMPOSE)["services"]["db"]["image"], name
        for step in job["steps"]:
            uses = step.get("uses")
            if uses:
                assert "@" in uses and not uses.endswith(("@main", "@master")), uses


def test_ci_runs_only_on_pull_requests() -> None:
    """[platform/deployment] CI / pull request에서만 돈다"""
    workflow = _yaml(CI)
    # PyYAML은 `on:`을 True로 읽는다
    triggers = workflow.get("on", workflow.get(True))
    assert list(triggers) == ["pull_request"]
    assert not triggers["pull_request"], "대상 브랜치를 거르지 않는다"


def test_ci_cancels_older_run_of_same_pull_request() -> None:
    """[platform/deployment] CI / 같은 pull request의 이전 실행 취소"""
    concurrency = _yaml(CI)["concurrency"]
    assert "github.event.pull_request.number" in concurrency["group"]
    assert concurrency["cancel-in-progress"] is True


def test_release_check_runs_only_for_main() -> None:
    """[platform/deployment] 배포 전 검사 / main으로 갈 때만"""
    jobs = _yaml(CI)["jobs"]
    assert set(jobs) == {"test", "release"}, "보호 규칙의 필수 검사 이름이다"
    assert "if" not in jobs["test"]
    assert jobs["release"]["if"] == "github.base_ref == 'main'"
    assert "bash deploy/check_release.sh" in [s.get("run") for s in jobs["release"]["steps"]]


def test_ci_uses_no_secrets() -> None:
    """[platform/deployment] CI / 비밀 없이 돈다"""
    text = CI.read_text(encoding="utf-8")
    assert "secrets." not in text
    for key in ("OPENAI_API_KEY", "YES24_API_KEY", "KAKAO_REST_API_KEY", "LIBRARY_BIGDATA_KEY"):
        assert key not in text, key


# --- 배포 워크플로 ---

DEPLOY_WORKFLOW = ROOT / ".github" / "workflows" / "deploy.yml"
DEPLOY_SCRIPT = DEPLOY / "deploy.sh"
DEPLOY_SECRETS = {
    "GCP_WORKLOAD_IDENTITY_PROVIDER",
    "GCP_SERVICE_ACCOUNT",
    "GCP_PROJECT_ID",
    "GCP_ZONE",
    "DEPLOY_SSH_TARGET",
}


def _deploy_job() -> dict:
    jobs = _yaml(DEPLOY_WORKFLOW)["jobs"]
    assert list(jobs) == ["deploy"], "배포 작업은 하나다"
    return jobs["deploy"]


def _deploy_runs() -> list[str]:
    return [step["run"] for step in _deploy_job()["steps"] if "run" in step]


def test_deploy_starts_only_from_button() -> None:
    """[platform/deployment] 배포 워크플로의 시작과 승인 / 버튼으로만 시작"""
    workflow = _yaml(DEPLOY_WORKFLOW)
    # PyYAML은 `on:`을 True로 읽는다
    triggers = workflow.get("on", workflow.get(True))
    assert list(triggers) == ["workflow_dispatch"]
    assert not (triggers["workflow_dispatch"] or {}).get("inputs")


def test_deploy_job_is_bound_to_environment() -> None:
    """[platform/deployment] 배포 워크플로의 시작과 승인 / 배포 환경에 묶임"""
    job = _deploy_job()
    assert job["environment"] == "demo"
    assert job["if"] == "github.ref == 'refs/heads/main'"


def test_deploy_runs_one_at_a_time() -> None:
    """[platform/deployment] 배포 워크플로의 시작과 승인 / 한 번에 하나"""
    concurrency = _yaml(DEPLOY_WORKFLOW)["concurrency"]
    assert concurrency["group"] == "deploy-demo"
    assert concurrency["cancel-in-progress"] is False


def test_deploy_logs_in_with_short_lived_token() -> None:
    """[platform/deployment] 배포 워크플로의 인증과 권한 / 짧은 토큰으로 로그인"""
    auth = [
        step
        for step in _deploy_job()["steps"]
        if step.get("uses", "").startswith("google-github-actions/auth@")
    ]
    assert len(auth) == 1
    assert auth[0]["with"] == {
        "workload_identity_provider": "${{ secrets.GCP_WORKLOAD_IDENTITY_PROVIDER }}",
        "service_account": "${{ secrets.GCP_SERVICE_ACCOUNT }}",
    }
    text = DEPLOY_WORKFLOW.read_text(encoding="utf-8")
    assert "credentials_json" not in text
    assert "PRIVATE KEY" not in text
    # 쓰는 값은 정해 둔 다섯 개뿐이고 SSH 키 값이 없다
    assert set(re.findall(r"secrets\.([A-Z0-9_]+)", text)) == DEPLOY_SECRETS


def test_deploy_permissions_are_minimal() -> None:
    """[platform/deployment] 배포 워크플로의 인증과 권한 / 권한은 둘뿐"""
    assert _yaml(DEPLOY_WORKFLOW)["permissions"] == {"contents": "read", "id-token": "write"}
    assert "permissions" not in _deploy_job()


def test_deploy_actions_are_pinned() -> None:
    """[platform/deployment] 배포 워크플로의 인증과 권한 / 액션 버전 고정"""
    uses = [step["uses"] for step in _deploy_job()["steps"] if "uses" in step]
    assert uses
    for item in uses:
        _, _, version = item.partition("@")
        assert version and version not in ("main", "master"), item


def test_deploy_runs_have_no_expressions() -> None:
    """[platform/deployment] 배포 워크플로의 인증과 권한 / 셸에 표현식을 넣지 않음"""
    runs = _deploy_runs()
    assert runs
    for run in runs:
        assert "${{" not in run, run


def test_ci_has_no_deploy_access() -> None:
    """[platform/deployment] 배포 워크플로의 인증과 권한 / CI는 그대로 비밀 없이"""
    text = CI.read_text(encoding="utf-8")
    assert "google-github-actions" not in text
    assert "id-token" not in text
    for name, job in _yaml(CI)["jobs"].items():
        assert "environment" not in job, name
    for name in DEPLOY_SECRETS:
        assert name not in text, name


def test_deploy_reaches_vm_through_tunnel() -> None:
    """[platform/deployment] 배포의 VM 접속 경로 / 터널로 들어감"""
    ssh = [run for run in _deploy_runs() if "gcloud compute ssh" in run]
    assert len(ssh) == 1
    assert "--tunnel-through-iap" in ssh[0]
    # main의 스크립트를 표준 입력으로 보낸다
    assert "< deploy/deploy.sh" in ssh[0]
    text = DEPLOY_WORKFLOW.read_text(encoding="utf-8")
    assert not re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", text)
    assert "sslip.io" not in text


# --- 배포 스크립트: 가짜 git·docker·curl로 실제로 돌려 본다 ---

FAKE_SECRET = "fake-secret-do-not-print"
OLD_COMMIT = "a" * 40
NEW_COMMIT = "b" * 40

FAKE_GIT = """#!/usr/bin/env bash
echo "git $*" >> "$FAKE_LOG"
case "$1 ${2:-} ${3:-}" in
  "rev-parse --abbrev-ref HEAD") echo "${FAKE_BRANCH:-main}" ;;
  "rev-parse HEAD "*)
    if [ -e "$FAKE_STATE/merged" ]; then echo "NEW"; else echo "OLD"; fi ;;
  "status "*) printf '%s' "${FAKE_DIRTY:-}" ;;
  "fetch "*) exit "${FAKE_FETCH_RC:-0}" ;;
  "merge "*)
    [ "${FAKE_MERGE_RC:-0}" = "0" ] || exit "$FAKE_MERGE_RC"
    touch "$FAKE_STATE/merged" ;;
esac
""".replace("NEW", NEW_COMMIT).replace("OLD", OLD_COMMIT)

FAKE_DOCKER = """#!/usr/bin/env bash
echo "docker $*" >> "$FAKE_LOG"
# 표준 입력을 읽는 명령 흉내(스크립트가 표준 입력으로 들어올 때 남은 줄을 먹는지 본다)
[ "${FAKE_READ_STDIN:-0}" = "1" ] && cat > /dev/null
case " $* " in
  *" exec "*)
    [ "${FAKE_BACKUP_RC:-0}" = "0" ] || exit "$FAKE_BACKUP_RC"
    printf '%s' "${FAKE_BACKUP_BYTES-dump-bytes}" ;;
  *" up "*) exit "${FAKE_UP_RC:-0}" ;;
  *" ps "*|*" ps") echo "app   running" ;;
  *" logs "*) echo "app log line" ;;
esac
"""

FAKE_CURL = """#!/usr/bin/env bash
echo "curl $*" >> "$FAKE_LOG"
printf '%s' "${FAKE_HTTP:-200}"
"""


class _DeployRun:
    def __init__(self, result: subprocess.CompletedProcess[str], home: Path) -> None:
        self.code = result.returncode
        self.output = result.stdout + result.stderr
        log = home / "calls.log"
        self.calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        self.backups = (
            sorted((home / "backups").glob("*.dump")) if (home / "backups").exists() else []
        )

    def index(self, needle: str) -> int:
        """그 말이 든 첫 호출의 자리. 없으면 실패한다."""
        for i, call in enumerate(self.calls):
            if needle in call:
                return i
        raise AssertionError(f"{needle!r} 호출이 없다: {self.calls}")

    def called(self, needle: str) -> bool:
        return any(needle in call for call in self.calls)


def _run_deploy(tmp_path: Path, *, via_stdin: bool = False, **fake: str) -> _DeployRun:
    """임시 HOME에서 배포 스크립트를 돌린다. 진짜 저장소와 Docker는 건드리지 않는다."""
    home = tmp_path / "home"
    repo = home / "chaekbang-agent"
    (repo / "deploy").mkdir(parents=True)
    (repo / "deploy" / ".env").write_text(
        f"DOMAIN=demo.example.test\nPOSTGRES_PASSWORD={FAKE_SECRET}\nOPENAI_API_KEY={FAKE_SECRET}\n",
        encoding="utf-8",
    )
    state = tmp_path / "state"
    state.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("git", FAKE_GIT), ("docker", FAKE_DOCKER), ("curl", FAKE_CURL)):
        path = bin_dir / name
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)
    env = {
        "HOME": str(home),
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "FAKE_LOG": str(home / "calls.log"),
        "FAKE_STATE": str(state),
        "DEPLOY_CHECK_TRIES": "3",
        "DEPLOY_CHECK_INTERVAL": "0",
        **fake,
    }
    if via_stdin:
        with DEPLOY_SCRIPT.open(encoding="utf-8") as script:
            result = subprocess.run(
                ["bash", "-s"],
                stdin=script,
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
    else:
        result = subprocess.run(
            ["bash", str(DEPLOY_SCRIPT)],
            stdin=subprocess.DEVNULL,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    return _DeployRun(result, home)


def test_fake_commands_record_calls(tmp_path: Path) -> None:
    """가짜 명령 틀: 부른 명령이 기록에 남는다."""
    run = _run_deploy(tmp_path)
    assert run.called("git rev-parse --abbrev-ref HEAD")


def test_deploy_script_succeeds_in_order(tmp_path: Path) -> None:
    """[platform/deployment] 배포 순서 / 성공하는 배포"""
    run = _run_deploy(tmp_path)
    assert run.code == 0, run.output
    backup = run.index("exec -T db")
    fetch = run.index("git fetch origin main")
    merge = run.index("git merge --ff-only origin/main")
    up = run.index("up -d --build")
    check = run.index("curl ")
    assert backup < fetch < merge < up < check
    assert "/ui/login/" in run.calls[check]
    assert len(run.backups) == 1 and run.backups[0].stat().st_size > 0
    assert OLD_COMMIT in run.output
    assert NEW_COMMIT in run.output
    assert run.backups[0].name in run.output


def test_deploy_script_backup_is_owner_only(tmp_path: Path) -> None:
    """[platform/deployment] 배포 순서 / 백업 파일은 소유자만 읽음"""
    previous = os.umask(0o002)
    try:
        run = _run_deploy(tmp_path)
    finally:
        os.umask(previous)
    assert run.code == 0, run.output
    assert stat.S_IMODE(run.backups[0].stat().st_mode) == 0o600


def test_deploy_script_stops_when_backup_fails(tmp_path: Path) -> None:
    """[platform/deployment] 배포 순서 / 백업 실패"""
    run = _run_deploy(tmp_path, FAKE_BACKUP_RC="1")
    assert run.code != 0
    assert not run.called("git fetch")
    assert not run.called("git merge")
    assert not run.called(" up ")


def test_deploy_script_stops_on_empty_backup(tmp_path: Path) -> None:
    """[platform/deployment] 배포 순서 / 빈 백업 파일"""
    run = _run_deploy(tmp_path, FAKE_BACKUP_BYTES="")
    assert run.code != 0
    assert not run.called("git fetch")
    assert not run.called("git merge")
    assert not run.called(" up ")


def test_deploy_script_stops_when_not_on_main(tmp_path: Path) -> None:
    """[platform/deployment] 배포 순서 / main 브랜치가 아님"""
    run = _run_deploy(tmp_path, FAKE_BRANCH="HEAD")
    assert run.code != 0
    assert not run.called("exec -T db")
    assert not run.called(" up ")
    assert "HEAD" in run.output
    assert not run.backups


def test_deploy_script_stops_on_local_changes(tmp_path: Path) -> None:
    """[platform/deployment] 배포 순서 / 고친 파일이 있음"""
    run = _run_deploy(tmp_path, FAKE_DIRTY=" M deploy/Caddyfile")
    assert run.code != 0
    assert not run.called("exec -T db")
    assert not run.called(" up ")
    assert not run.backups


def test_deploy_script_stops_when_not_fast_forward(tmp_path: Path) -> None:
    """[platform/deployment] 배포 순서 / 빨리 감기가 안 됨"""
    run = _run_deploy(tmp_path, FAKE_MERGE_RC="1")
    assert run.code != 0
    assert not run.called(" up ")
    assert len(run.backups) == 1
    assert run.backups[0].name in run.output


def test_deploy_script_fails_when_login_does_not_answer(tmp_path: Path) -> None:
    """[platform/deployment] 배포 실패 때의 동작 / 로그인 화면이 응답하지 않음"""
    run = _run_deploy(tmp_path, FAKE_HTTP="502")
    assert run.code != 0
    # 정해진 횟수만큼만 다시 본다
    assert sum("curl " in call for call in run.calls) == 3
    assert OLD_COMMIT in run.output
    assert run.backups[0].name in run.output
    assert "deploy/README.md" in run.output and "10" in run.output


def test_deploy_script_never_rolls_back(tmp_path: Path) -> None:
    """[platform/deployment] 배포 실패 때의 동작 / 자동으로 되돌리지 않음"""
    run = _run_deploy(tmp_path, FAKE_HTTP="502")
    assert run.code != 0
    for word in ("pg_restore", "dropdb", "git checkout", "git reset", " down", "volume"):
        assert not run.called(word), word
    # 스크립트에 그런 명령이 아예 없다
    text = "\n".join(_lines(DEPLOY_SCRIPT))
    for word in ("pg_restore", "dropdb", "git checkout", "git reset", "compose down", " down "):
        assert word not in text, word


def test_deploy_script_prints_no_logs_or_env_values(tmp_path: Path) -> None:
    """[platform/deployment] 배포 실패 때의 동작 / 앱 로그와 환경 값을 내보내지 않음"""
    for fake in ({"FAKE_HTTP": "502"}, {"FAKE_UP_RC": "1"}, {}):
        run = _run_deploy(tmp_path / str(len(fake)) / next(iter(fake), "ok"), **fake)
        assert not run.called(" logs"), run.calls
        assert FAKE_SECRET not in run.output
        assert "app log line" not in run.output
    text = DEPLOY_SCRIPT.read_text(encoding="utf-8")
    assert "set -x" not in text and "xtrace" not in text


def test_deploy_script_runs_from_stdin(tmp_path: Path) -> None:
    """[platform/deployment] 배포 순서 / 성공하는 배포 (표준 입력으로 넣어도 끝까지 돈다)"""
    run = _run_deploy(tmp_path, via_stdin=True, FAKE_READ_STDIN="1")
    assert run.code == 0, run.output
    assert run.index("exec -T db") < run.index("up -d --build") < run.index("curl ")
    assert NEW_COMMIT in run.output


def test_deploy_readme_names_the_same_secrets() -> None:
    """배포 문서(14절)의 값 이름 다섯 개가 워크플로가 쓰는 이름과 같다."""
    readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
    section = readme.split("## 14. 버튼으로 배포", 1)[1]
    rows = set(re.findall(r"^\| `([A-Z0-9_]+)` \|", section, flags=re.MULTILINE))
    assert rows == DEPLOY_SECRETS


# --- 배포 전 검사 스크립트: 가짜 git·uv·docker·curl로 돌려 본다 ---

RELEASE_SCRIPT = DEPLOY / "check_release.sh"

FAKE_RELEASE_GIT = """#!/usr/bin/env bash
echo "git $*" >> "$FAKE_LOG"
if [ "$1 $2" = "worktree add" ]; then mkdir -p "$4"; fi
"""

# `python -c <코드> tables|rows`의 마지막 인자로 무엇을 묻는지 안다
FAKE_RELEASE_UV = """#!/usr/bin/env bash
case "${@: -1}" in
  tables) echo "uv tables" >> "$FAKE_LOG"; echo "${FAKE_TABLES:-0}" ;;
  rows)
    echo "uv rows" >> "$FAKE_LOG"
    if [ -e "$FAKE_STATE/started" ]; then loans="${FAKE_LOANS_AFTER:-7}"; else loans=7; fi
    printf 'libraries=2\nloans=%s\n' "$loans" ;;
  *) echo "uv $*" >> "$FAKE_LOG" ;;
esac
"""

FAKE_RELEASE_DOCKER = """#!/usr/bin/env bash
echo "docker $*" >> "$FAKE_LOG"
case "$1" in
  build) exit "${FAKE_BUILD_RC:-0}" ;;
  run) touch "$FAKE_STATE/started" ;;
  inspect) echo "${FAKE_RUNNING:-true}" ;;
  logs) echo "app log line" ;;
esac
"""


def _run_release(tmp_path: Path, **fake: str) -> _DeployRun:
    """가짜 명령만 보이는 환경에서 배포 전 검사를 돌린다. 진짜 DB와 Docker는 건드리지 않는다."""
    home = tmp_path / "home"
    state = tmp_path / "state"
    bin_dir = tmp_path / "bin"
    for folder in (home, state, bin_dir):
        folder.mkdir(parents=True)
    commands = {
        "git": FAKE_RELEASE_GIT,
        "uv": FAKE_RELEASE_UV,
        "docker": FAKE_RELEASE_DOCKER,
        "curl": FAKE_CURL,
    }
    for name, body in commands.items():
        path = bin_dir / name
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)
    result = subprocess.run(
        ["bash", str(RELEASE_SCRIPT)],
        stdin=subprocess.DEVNULL,
        env={
            "HOME": str(home),
            "TMPDIR": str(tmp_path),
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "FAKE_LOG": str(home / "calls.log"),
            "FAKE_STATE": str(state),
            "DATABASE_URL": "postgresql+asyncpg://u:p@localhost:5432/check",
            "RELEASE_CHECK_TRIES": "3",
            "RELEASE_CHECK_INTERVAL": "0",
            **fake,
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return _DeployRun(result, home)


def test_release_check_starts_new_image_on_old_data(tmp_path: Path) -> None:
    """[platform/deployment] 배포 전 검사 / 새 이미지가 이전 데이터 위에서 뜸"""
    run = _run_release(tmp_path)
    assert run.code == 0, run.output
    order = [
        run.index("uv tables"),
        run.index("git worktree add"),
        run.index("alembic upgrade head"),
        run.index("scripts/seed.py"),
        run.index("uv rows"),
        run.index("docker build"),
        run.index("docker run"),
        run.index("curl "),
    ]
    assert order == sorted(order)
    assert run.calls.count("uv rows") == 2
    assert "origin/main" in run.calls[run.index("git worktree add")]
    assert "/ui/login/" in run.calls[run.index("curl ")]
    # 만든 컨테이너와 worktree를 치운다
    assert run.called("docker rm -f") and run.called("git worktree remove")


def test_release_check_stops_when_build_fails(tmp_path: Path) -> None:
    """[platform/deployment] 배포 전 검사 / 이미지를 만들지 못함"""
    run = _run_release(tmp_path, FAKE_BUILD_RC="1")
    assert run.code != 0
    assert run.called("docker build")
    assert not run.called("docker run")


@pytest.mark.parametrize(
    "fake", [{"FAKE_HTTP": "000"}, {"FAKE_HTTP": "000", "FAKE_RUNNING": "false"}]
)
def test_release_check_fails_when_app_does_not_start(tmp_path: Path, fake: dict[str, str]) -> None:
    """[platform/deployment] 배포 전 검사 / 마이그레이션이 실패함"""
    run = _run_release(tmp_path, **fake)
    assert run.code != 0
    assert sum("curl " in call for call in run.calls) <= 3
    assert "app log line" in run.output
    assert run.called("docker rm -f")


def test_release_check_fails_when_rows_change(tmp_path: Path) -> None:
    """[platform/deployment] 배포 전 검사 / 데이터가 사라짐"""
    run = _run_release(tmp_path, FAKE_LOANS_AFTER="3")
    assert run.code != 0
    assert "loans=7" in run.output and "loans=3" in run.output
    assert "libraries=" not in run.output.split("실패:", 1)[1]


def test_release_check_refuses_database_with_tables(tmp_path: Path) -> None:
    """[platform/deployment] 배포 전 검사 / 빈 DB가 아님"""
    run = _run_release(tmp_path, FAKE_TABLES="5")
    assert run.code != 0
    assert run.calls == ["uv tables"]
