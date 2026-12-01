# AGENTS.md

Guidance for coding agents working in this repository.

## What this is

The karectl portal backend: a FastAPI app (Python 3.14) that handles OIDC
login with Keycloak, forward-auth for JupyterHub and Guacamole
(`/auth/validate`), the project/app catalogue and the VDI lifecycle. It
ships as the image `ghcr.io/karectl/portal` (formerly
`ghcr.io/karectl/karectl-backend`), and the manifests
are in `karectl/karectl`.

- Code: `src/portal/`. The routers are in `routers/`, shared helpers in
  `core/`, clients in `clients/`.
- Templates and static files: `src/portal/templates/`, `src/portal/static/`.
- Docs: `docs/` (Zensical). Decisions and constraints: `spec/`.
- What other services rely on (headers, cookies, env vars, the internal
  API): `docs/contract.md`. Read it before touching auth, sessions or
  cookies.

## Commands

```sh
uv sync                                       # set up .venv (needs uv >= 0.13.7)
uv run pytest                                 # tests, including the snapshot tests
uv run ruff check && uv run ruff format       # lint and format
uv run prek run --all-files                   # all git hooks
uv run --group docs zensical build --strict   # docs
uv run uvicorn portal.main:app --reload       # run (needs the env vars in docs/contract.md and a kubeconfig)
```

## Rules

- **Behaviour is pinned by snapshots.** `tests/snapshots/` holds the route
  table, the OpenAPI schema, the app wiring and real responses. A refactor
  must pass them unchanged. Update them (`UPDATE_SNAPSHOTS=1`) only for a
  deliberate API change, and say so in the commit.
- **Import order matters.** Importing `portal.main` reads the required env
  vars, loads the Kubernetes config and registers the OAuth client, so the
  import order decides which start-up error appears first. Don't sort or
  reorder imports. ruff's `I` rules are off on purpose.
- **Templates and static files are served byte for byte** and are compared
  in `responses.json`. Don't reformat them.
- **Dependencies** are pinned exactly in `pyproject.toml` and locked in
  `uv.lock`. Use `uv add <pkg>==<version>` (or `--dev` / `--group docs`),
  commit both files, and don't hand-edit `uv.lock`. Runtime pins must not
  move as a side effect. Upgrades follow `docs/patch-and-update-strategy.md`
  (7-day cooldown; CI fails on known CVEs).
- **Security findings are known and listed** in
  `spec/iteration-plan.md` (Findings). Don't fix them in unrelated changes;
  they get their own reviewed changes.
- Commits use Conventional Commits, for example `fix(auth): …` or
  `docs(spec): …`.

## Skills

`.agents/skills/fastapi/` is FastAPI's official skill, copied from the
fastapi version in `uv.lock` (0.165.0). Use it for FastAPI questions. It
describes the version we run. The skill on FastAPI's master branch describes
newer features. `.agents/skills/fastapi/README.md` says how to refresh it.
