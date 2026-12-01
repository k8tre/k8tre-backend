# Builder: install the locked runtime dependencies, then the portal package,
# into /app/.venv with uv.
FROM python:3.14-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /bin/
WORKDIR /app
# copy: the cache mount is on another filesystem, so hard links can't be used.
# compile bytecode: pip did this too, so the venv gets the same .pyc files.
# no downloads: build the venv on the base image's Python, never a uv-managed one.
ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=0
COPY pyproject.toml uv.lock ./
# Dependencies only, in their own layer, so a source change doesn't reinstall
# them. --locked fails if uv.lock is out of date with pyproject.toml.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project
# The portal package (README.md is its readme). --no-editable installs it into
# the venv like any other package, so the venv doesn't need /app/src.
# --no-cache, and no cache mount: uv decides whether to rebuild a local
# package from its pyproject.toml, not from the files under src/, so a cached
# build could hold old source. https://docs.astral.sh/uv/concepts/cache/
COPY README.md ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable --no-cache

# Runtime: same base, with no uv and no source tree, only the venv. It is
# copied to the same path, so its interpreter links and script shebangs stay
# valid. The templates and static files are inside the installed package.
FROM python:3.14-slim
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
CMD ["uvicorn", "portal.main:app", "--host", "0.0.0.0", "--port", "8000"]
