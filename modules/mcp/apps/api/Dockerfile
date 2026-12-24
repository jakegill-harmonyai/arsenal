FROM ghcr.io/astral-sh/uv:0.13.5 AS uv
FROM python:3.13-slim-bookworm
WORKDIR /platform/modules/mcp/apps/api
ENV PATH="/platform/modules/mcp/apps/api/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
COPY --from=management-sdk . /platform/modules/ontology/apps/sdk/management/
COPY pyproject.toml uv.lock ./
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable --no-managed-python --link-mode=copy
COPY src/ src/
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=4s --retries=6 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health', timeout=3).close()"]
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
