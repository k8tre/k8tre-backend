# K8TRE backend

[![Build](https://github.com/k8tre/k8tre-backend/actions/workflows/build.yml/badge.svg)](https://github.com/k8tre/k8tre-backend/actions/workflows/build.yml)

FastAPI backend for the [K8TRE](https://github.com/k8tre/k8tre) Trusted
Research Environment portal: OIDC login, forward-auth for JupyterHub and
Guacamole, the project/app catalogue, VDI lifecycle and an internal API for
JupyterHub. The image is `ghcr.io/k8tre/k8tre-backend`. The deployment
manifests are in `k8tre/k8tre` (`apps/backend`).

It was extracted from
https://github.com/k8tre/k8tre/tree/670dea90ad3117dc22dcc222c2bbdab0b1f83726/ci/backend.
The docs are in `docs/` (start at `docs/index.md`); `docs/contract.md`
lists what other services rely on.

## Layout

```
src/portal/             the portal package; the image runs portal.main:app
  main.py               creates the FastAPI app: middleware, /static mount, exception handler, routers
  config.py             env var settings (names and defaults) and URL helpers
  state.py              shared in-memory state (active_user_sessions)
  templating.py         the shared Jinja2 templates instance
  clients/
    oauth.py            Authlib OAuth registry with the Keycloak OIDC client
    k8s.py              Kubernetes config (in-cluster, then kubeconfig) and API clients
  core/                 helpers shared by the routers
    dependencies.py     require_user, verify_internal_token (TokenReview)
    errors.py           HTTPException handler (401 renders the error page)
    tokens.py           JWT verification, expiry check, refresh, revocation
    sessions.py         per-project tokens in the session, refresh-token cookie
    validation.py       redirect-target and project-name checks
    signing.py          HMAC signature for the X-Auth-* headers
    access.py           group/project membership from Group CRDs
    vdi.py              VDIInstance lookups, VDI pod detection
    guacamole.py        Guacamole encrypted JSON auth and RDP connections
    static_resources.py static-resource allowlist for forward-auth
  routers/              one APIRouter per area
    auth.py             /, /login, /auth/callback, /logout, /logged-out, /api/cleanup-session
    forward_auth.py     /auth/validate, /auth/sso, /api/context
    projects.py         /projects*, /launch/{project}/{app}, /api/projects*, /api/groups
    internal.py         /internal/projects* (JupyterHub only)
    vdi.py              /vdi*, /api/vdi/status|connect, /internal/vdi/..., /shutdown-vdi
    tokens.py           /api/vdi/refresh-token, /api/refresh-token
    health.py           /health
  templates/, static/   Jinja2 templates and static files, found from the package
                        directory (they ship in the wheel)
tests/                  pytest suite; tests/snapshots/ pins the route table, OpenAPI schema,
                        app wiring and responses
```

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
