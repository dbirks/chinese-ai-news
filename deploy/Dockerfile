# One image runs both processes: `cain api` (serves the SPA + /api) and `cain worker`.
# ---- web build ----
FROM node:26-trixie-slim@sha256:0266f6c9d930c7e62881a56f737231ea23fc02b0e96703da0784a09032f71389 AS web
ARG PNPM_VERSION=12.23.0
# Checksum of https://github.com/pnpm/pnpm/releases/download/v12.23.0/pnpm-linux-x64.tar.gz
# (computed from that exact asset; the pnpm release ships no checksum file). Bump together with PNPM_VERSION.
ARG PNPM_SHA256=b515e29f2ac1adc0fbe63173414a6682827baff24f17e7ad3476821bdef236ac
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates && rm -rf /var/lib/apt/lists/* \
 && curl -fsSL -o /tmp/pnpm.tar.gz "https://github.com/pnpm/pnpm/releases/download/v${PNPM_VERSION}/pnpm-linux-x64.tar.gz" \
 && echo "${PNPM_SHA256}  /tmp/pnpm.tar.gz" | sha256sum -c - \
 && tar -xz -C /usr/local/bin -f /tmp/pnpm.tar.gz \
 && rm /tmp/pnpm.tar.gz \
 && ls /usr/local/bin | grep -q pnpm
WORKDIR /src/web
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm exec vite build

# ---- python deps ----
FROM ghcr.io/astral-sh/uv:0.13.10-python3.14-trixie-slim@sha256:b093dbbd7963c765325ecdf866d42915f5327e135569f9dae9c77cac63559bf2 AS py
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app/server
COPY server/pyproject.toml server/uv.lock server/README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY server/ ./
RUN uv sync --frozen --no-dev

# ---- runtime ----
FROM python:3.14-slim-trixie@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604
RUN useradd -r -u 10001 -m cain
WORKDIR /app/server
COPY --from=py /app/server /app/server
COPY --from=web /src/web/dist /app/web/dist
# Only the methodology document is read at runtime (cain.api.public -> /app/docs/METHODOLOGY.md).
COPY docs/METHODOLOGY.md /app/docs/METHODOLOGY.md
ENV PATH="/app/server/.venv/bin:$PATH" \
    CAIN_WEB_DIST=/app/web/dist \
    PYTHONUNBUFFERED=1
USER cain
EXPOSE 8000
CMD ["cain", "api", "--host", "0.0.0.0", "--port", "8000"]
