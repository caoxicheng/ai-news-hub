FROM python:3.12-slim-bookworm AS base
WORKDIR /srv/backend

FROM base AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.4 /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache

FROM base AS runtime
COPY --from=build /srv/backend/.venv ./.venv
COPY app ./app
COPY alembic.ini ./
COPY alembic ./alembic
RUN mkdir uploads && chown 10001:10001 uploads
USER 10001:10001
EXPOSE 8000
# 仅在受信的 Compose 内网使用，禁止直接发布 8000 端口。
CMD [".venv/bin/uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
