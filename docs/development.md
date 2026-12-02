# Development

## Setup

You need [uv](https://docs.astral.sh/uv/) 0.13.7 or newer. `pyproject.toml`
enforces this, because older versions rewrite `uv.lock`. The image and CI
use the version in the Dockerfile's `uv` stage (0.13.10).

```sh
uv sync                       # .venv with the runtime and dev dependencies, and portal (editable)
uv run prek install           # once per clone: run the git hooks on every commit
```

To run the app locally, set `JSON_SECRET_KEY`, `SESSION_SECRET`,
`AUTH_SIG_SECRET`, `KEYCLOAK_CLIENT_ID` and `KEYCLOAK_CLIENT_SECRET`, either exported or in a `.env` file in the repo
root, and have a Kubernetes config:

```sh
uv run uvicorn portal.main:app --reload
```

The cookies are `Secure`, so browsers only send them over HTTPS. To use the
app over plain HTTP, set `SESSION_HTTPS_ONLY=false`.

## Dependencies

`pyproject.toml` pins the direct dependencies exactly, and `uv.lock` pins
everything else. The image installs only the runtime dependencies
(`uv sync --locked --no-dev`). The dependency groups are:

| Group | Contents | Installed by |
| --- | --- | --- |
| `dev` | pytest, ruff, prek | `uv sync` (default) |
| `docs` | Zensical | `uv run --group docs …` |
| `audit` | pip-audit | `uv run --only-group audit …` |

The base image and uv are pinned by digest and the CI actions by commit, so
nothing changes without a pull request. The rules are in the
[patch and update strategy](patch-and-update-strategy.md).

Dependabot opens weekly PRs for the Python dependencies, the base image, uv
and the CI actions, once a release is 7 days old. Security updates come straight
away.

To upgrade by hand:

```sh
# Newest releases at least 7 days old; set the direct pins in pyproject.toml first.
uv lock --upgrade --exclude-newer "$(date -u -d '7 days ago' +%Y-%m-%dT00:00:00Z)"
uv lock                       # drops the cutoff from uv.lock, keeping the versions
```

If FastAPI moves, copy the FastAPI skill again (see below).

To check for known CVEs, as CI does:

```sh
uv export --locked --no-dev --no-emit-project --format requirements-txt -o /tmp/requirements.txt
uv run --only-group audit pip-audit -r /tmp/requirements.txt --require-hashes --disable-pip --vulnerability-service pypi
uv run --only-group audit pip-audit -r /tmp/requirements.txt --require-hashes --disable-pip --vulnerability-service osv
```

## Tests

```sh
uv run pytest
```

- `tests/test_route_table.py` compares the route table, the OpenAPI schema
  and the app wiring (middleware, mounts, exception handlers) with the
  snapshots in `tests/snapshots/`.
- `tests/test_routing_behaviour.py` compares a set of real responses with
  `responses.json`.
- `tests/test_startup.py` imports the app in a fresh interpreter, to check
  start-up with and without the required env vars and Kubernetes config.
- `tests/test_shared_state.py` checks that shared objects are single
  instances across the package.

A failing snapshot test means the API surface changed. Regenerate the
snapshots only when that change is deliberate, and review the diff:

```sh
UPDATE_SNAPSHOTS=1 uv run pytest tests/test_route_table.py
```

## Lint and format

```sh
uv run ruff check             # lint (CI fails on findings)
uv run ruff format            # format (CI runs ruff format --check)
uv run prek run --all-files   # every hook on every file
```

- ruff is configured in `pyproject.toml`.
- Import sorting (`I`) is off, because it would change the order the
  routers are imported in.
- Findings in code that predates ruff are ignored per file, because fixing
  them would change behaviour.

The prek hooks (`prek.toml`):

- fix trailing whitespace, final newlines and line endings (not in
  `static/`, `templates/` or `tests/snapshots/`)
- check YAML and TOML
- block merge-conflict markers, large files and private keys
- run ruff
- run gitleaks on the staged changes

`.gitleaks.toml` allowlists the dummy secret in `tests/conftest.py`.

## These docs

```sh
uv run --group docs zensical serve            # preview
uv run --group docs zensical build --strict   # what CI runs
```

The pages are in `docs/`, and `zensical.toml` holds the navigation.

The Docs workflow (`.github/workflows/docs.yml`) builds them on every pull
request, and on every push to `main` publishes them to GitHub Pages. The
site is private, so only people with read access to the repository can open
it. Its address is under Settings → Pages.

## The FastAPI skill for coding agents

`.agents/skills/fastapi/` is the FastAPI skill shipped inside the fastapi
wheel, copied from the version in `uv.lock`, without the FastAPI Cloud parts.
CI fails when the version in `.agents/skills/fastapi/README.md` doesn't match
the locked fastapi. After a FastAPI bump, refresh the skill as described in
that README.
