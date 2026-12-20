#!/usr/bin/env bash
# VM에서 매일 도는 DB 백업: 백업 → GCS 버킷에 업로드 → VM의 오래된 백업 정리.
# systemd 타이머(deploy/systemd/)가 부른다. 손으로 돌릴 때는 VM에서 `bash deploy/backup.sh`다.
# 설정과 확인은 deploy/README.md 9절, 복원은 10절(같은 서버)과 15절(새 서버)에 있다.
#
# 지킬 것
# - 업로드가 성공한 뒤에만 지운다. 실패하면 VM의 백업을 하나도 지우지 않는다.
# - 토큰, deploy/.env의 비밀 값, DB 내용을 출력하지 않는다. 토큰은 명령 인자에도 넣지 않는다.
# - 배포가 도는 중에 이 파일을 바꿀 수 있으므로 본문은 함수에 두고 마지막 줄에서 부른다.
set -euo pipefail

KEEP_DAILY=3
KEEP_DEPLOY=5
DIGITS8='[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]'
DIGITS6='[0-9][0-9][0-9][0-9][0-9][0-9]'
METADATA_TOKEN_URL='http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token'

stop() {
  echo "실패: $1" >&2
  exit 1
}

# 이름이 시각 순이라 뒤쪽이 최근이다. 인자: 남길 개수, 파일들(이름순)
prune() {
  local keep="$1"
  shift
  while [ "$#" -gt "$keep" ]; do
    rm -f -- "$1"
    shift
  done
}

main() {
  local repo="$HOME/chaekbang-agent"
  local backup_dir="$HOME/backups"
  local tries="${BACKUP_READY_TRIES:-60}"
  local interval="${BACKUP_READY_INTERVAL:-5}"
  local compose=(docker compose -f deploy/docker-compose.yml)

  cd "$repo"
  mkdir -p "$backup_dir"
  chmod 700 "$backup_dir"

  # 1. DB가 준비될 때까지 기다린다(VM이 막 켜졌을 때)
  local ready="" i
  for ((i = 1; i <= tries; i++)); do
    # shellcheck disable=SC2016  # 변수는 컨테이너 안에서 풀린다
    if "${compose[@]}" exec -T db sh -c 'pg_isready -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
      </dev/null >/dev/null 2>&1; then
      ready=1
      break
    fi
    sleep "$interval"
  done
  [ -n "$ready" ] || stop "DB가 준비되지 않았습니다. 백업하지 않았습니다."

  # 2. 백업. 다 받은 뒤에 제 이름을 붙여, 중간에 끊긴 파일이 백업으로 보이지 않게 한다
  local name
  name="chaekbang-daily-$(date +%Y%m%d-%H%M%S).dump"
  local backup="$backup_dir/$name"
  partial="$backup.partial" # 함수가 끝난 뒤의 trap도 읽으므로 local이 아니다
  trap 'rm -f -- "$partial"' EXIT
  (umask 077 && : >"$partial")
  # shellcheck disable=SC2016  # 변수는 컨테이너 안에서 풀린다
  "${compose[@]}" exec -T db sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' \
    </dev/null >"$partial" || stop "백업 명령이 실패했습니다."
  [ -s "$partial" ] || stop "백업 파일이 비어 있습니다."
  mv -- "$partial" "$backup"
  echo "백업 파일: $name ($(stat -c %s "$backup")바이트)"

  # 3. 업로드. 실패하면 방금 만든 파일과 예전 백업을 모두 남긴다
  local kept="VM의 백업은 모두 남겼습니다(~/backups)."
  local bucket
  bucket="$(sed -n 's/^BACKUP_BUCKET=//p' deploy/.env | head -n 1)"
  [ -n "$bucket" ] || stop "deploy/.env에 BACKUP_BUCKET이 없습니다. $kept"

  local token
  token="$(curl -sf --connect-timeout 5 --max-time 15 --retry 3 \
    -H 'Metadata-Flavor: Google' "$METADATA_TOKEN_URL" </dev/null |
    sed -n 's/.*"access_token" *: *"\([^"]*\)".*/\1/p')" || token=""
  [ -n "$token" ] || stop "VM의 접근 토큰을 받지 못했습니다. $kept"

  # Content-MD5: 받은 쪽이 내용을 확인한다. generation-match 0: 같은 이름이 없을 때만 만든다.
  # 토큰은 표준 입력의 curl 설정으로 넘긴다(프로세스 목록에 보이지 않게)
  local md5 code
  md5="$(openssl md5 -binary "$backup" | base64)"
  code="$(printf 'header = "Authorization: Bearer %s"\n' "$token" |
    curl -sS -K - -o /dev/null -w '%{http_code}' \
      --connect-timeout 10 --max-time 900 --retry 3 \
      -H "Content-MD5: $md5" \
      -H 'Content-Type: application/octet-stream' \
      -H 'x-goog-if-generation-match: 0' \
      -T "$backup" \
      "https://storage.googleapis.com/$bucket/daily/$name")" ||
    stop "버킷에 올리지 못했습니다(응답: ${code:-없음}). $kept"
  [ "$code" = "200" ] || stop "버킷이 업로드를 받지 않았습니다(응답: $code). $kept"
  echo "업로드 끝: daily/$name"

  # 4. 정리. 이름이 정확히 맞는 두 종류만 지운다(손 백업과 다른 파일은 그대로)
  shopt -s nullglob
  prune "$KEEP_DAILY" "$backup_dir"/chaekbang-daily-$DIGITS8-$DIGITS6.dump
  prune "$KEEP_DEPLOY" "$backup_dir"/chaekbang-$DIGITS8-$DIGITS6.dump
  echo "백업 끝"
}

main "$@"
