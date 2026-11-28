# One image runs both processes: `cain api` (serves the SPA + /api) and `cain worker`.
# ---- web build ----
FROM node:26-trixie-slim AS web
ARG PNPM_VERSION=12.23.0
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates && rm -rf /var/lib/apt/lists/* \
 && curl -fsSL "https://github.com/pnpm/pnpm/releases/download/v${PNPM_VERSION}/pnpm-linux-x64.tar.gz" | tar -xz -C /usr/local/bin \
 && ls /usr/local/bin | grep -q pnpm
WORKDIR /src/web
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm exec vite build

# ---- python deps ----
FROM ghcr.io/astral-sh/uv:0.13.10-python3.14-trixie-slim AS py
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app/server
COPY server/pyproject.toml server/uv.lock server/README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY server/ ./
RUN uv sync --frozen --no-dev

# ---- runtime ----
FROM python:3.14-slim-trixie
RUN useradd -r -u 10001 -m cain
WORKDIR /app/server
COPY --from=py /app/server /app/server
COPY --from=web /src/web/dist /app/web/dist
COPY docs/ /app/docs/
ENV PATH="/app/server/.venv/bin:$PATH" \
    CAIN_WEB_DIST=/app/web/dist \
    PYTHONUNBUFFERED=1
USER cain
EXPOSE 8000
CMD ["cain", "api", "--host", "0.0.0.0", "--port", "8000"]
