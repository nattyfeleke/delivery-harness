# Delivery harness: the Factory contract v1 front door, its stage loop, and the products it builds
# (each product version runs as a child process inside this same container, on 127.0.0.1).
FROM python:3.12-slim

# git: every product version is committed in its own repo (harness/build.py)
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv

WORKDIR /app
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY harness ./harness
COPY templates ./templates
COPY checks ./checks
COPY scripts ./scripts
COPY README.md ./

# State and records live on a volume (/data): SQLite, product workspaces, ledger/, conversations/,
# deliveries/, orders/. Secrets come from the environment (--env-file), never from the image.
ENV PATH="/app/.venv/bin:$PATH" \
    HOST=0.0.0.0 PORT=8787 \
    HARNESS_VAR_DIR=/data/var HARNESS_RECORDS_DIR=/data HARNESS_LOG_DIR=/data/logs \
    PYTHONUNBUFFERED=1
VOLUME ["/data"]
EXPOSE 8787
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8787/healthz', timeout=4).status == 200 else 1)"
CMD ["python", "-m", "harness"]
