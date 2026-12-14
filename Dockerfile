# uv has a stage of its own because Dependabot only updates FROM lines. CI
# reads the uv version from this line too.
FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv

FROM python:3.14-slim@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604 AS builder
COPY --from=uv /uv /uvx /bin/
WORKDIR /app
ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=0
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project
COPY README.md ./
COPY src ./src
# --no-cache: uv decides whether to rebuild the portal package from
# pyproject.toml, not from src/, so a cached build could hold old code.
RUN uv sync --locked --no-dev --no-editable --no-cache

FROM python:3.14-slim@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604
# Debian fixes the base image doesn't have yet: libzstd1 (CVE-2026-124851) and
# OpenSSL 3.5.10 (CVE-2026-107494, CVE-2026-124709). By name, not version:
# Debian's security archive keeps only the newest build, so an exact version
# would stop the build at the next fix. Once the base image has a fix, its
# package here does nothing; remove it then.
RUN apt-get update \
    && apt-get install -y --no-install-recommends --only-upgrade \
        libzstd1 libssl3t64 openssl openssl-provider-legacy \
    && rm -rf /var/lib/apt/lists/*
# The system pip is unused at run time and bundles copies of urllib3,
# msgpack and setuptools with known CVEs.
RUN /usr/local/bin/python -m pip uninstall -y --root-user-action=ignore pip
RUN groupadd --system --gid 10001 portal \
    && useradd --system --uid 10001 --gid 10001 --no-create-home \
        --home-dir /nonexistent --shell /usr/sbin/nologin portal
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
# Numeric, so Kubernetes can check runAsNonRoot. The app files stay owned
# by root and read-only for this user.
USER 10001:10001
CMD ["uvicorn", "portal.main:app", "--host", "0.0.0.0", "--port", "8000"]
