"""platform/deployment 스펙 테스트: 배포 묶음과 CI 파일을 읽어 검사한다.

실제로 띄워야 보이는 동작(빈 DB 시작, HTTPS, `/` 넘김)은 확인 절차
(check-samples/add-deploy.md)로 본다. 운영자 경로의 IP 제한도 실제로 막히는지는
확인 절차(C10)로 본다.
"""

import re
import shutil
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
# 앱이 읽지 않고 compose와 앞단만 쓰는 키
FRONT_KEYS = {"DOMAIN", "OPERATOR_ALLOWED_IPS", "POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB"}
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
    # PyYAML은 `on:`을 True로 읽는다
    triggers = workflow.get("on", workflow.get(True))
    assert triggers["push"]["branches"] == ["main"]
    assert "pull_request" in triggers
    runs = _ci_steps()
    assert "uv run ruff check ." in runs
    assert "uv run ruff format --check ." in runs
    assert "uv run pytest" in runs
    db = workflow["jobs"]["test"]["services"]["db"]
    assert db["image"] == _yaml(DEV_COMPOSE)["services"]["db"]["image"]
    for step in workflow["jobs"]["test"]["steps"]:
        uses = step.get("uses")
        if uses:
            assert "@" in uses and not uses.endswith(("@main", "@master")), uses


def test_ci_uses_no_secrets() -> None:
    """[platform/deployment] CI / 비밀 없이 돈다"""
    text = CI.read_text(encoding="utf-8")
    assert "secrets." not in text
    for key in ("OPENAI_API_KEY", "YES24_API_KEY", "KAKAO_REST_API_KEY", "LIBRARY_BIGDATA_KEY"):
        assert key not in text, key
