# K8TRE backend

[![Build](https://github.com/k8tre/k8tre-backend/actions/workflows/build.yml/badge.svg)](https://github.com/k8tre/k8tre-backend/actions/workflows/build.yml)

FastAPI backend for the [K8TRE](https://github.com/k8tre/k8tre) Trusted
Research Environment portal: OIDC login, forward-auth for JupyterHub and
Guacamole, the project/app catalogue, VDI lifecycle and an internal API for
JupyterHub. The image is `ghcr.io/k8tre/k8tre-backend`. The deployment
manifests are in `k8tre/k8tre` (`apps/backend`).

## Development

Dependencies are managed with [uv](https://docs.astral.sh/uv/), version
0.13.7 or newer (`pyproject.toml` enforces this; older versions rewrite
`uv.lock`). The image and CI use the version in the Dockerfile's `uv` stage
(0.13.10).
`pyproject.toml` lists the direct dependencies (pinned exactly) and a `dev`
group for the tests. `uv.lock` pins every package, and both the image and CI
install from it with `--locked`. `uv sync` also installs the `portal`
package itself (editable), built with the `uv_build` backend.

```sh
uv sync                                  # create .venv with the runtime and dev dependencies
uv run pytest                            # run the tests
uv run uvicorn portal.main:app --reload  # run the app
uv run ruff check                        # lint
uv run ruff format                       # format
uv run prek install                      # once per clone: run the hooks on every commit
uv run prek run --all-files              # run the hooks on every file
```

ruff is configured in `pyproject.toml`. Import sorting (`I`) is not enabled,
because it would change the order the routers are imported in. Findings in
code that predates ruff are ignored per file, because fixing them would
change behaviour.
CI runs `ruff check` and `ruff format --check` and won't build the image if
they fail.

The prek hooks (`prek.toml`) fix trailing whitespace and final newlines, check
YAML and TOML, block merge conflict markers, large files and private keys,
run ruff, and run gitleaks on the staged changes. They don't touch the static
files, templates or test snapshots. `.gitleaks.toml` allowlists the dummy
secret in `tests/conftest.py`.

The app needs `JSON_SECRET_KEY`, `SESSION_SECRET`, `AUTH_SIG_SECRET`,
`KEYCLOAK_CLIENT_ID`, `KEYCLOAK_CLIENT_SECRET` and a Kubernetes config. Routes must not overlap (a
test enforces it), so router include order doesn't matter.

To change a dependency, edit `pyproject.toml` and run `uv lock`, or use
`uv add <pkg>==<version>`, then commit both files. Dependabot opens weekly
update PRs for the uv lock and for the GitHub Actions versions.
