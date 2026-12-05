# Terp example — backend image for the dev workbench.
#
# Built from the REPOSITORY ROOT (docker-compose.yml sets `context: ../..`), because it
# installs the framework packages from packages/ and runs the app code from apps/example.
# The same image backs the one-shot `migrate` + `seed` services and the `api` server.
FROM python:3.15-slim

# uv: fast, workspace-aware installs for the example app image.
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONPATH=/workspace

WORKDIR /workspace

# Install the framework packages editable (so `docker compose watch` picks up source edits
# under uvicorn --reload without a rebuild) plus the ASGI server and the Postgres driver.
# The contracts terp-cli reads come from the tree too (ADR 0235): the version it pins may be
# one no index carries yet.
COPY packages/ packages/
RUN uv pip install --system --no-cache \
    -e packages/spec \
    -e packages/backend/core \
    -e packages/backend/arch \
    -e packages/backend/migrations \
    -e packages/backend/capabilities/auth \
    -e packages/backend/capabilities/identity \
    -e packages/backend/capabilities/tenancy \
    -e packages/backend/capabilities/access \
    -e packages/backend/capabilities/audit \
    -e packages/backend/capabilities/eventbus \
    -e packages/backend/capabilities/files \
    -e packages/backend/capabilities/groups \
    -e packages/backend/capabilities/users \
    -e packages/backend/capabilities/mail \
    -e packages/backend/capabilities/outbox \
    -e packages/backend/capabilities/realtime \
    -e packages/backend/capabilities/redis \
    -e packages/backend/capabilities/oidc \
    -e packages/backend/capabilities/egress \
    -e packages/backend/capabilities/webhooks \
    -e packages/backend/cli \
    "uvicorn[standard]" "psycopg[binary]"

# The example app code runs on PYTHONPATH (mirrors the pytest `pythonpath = apps/example`).
COPY apps/example/app app
COPY apps/example/control_plane control_plane

# Drop privileges: run as a non-root user that owns the (sync-mutable) workspace.
RUN useradd --create-home --uid 10001 terp && chown -R terp /workspace
USER terp

EXPOSE 8000
# --timeout-graceful-shutdown bounds the wait for in-flight tasks; unset, uvicorn waits
# forever, and a realtime stream never ends on its own. Eight seconds sits under Compose's
# ten-second default stop grace, so the process exits on its own terms instead of being killed.
# --loop asyncio: uvicorn[standard] brings uvloop on Linux, and uvicorn runs on it whenever it
# is installed. The egress guard holds Python's socket module and cannot see uvloop's, so it
# refuses to install beside it (ADR 0177); asyncio's own loop is one it can hold.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--loop", "asyncio", "--timeout-graceful-shutdown", "8"]
