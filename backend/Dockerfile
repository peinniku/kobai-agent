# ビルドコンテキストはリポジトリのルート（domain/ を同梱するため）
FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 \
    TZ=Asia/Tokyo KOBAI_DOMAIN_DIR=/app/domain
RUN pip install --no-cache-dir uv==0.10.9
WORKDIR /app/backend

COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY backend/ ./
COPY domain/ /app/domain/
RUN uv sync --frozen --no-dev

# 原本の保存先（compose ではボリュームを重ねる。所有者を app にしておく）
RUN mkdir -p /app/backend/var/storage && useradd --create-home --uid 10001 app && chown -R app /app
USER app
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --retries=5 CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
CMD ["sh", "-c", "uv run --no-sync alembic upgrade head && uv run --no-sync python -m app.seed.run && exec uv run --no-sync uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --timeout-graceful-shutdown 5"]
