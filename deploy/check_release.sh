#!/usr/bin/env bash
# 배포 전 검사: 지금 main의 데이터가 든 DB에 새 앱 이미지가 뜨는지 본다.
# main으로 가는 pull request의 CI(.github/workflows/ci.yml의 release 작업)가 부른다. VM에서는 쓰지 않는다.
#
# 순서: 빈 DB 확인 → main 코드로 마이그레이션·시드 → 새 이미지 만들기 → 그 DB에 띄우기
#       → 로그인 화면 확인 → 행 수 비교
#
# 필요한 값: DATABASE_URL(표가 없는 빈 DB), SEED_ADMIN_PASSWORD, SEED_KIOSK_PASSWORD(가짜 값)
# 가짜 데이터만 다루므로 실패하면 앱 로그를 보여 준다(VM에서 도는 deploy.sh와 다르다).
set -euo pipefail

BASE_REF="${RELEASE_CHECK_BASE:-origin/main}"
TRIES="${RELEASE_CHECK_TRIES:-60}"
INTERVAL="${RELEASE_CHECK_INTERVAL:-2}"
PORT="${RELEASE_CHECK_PORT:-18000}"
IMAGE="chaekbang-release-check"
CONTAINER="chaekbang-release-check"

: "${DATABASE_URL:?DATABASE_URL이 필요합니다(빈 DB)}"
export DATABASE_URL

cd "$(dirname "${BASH_SOURCE[0]}")/.."
work="$(mktemp -d)"
base="$work/base"

cleanup() {
  docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
  git worktree remove --force "$base" >/dev/null 2>&1 || true
  rm -rf "$work"
}

fail() {
  echo "실패: $1"
  exit 1
}

# DB에 묻는 일은 앱의 의존성(asyncpg)으로 한다. psql이 없어도 된다.
QUERY='
import asyncio, os, sys
import asyncpg

async def main():
    conn = await asyncpg.connect(os.environ["DATABASE_URL"].replace("+asyncpg", ""))
    try:
        if sys.argv[1] == "tables":
            sql = "SELECT count(*) FROM pg_tables WHERE schemaname = $1"
            print(await conn.fetchval(sql, "public"))
        else:
            for table in ("libraries", "staff_users", "members", "holdings", "loans"):
                rows = await conn.fetchval(f"SELECT count(*) FROM {table}")
                print(f"{table}={rows}")
    finally:
        await conn.close()

asyncio.run(main())
'
query() {
  uv run --frozen python -c "$QUERY" "$1"
}

# 1. 빈 DB에서만 시작한다. 주소를 잘못 주어도 쓰던 DB를 건드리지 않는다
tables="$(query tables)" || fail "DB에 연결할 수 없습니다."
[ "$tables" = "0" ] || fail "빈 DB가 아닙니다(표 ${tables}개). 아무것도 바꾸지 않았습니다."

trap cleanup EXIT

# 2. 배포된 쪽(main)의 코드로 스키마와 시드 데이터를 만든다
echo "== $BASE_REF 코드로 마이그레이션과 시드"
git worktree add --detach "$base" "$BASE_REF"
(
  cd "$base"
  uv run --frozen --no-dev alembic upgrade head
  uv run --frozen --no-dev python scripts/seed.py
) || fail "$BASE_REF 코드로 DB를 만들지 못했습니다."
before="$(query rows)" || fail "행 수를 읽지 못했습니다."
echo "$before"

# 3. 새 이미지를 만들어 그 DB에 띄운다. 시작 스크립트가 새 마이그레이션을 적용한다
echo "== 새 앱 이미지"
docker build -t "$IMAGE" . || fail "앱 이미지를 만들지 못했습니다."
# 컨테이너 안의 localhost는 컨테이너 자신이라 DB 주소를 호스트 이름으로 바꾼다
container_url="${DATABASE_URL/@localhost/@host.docker.internal}"
docker run -d --name "$CONTAINER" \
  --add-host host.docker.internal:host-gateway \
  -p "127.0.0.1:$PORT:8000" \
  -e DATABASE_URL="$container_url" \
  -e EMBEDDING_QUERY_ENABLED=false \
  "$IMAGE" >/dev/null || fail "앱 컨테이너를 띄우지 못했습니다."

# 4. 로그인 화면. 마이그레이션이 실패하면 앱이 꺼지므로 그때는 더 기다리지 않는다
code=""
for ((i = 1; i <= TRIES; i++)); do
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 \
    "http://127.0.0.1:$PORT/ui/login/" 2>/dev/null || true)"
  [ "$code" = "200" ] && break
  [ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER")" = "true" ] || break
  sleep "$INTERVAL"
done
if [ "$code" != "200" ]; then
  echo "== 앱 로그"
  docker logs --tail 100 "$CONTAINER" 2>&1 || true
  fail "로그인 화면이 응답하지 않습니다(마지막 응답: ${code:-없음})."
fi

# 5. 데이터가 그대로인지
after="$(query rows)" || fail "띄운 뒤 행 수를 읽지 못했습니다."
if [ "$before" != "$after" ]; then
  echo "실패: 띄운 뒤 행 수가 달라졌습니다(< 앞, > 뒤)."
  diff <(echo "$before") <(echo "$after") || true
  exit 1
fi

echo "배포 전 검사 통과"
