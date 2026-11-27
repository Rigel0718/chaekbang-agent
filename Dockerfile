# 앱 이미지. 배포용 compose(deploy/docker-compose.yml)가 빌드한다.
# 잠금 파일(uv.lock)대로 실행 의존성만 넣는다. 개발 의존성과 torch는 넣지 않는다(임베딩은 TEI 컨테이너).
# 비밀(.env)과 저장소에 넣지 않는 데이터는 .dockerignore가 빌드 문맥에서 빼고,
# 이미지에는 아래에서 이름을 적은 파일만 복사한다.
FROM ghcr.io/astral-sh/uv:0.9.5 AS uv

FROM python:3.12.12-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# 의존성 층을 먼저 만든다. 소스만 바뀌면 이 층을 다시 쓴다.
COPY pyproject.toml uv.lock ./
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    uv sync --frozen --no-dev --no-install-project

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app
COPY scripts ./scripts
COPY docker/app/start.sh /start.sh

RUN useradd --system --no-create-home --uid 10001 chaekbang
USER chaekbang

EXPOSE 8000
CMD ["sh", "/start.sh"]
