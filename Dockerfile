# One image for both services and (later) the sync job.
#   app service:  SERVICE=app  (default)
#   mcp service:  SERVICE=mcp
# Cloud Run sets PORT.

FROM node:22-slim AS portal
WORKDIR /portal
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"
WORKDIR /srv/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/ ./
RUN uv sync --frozen --no-dev
COPY --from=portal /portal/out /srv/portal
ENV PORTAL_DIR=/srv/portal SERVICE=app PORT=8080
RUN useradd --system --uid 10001 app
USER app
EXPOSE 8080
# Keep idle connections open longer than proxies and tunnels do (uvicorn's default is
# 5 s). Otherwise a proxy can reuse a connection uvicorn already closed and answer 504.
CMD ["sh", "-c", "exec uvicorn getmatics.${SERVICE}_service.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*' --timeout-keep-alive 75"]
