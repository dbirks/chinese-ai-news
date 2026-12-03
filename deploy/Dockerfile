# One image runs both processes: `cain api` (serves the SPA + /api) and `cain worker`.
# ---- web build ----
FROM node:26-trixie-slim@sha256:0266f6c9d930c7e62881a56f737231ea23fc02b0e96703da0784a09032f71389 AS web
# pnpm is downloaded by version and verified against a sha256. Both values are build args that reach a
# shell, so they are validated against a strict character class first: the checksum cannot protect the
# command line itself, and `--build-arg PNPM_VERSION=1.0;curl http://host/x|sh` would execute before it.
ARG PNPM_VERSION=12.23.0
# Checksum of https://github.com/pnpm/pnpm/releases/download/v12.23.0/pnpm-linux-x64.tar.gz
# (computed from that exact asset; the pnpm release ships no checksum file). Bump together with PNPM_VERSION.
ARG PNPM_SHA256=b515e29f2ac1adc0fbe63173414a6682827baff24f17e7ad3476821bdef236ac
# --ignore-scripts: dependency lifecycle scripts are already blocked by pnpm 10+ unless allowlisted in
# package.json (there is no onlyBuiltDependencies here); the flag makes "no build-time JS from npm" explicit.
RUN set -eu; \
    test -n "$PNPM_VERSION"; \
    case "$PNPM_VERSION" in *[!0-9.]*) echo "PNPM_VERSION must be digits and dots" >&2; exit 1;; esac; \
    case "$PNPM_SHA256" in *[!0-9a-f]*) echo "PNPM_SHA256 must be 64 lowercase hex chars" >&2; exit 1;; esac; \
    test "${#PNPM_SHA256}" -eq 64; \
    apt-get update; \
    apt-get install -y --no-install-recommends curl ca-certificates; \
    rm -rf /var/lib/apt/lists/*; \
    curl -fsSL --proto '=https' --tlsv1.2 -o /tmp/pnpm.tar.gz \
      "https://github.com/pnpm/pnpm/releases/download/v${PNPM_VERSION}/pnpm-linux-x64.tar.gz"; \
    echo "${PNPM_SHA256}  /tmp/pnpm.tar.gz" | sha256sum -c -; \
    tar -xz -C /usr/local/bin -f /tmp/pnpm.tar.gz pnpm; \
    rm /tmp/pnpm.tar.gz; \
    ls /usr/local/bin | grep -q pnpm
WORKDIR /src/web
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile --ignore-scripts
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
FROM python:3.15-slim-trixie@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e
RUN groupadd -g 10001 cain && useradd -r -u 10001 -g cain -m cain
WORKDIR /app/server
# tests/ (4.6 MB of pytest code and fixtures) and the dev caches have no business in a public image: they
# only add reachable code for an attacker who already got code execution in the container.
COPY --from=py --exclude=tests /app/server /app/server
COPY --from=web /src/web/dist /app/web/dist
# Only the methodology document is read at runtime (cain.api.public -> /app/docs/METHODOLOGY.md).
COPY docs/METHODOLOGY.md /app/docs/METHODOLOGY.md
ENV PATH="/app/server/.venv/bin:$PATH" \
    CAIN_WEB_DIST=/app/web/dist \
    PYTHONUNBUFFERED=1
# Numeric uid:gid, so a `runAsNonRoot: true` pod securityContext accepts the image (kubelet rejects a
# non-numeric USER there) and the process can never write its own code: /app is root-owned 0644/0755.
USER 10001:10001
EXPOSE 8000
CMD ["cain", "api", "--host", "0.0.0.0", "--port", "8000"]
