#!/bin/sh
# 앱 컨테이너 시작 스크립트. 마이그레이션을 최신으로 적용한 뒤 서버를 띄운다.
# 마이그레이션이 실패하면 set -e로 여기서 멈추고 서버를 띄우지 않는다(0이 아닌 종료 코드).
# 앱 포트는 compose 안에서만 닿으므로(앞단 Caddy만 바깥에 연다) 앞단이 붙인 전달 헤더를 믿는다.
# 워커는 하나다. 끝난 대화 지우기 작업이 프로세스마다 돈다. 로그인 실패 기록(app/core/login_limit.py)도
# 프로세스 메모리에 있어, 워커를 늘리면 기록이 나뉘므로 DB로 옮겨야 한다.
set -eu

alembic upgrade head
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips '*'
