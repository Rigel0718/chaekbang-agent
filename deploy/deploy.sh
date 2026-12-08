#!/usr/bin/env bash
# VM에서 도는 배포 순서: 백업 → main 최신으로 맞추기 → 다시 빌드해 띄우기 → 로그인 화면 확인.
# 배포 워크플로(.github/workflows/deploy.yml)가 이 파일을 SSH의 표준 입력으로 보낸다.
# 손으로 돌릴 때는 VM에서 `bash deploy/deploy.sh`다. 설명은 deploy/README.md 14절에 있다.
#
# 지킬 것
# - 실패해도 되돌리지 않는다. 이전 커밋과 백업 파일 이름만 알린다(되돌리기는 README 10절, 사람이 한다).
# - 실행 기록이 공개다. 앱 로그와 deploy/.env의 값을 출력하지 않는다. 명령을 그대로 찍는 옵션도 쓰지 않는다.
# - 표준 입력으로 들어오므로 본문은 함수 하나에 두고 마지막 줄에서 부른다.
#   안에서 부르는 명령은 표준 입력을 /dev/null로 돌린다(남은 스크립트를 먹지 않게).
set -euo pipefail

main() {
  local repo="$HOME/chaekbang-agent"
  local backup_dir="$HOME/backups"
  local tries="${DEPLOY_CHECK_TRIES:-60}"
  local interval="${DEPLOY_CHECK_INTERVAL:-5}"
  local compose=(docker compose -f deploy/docker-compose.yml)

  cd "$repo"

  # 1. 저장소 상태: main이고 고친 파일이 없어야 한다
  local branch
  branch="$(git rev-parse --abbrev-ref HEAD </dev/null)"
  if [ "$branch" != "main" ]; then
    echo "멈춤: VM의 저장소가 main 브랜치가 아닙니다(지금: $branch). 'git switch main' 뒤에 다시 배포하세요."
    exit 1
  fi
  if [ -n "$(git status --porcelain --untracked-files=no </dev/null)" ]; then
    echo "멈춤: VM의 저장소에 고친 파일이 있습니다. 'git status'로 보고 정리한 뒤 다시 배포하세요."
    exit 1
  fi

  local before
  before="$(git rev-parse HEAD </dev/null)"
  echo "이전 커밋: $before"

  # 2. 백업. 실패하거나 비어 있으면 코드를 바꾸지 않는다
  mkdir -p "$backup_dir"
  chmod 700 "$backup_dir"
  local backup
  backup="$backup_dir/chaekbang-$(date +%Y%m%d-%H%M%S).dump"
  local backup_name="${backup##*/}"
  # 백업에는 회원 값이 들어 있다. 파일을 소유자만 읽게 먼저 만들어 둔다
  # (umask는 이 한 줄에만 건다. 저장소 파일의 권한까지 바꾸면 빌드한 앱이 못 읽는다)
  (umask 077 && : >"$backup")
  # shellcheck disable=SC2016  # $POSTGRES_USER는 컨테이너 안에서 풀린다
  if ! "${compose[@]}" exec -T db sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' </dev/null >"$backup"; then
    rm -f "$backup"
    echo "멈춤: 백업이 실패했습니다. 코드는 바꾸지 않았습니다."
    exit 1
  fi
  if [ ! -s "$backup" ]; then
    rm -f "$backup"
    echo "멈춤: 백업 파일이 비어 있습니다. 코드는 바꾸지 않았습니다."
    exit 1
  fi
  echo "백업 파일: $backup_name"

  # 여기부터의 실패는 같은 안내로 끝낸다
  fail() {
    echo "실패: $1"
    echo "이전 커밋: $before"
    echo "백업 파일: $backup_name (~/backups)"
    echo "서비스 상태:"
    "${compose[@]}" ps </dev/null || true
    echo "자동으로 되돌리지 않았습니다. 로그는 VM에서 deploy/README.md 11절, 되돌리기는 deploy/README.md 10절을 보세요."
    exit 1
  }

  # 3. main 최신으로 맞추기(빨리 감기만)
  git fetch origin main </dev/null || fail "main을 받아 오지 못했습니다."
  git merge --ff-only origin/main </dev/null || fail "빨리 감기로 맞출 수 없습니다."
  local after
  after="$(git rev-parse HEAD </dev/null)"

  # 4. 다시 빌드해 띄우기. 앱은 시작할 때 마이그레이션을 적용한다
  "${compose[@]}" up -d --build </dev/null || fail "띄우기가 실패했습니다(새 커밋: $after)."

  # 5. 로그인 화면 확인. VM 안에서 앞단(Caddy)을 거쳐 본다
  local domain
  domain="$(sed -n 's/^DOMAIN=//p' deploy/.env | head -n 1)"
  [ -n "$domain" ] || fail "deploy/.env에 DOMAIN이 없습니다(새 커밋: $after)."
  local code="" i
  for ((i = 1; i <= tries; i++)); do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 \
      --resolve "$domain:443:127.0.0.1" "https://$domain/ui/login/" </dev/null 2>/dev/null || true)"
    [ "$code" = "200" ] && break
    sleep "$interval"
  done
  [ "$code" = "200" ] || fail "로그인 화면이 응답하지 않습니다(마지막 응답: ${code:-없음}, 새 커밋: $after)."

  echo "배포 끝"
  echo "이전 커밋: $before"
  echo "새 커밋: $after"
  echo "백업 파일: $backup_name (~/backups)"
}

main "$@"
