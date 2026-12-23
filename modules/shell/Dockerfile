# syntax=docker/dockerfile:1
FROM --platform=$BUILDPLATFORM node:24-alpine AS host
WORKDIR /src/web
COPY apps/web/package*.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY apps/sdk /src/sdk
COPY apps/web/tsconfig.json apps/web/vite.config.ts ./
COPY apps/web/src src
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.13.5 AS uv
FROM python:3.13-slim-bookworm
WORKDIR /app/api
ENV PATH="/app/api/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY apps/api/pyproject.toml apps/api/uv.lock ./
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project --no-managed-python --link-mode=copy
COPY apps/api/src/ src/
COPY apps/web/static/document.html /app/web/static/
COPY --from=host /src/web/static/dist /app/web/static/dist
ENV SHELL_ADDR=:8080 SHELL_CONFIG=/config/application.json
USER 65532:65532
EXPOSE 8080
HEALTHCHECK --interval=5s --timeout=4s --retries=6 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8080/readyz', timeout=3).close()"]
ENTRYPOINT ["python", "-m", "src.main"]
