# Standfast CLI image. Dependencies are installed from the lockfile with
# uv; the runtime has no third-party dependencies, so the image is mostly
# Python plus the package itself. The database lives on a volume at
# /data (STANDFAST_DB points there); run `init` once before first use.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH" \
    STANDFAST_DB=/data/standfast.db \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install locked dependencies first so this layer caches across code
# changes, then install the project itself.
COPY pyproject.toml uv.lock README.md ./
RUN pip install -e ".[dev]" --no-dev --no-install-project
COPY src ./src
RUN pip install -e ".[dev]" --no-dev

RUN useradd --create-home standfast \
    && mkdir -p /data \
    && chown -R standfast:standfast /app /data
USER standfast
VOLUME ["/data"]

# Liveness only: the database may legitimately not be initialised yet.
# Use `standfast health` for database/schema status.
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD ["standfast", "--version"]

ENTRYPOINT ["standfast"]
CMD ["--help"]
