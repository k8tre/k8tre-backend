# Builder: install the locked runtime dependencies into /app/.venv with uv.
FROM python:3.11-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /bin/
WORKDIR /app
# copy: the cache mount is on another filesystem, so hard links can't be used.
# compile bytecode: pip did this too, so the venv gets the same .pyc files.
# no downloads: build the venv on the base image's Python, never a uv-managed one.
ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=0
COPY pyproject.toml uv.lock ./
# --locked fails if uv.lock is out of date with pyproject.toml.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev

# Runtime: same base, with no uv. The venv is copied to the same path, so
# its interpreter links and script shebangs stay valid.
FROM python:3.11-slim
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"
COPY app ./app
COPY templates ./templates
COPY static ./static
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
