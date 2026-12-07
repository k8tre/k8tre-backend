# Iteration plan: modernise portal tooling and layout

Status: Phases 1–5 done; the karectl dev/stg overlay switch waits for the
first `ghcr.io/karectl/portal` tag (updated 2026-11-30). Written 2026-11-26 against `main` at `a217873`. Each phase ends
with a report and waits for an OK. The "As built" notes under each phase
record what was actually done where it differs from the plan.

Scope, from the issue:

- uv for dependency management
- a `src/<app_name>` layout
- ruff for linting and formatting
- prek with `prek.toml`
- Zensical docs
- `AGENTS.md`, `.agents/` and `.agents/skills/` with fastapi-skills at
  minimum
- a `spec/` folder
- renaming the image to `portal`

This file was kept uncommitted until after Phase 2, then committed
(`cce83a2`) so it couldn't be lost.

## Ground rules (every phase)

- No behaviour change. Routes, responses, headers, cookies, env vars and
  startup failures stay the same. The snapshot tests in `tests/snapshots/`
  must pass unchanged.
- Installed runtime versions stay identical to today's `requirements.txt`,
  as proven by the [freeze proof](#freeze-proof-every-phase).
- Security issues and bugs are not fixed. They are listed under
  [Findings](#findings-left-unchanged-for-epic-2) for Epic 2.
- Conventional commits with no AI attribution: no `Co-Authored-By` trailer,
  no "Generated with" line. Nothing is pushed, tagged or opened as a PR.
- Each phase ends with these checks:
  1. `pytest` passes, 16 tests or more.
  2. `ruff check` and `ruff format --check` pass, from Phase 3 on.
  3. `docker build` succeeds.
  4. The container starts with dummy env and a dummy kubeconfig, and
     `/health` returns 200.
  5. The container still fails to start without each of `JSON_SECRET_KEY`,
     `KEYCLOAK_CLIENT_ID`, `KEYCLOAK_CLIENT_SECRET` and the kubeconfig. The
     check is one missing item at a time, and the same exception must appear
     (`KeyError: '<name>'` or `ConfigException`).
- The container smoke test is the same script every phase (kept in the
  scratchpad, not the repo). It uses `docker run` with `-e` dummy values,
  `-e KUBECONFIG=/kube/config` and a bind-mounted dummy kubeconfig, then
  `curl /health`.

### Branching and review (decided)

All phases go on one branch, `chore/ss-development-setup`, cut from `main`
(`a217873`), with one or more commits per phase. The push command after each
phase is `git push -u origin chore/ss-development-setup`.

The PR will be big, so it is meant to be reviewed **commit by commit**:

- Each phase has its own commits. Nothing is squashed across phases, and no
  commit mixes two phases.
- Every commit of a phase uses that phase's conventional-commit scope as a
  clear prefix:

  | Phase | Scope | Example |
  | --- | --- | --- |
  | 1 | `uv` | `build(uv): …` |
  | 2 | `layout` | `refactor(layout): …` |
  | 3 | `lint` | `style(lint): …` |
  | 4 | `docs`, `agents`, `spec` | `docs(spec): …` |
  | 5 | `image` | `ci(image): …` |

- The PR description says to review commit by commit, lists the phases with
  their commit ranges, and repeats each phase's proofs.

### Comparison base (decided)

Each phase's checks compare against **the last commit of the previous
phase**: `main` (`a217873`) for Phase 1, Phase 1's last commit for Phase 2,
and so on.

- Both trees are built into images (`portal:phase<N-1>` and
  `portal:phase<N>`), and the same smoke script runs on both. Its outputs
  are diffed: `/health`, pages, error pages, static asset hashes, headers and
  cookies, the startup-failure messages, image config (Cmd, WorkingDir,
  ExposedPorts, User, Env) and `sys.modules`.
- Tests run on both commits.
- The freeze proof keeps its fixed references: the 67 pins from `main`'s
  `requirements.txt` and the 0.4.0-rc.1 system packages.

## Baseline (recorded in Phase 0)

| Item | Value |
| --- | --- |
| Baseline image | `ghcr.io/karectl/karectl-backend:0.4.0-rc.1`, digest `sha256:d10376fe58e8…bd07`, created 2026-11-25 |
| Python | 3.11.18 (`python:3.11-slim`), `WORKDIR /app`, `EXPOSE 8000`, `CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000"]`, runs as root |
| `pip freeze` (68 lines) | the 67 pins in `requirements.txt` plus `packaging==26.4` |
| `pip freeze --all` adds | `pip==24.0`, `setuptools==79.0.1`, `wheel==0.46.3` |
| Tests on `main` | 16 passed (local, Python 3.11.14) |

Where `packaging` comes from: it is not an app dependency. It ships in the
`python:3.11-slim` base image as a dependency of `wheel` (`pip show`:
"Required-by: wheel"). The bare base image freezes to
`packaging pip setuptools wheel`.

I imported `app.main` and served `/`, `/health` and a static file inside the
baseline image, then listed `sys.modules`. Of the base-image packages, only
`_distutils_hack` was loaded, and that comes from setuptools' `.pth` startup
hook. The app never imports `packaging`, `pip`, `setuptools`, `pkg_resources`
or `wheel`.

### Freeze proof (every phase)

This replaces "pip freeze of the new image == the 0.4.0-rc.1 image". Each
phase report shows the sorted, name-normalised files and their diffs.

1. **App venv.** `uv pip freeze` of `/app/.venv` in the new image contains
   exactly the 67 pins from the current `requirements.txt`, no more and no
   fewer. The diff is against the pins extracted from `main`'s
   `requirements.txt`, so the check still works after the file is deleted.
2. **System Python.** `pip freeze --all` of `/usr/local` in the new image has
   the same `pip`, `setuptools`, `wheel` and `packaging` as the 0.4.0-rc.1
   image (`pip==24.0`, `setuptools==79.0.1`, `wheel==0.46.3`,
   `packaging==26.4`).
3. **From Phase 2 on**, the only extra line in the venv is the `portal`
   package itself.

`packaging==26.4` not appearing in the venv is expected. It is not added as a
dependency. The app is not installed into system Python to make the diff
empty.

The base image tag floats, and someone could re-push `python:3.11-slim`
between phases. If check 2 fails, the report compares against `main`'s
Dockerfile rebuilt the same day, which tells base-image drift apart from our
changes.

## Doc checks (Phase 0 deliverable)

All docs were read on 2026-11-26.

### prek: `prek.toml` is supported

- Latest release is **v0.5.12** (2026-11-26). Source:
  <https://github.com/j178/prek/releases>.
- <https://prek.j178.dev/configuration/>: "Keep an existing
  `.pre-commit-config.yaml`, or use `prek.toml` for a new setup." If several
  config files exist, the lookup order is `prek.toml`, then
  `.pre-commit-config.yaml`, then `.pre-commit-config.yml`. The changelog
  first mentions `prek.toml` in 0.3.2.
- Format: top-level keys such as `exclude`, then `[[repos]]` entries, each
  with `repo`, `rev` and `hooks = [{ id = …, args = […] }]` (or
  `[[repos.hooks]]` tables).
  - `repo = "local"` hooks take `id`, `name`, `language = "system"`, `entry`
    and `types`. Source: <https://prek.j178.dev/local-hooks/>.
  - `repo = "builtin"` provides Rust-native hooks, including
    trailing-whitespace, end-of-file-fixer, check-yaml, check-toml,
    check-added-large-files, check-merge-conflict, detect-private-key and
    mixed-line-ending. Source:
    <https://prek.j178.dev/reference/built-in-hooks/>.
- Commands: `prek install`, `prek run --all-files`, `prek validate-config
  prek.toml`, `prek update` (there is no `autoupdate`) and
  `prek util list-builtins`. The CI action is `j178/prek-action` v3.1.0.

### Zensical: `zensical.toml` and `zensical build`

- Latest is **0.1.3** on PyPI (2026-11-20). It is "Development Status :: 4 -
  Beta", MIT licensed, and requires Python >= 3.11. Source:
  <https://pypi.org/project/zensical/>.
- Config is `zensical.toml` with everything under `[project]`:
  `site_name` (required), `site_description`, `site_url`, `repo_url`,
  `docs_dir`, `site_dir` and
  `nav = [{ "Home" = "index.md" }, { "Section" = ["a.md", "b.md"] }]`. Theme
  settings go under `[project.theme]`. Strict mode is `strict = true`, and
  checks are set under `[project.validation]` (`invalid_links`,
  `invalid_link_anchors`). Sources:
  - <https://zensical.org/docs/setup/basics/>
  - <https://zensical.org/docs/setup/navigation/>
  - <https://zensical.org/docs/setup/validation/>
- Build is `zensical build [--clean] [--strict] [-f zensical.toml]`. The
  output goes to `site/` by default. Strict mode exits with code 1 on broken
  links or anchors only, not on general warnings. Preview is
  `zensical serve`. Source: <https://zensical.org/docs/usage/build/>.
- The docs advise against CI caches and say Zensical does not support uv's
  symlink link mode.

### Dependabot: `package-ecosystem: uv` exists

- The supported-ecosystems table lists `uv` with version updates and security
  updates supported. Source:
  <https://docs.github.com/en/code-security/dependabot/ecosystems-supported-by-dependabot/supported-ecosystems-and-repositories>.
- The options reference lists `uv` under `versioning-strategy`,
  `prefix-development` and the `dependency-type` values. Nothing there limits
  `groups` or `patterns` by ecosystem. Source:
  <https://docs.github.com/en/code-security/dependabot/working-with-dependabot/dependabot-options-reference>.
- **Not documented**, in the GitHub docs or in the README at
  <https://github.com/dependabot/dependabot-core/tree/main/uv>:
  - which files it updates (`pyproject.toml` and `uv.lock` presumably)
  - GA or preview status
  - how it handles `[dependency-groups]`

  Phase 1 will check the uv updater's file fetcher source in
  dependabot-core and record what it reads. If that stays unclear, the report
  will say so.
- The uv ecosystem does not update `COPY --from=ghcr.io/astral-sh/uv:X` in
  the Dockerfile. That would need the `docker` ecosystem, which is out of
  scope (see Decisions #6).

### uv

- Latest **0.13.10** (2026-11-24). `astral-sh/setup-uv` latest **v10.4.0**.
  Sources:
  - <https://github.com/astral-sh/uv/releases>
  - <https://github.com/astral-sh/setup-uv/releases>
- Docker pattern from <https://docs.astral.sh/uv/guides/integration/docker/>:
  - copy the binaries with `COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /bin/`
  - set `UV_NO_DEV=1`, `UV_LINK_MODE=copy` and `UV_COMPILE_BYTECODE=1`
  - run `uv sync --locked --no-install-project` with `uv.lock` bind-mounted
    and a cache mount
  - then run `uv sync --locked --no-editable`
- Migration from <https://docs.astral.sh/uv/guides/migration/pip-to-project/>:
  `uv add -r requirements.in -c requirements.txt` ("Your existing versions
  will be retained").
- With no `[build-system]`, the project itself is not installed. The
  `uv_build` backend expects `src/<name>/__init__.py` and puts everything
  under the module root into the wheel; the default excludes are only
  `__pycache__`, `*.pyc` and `*.pyo`. Sources:
  - <https://docs.astral.sh/uv/concepts/projects/config/>
  - <https://docs.astral.sh/uv/concepts/build-backend/>
- `uv sync` is exact by default and removes extraneous packages. The `dev`
  group is synced by default and excluded with `--no-dev`. Source:
  <https://docs.astral.sh/uv/concepts/projects/dependencies/>.

### fastapi-skills

The skill is found and is MIT licensed. Sources:

- <https://github.com/fastapi/fastapi/tree/master/fastapi/.agents/skills/fastapi>
  holds `SKILL.md` (358 lines) and `references/*.md`.
- <https://fastapi.tiangolo.com/ai-development/> says to install it with
  `uvx library-skills install --skill fastapi`. The skill is "bundled with the
  Python package", and the docs say to use the skill for your installed
  version.

I checked the pinned **fastapi 0.140.0** wheel in the baseline image. It
already contains `fastapi/.agents/skills/fastapi/` with `SKILL.md` and 6
references (dependencies, path-operations, pydantic, responses, streaming,
other-tools), and its license is `MIT`. Master has 8 references and describes
features newer than 0.140, such as `app.frontend()`, native OpenTelemetry and
`max_body_size`. An agent following those would write code that doesn't work
on our pinned version.

**Recommendation:** vendor the skill copied from the installed 0.140.0 wheel
into `.agents/skills/fastapi/`, with a README line naming its source version.
Refresh it when FastAPI is bumped. See Decisions #5.

---

## Phase 1: uv

**Commits**

1. `build: add pyproject.toml and uv.lock`
2. `build(docker): install from uv.lock`
3. `ci: run tests with uv`
4. `ci(dependabot): switch pip to the uv ecosystem`
5. `build: drop pip-tools requirements files`, made only once lock identity is
   proven
6. `docs: update README for uv`

**Files touched:** `pyproject.toml` (new), `uv.lock` (new), `Dockerfile`,
`.dockerignore`, `.github/workflows/image-backend.yml`,
`.github/dependabot.yml`, `README.md`. Deleted: `requirements.in`,
`requirements.txt`, `requirements-dev.txt`.

**Details**

- `pyproject.toml`:
  - `[project] name = "portal"`, a version, and
    `requires-python = ">=3.11,<3.12"`. The range keeps the universal lock
    from picking different versions for newer Pythons.
  - `dependencies` takes the five direct pins from `requirements.in`
    verbatim, including `fastapi[all]==0.140.0` and `PyJWT[crypto]==2.13.0`.
  - `[dependency-groups] dev` gets `pytest==9.2.0`, `iniconfig==2.3.1` and
    `pluggy==1.7.0`.
  - No `[build-system]` yet, so the project stays virtual (not installed) and
    `app/` still runs from `/app`.
- Lock: run `uv add -r requirements.in -c requirements.txt` and
  `uv add --dev …`, then `uv lock`. Check it with
  `uv export --frozen --no-dev --no-hashes --no-emit-project`, normalised and
  diffed against the `requirements.txt` pins. That diff must be empty.
  - The dev export will be the runtime pins plus pytest, iniconfig and pluggy,
    plus whatever pytest needs. That includes `packaging` (see Findings #25),
    which is pinned in the dev group only.
  - The runtime venv in the image must not contain it (freeze check 1).
- `Dockerfile`, multi-stage:
  - **builder stage** `FROM python:3.11-slim AS builder`:
    - copy uv in with `COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /bin/`
    - set `WORKDIR /app` and
      `ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=0`
    - copy `pyproject.toml` and `uv.lock`
    - `RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev`,
      which builds `/app/.venv` against the base image's `/usr/local/bin/python3.11`
  - **final stage** `FROM python:3.11-slim`, the same base:
    - set `WORKDIR /app`
    - `COPY --from=builder /app/.venv /app/.venv`, to the same path so the
      venv's interpreter symlinks and shebangs stay valid
    - set `ENV PATH=/app/.venv/bin:$PATH`, so `uvicorn` resolves from the venv
    - copy `app/`, `templates/` and `static/` as today
    - `EXPOSE 8000` and the same CMD
  - The final image contains **no `uv` or `uvx` binaries**. This is checked
    in the report with `command -v uv uvx` and `ls /bin/uv*` in the
    container, which must find nothing.
  - `--locked` is stricter than `--frozen`, because it also fails when the
    lock is stale.
  - Bytecode compilation (`UV_COMPILE_BYTECODE=1`) only adds `.pyc` files. It
    changes no package versions or behaviour. I can drop it if you'd rather
    the venv match a plain pip install file-for-file.
- Venv vs system Python. I chose the venv at `/app/.venv` over
  `UV_PROJECT_ENVIRONMENT=/usr/local` for two reasons:
  1. The uv docs say installing into system Python is "not recommended", and
     exact sync there "may leave the system in a broken state".
  2. `load_dotenv()` searches for `.env` from the directory of `config.py`
     upwards. In Phase 2, an install under `/usr/local/lib/...` would stop it
     finding `/app/.env`, while `/app/.venv/...` still walks through `/app`.

  The base image's `packaging`, `pip`, `setuptools` and `wheel` stay in system
  Python untouched (freeze check 2). The app doesn't import them (checked
  above).
- CI test job:
  - `astral-sh/setup-uv@v10` with `version: "0.13.10"` and
    `enable-cache: true`
  - `uv python install 3.11`, or `python-version: "3.11"`
  - `uv sync --locked`, which includes dev by default
  - `uv run pytest -ra`

  The image job keeps `needs: test`.
- Dependabot:
  - change `package-ecosystem: pip` to `uv`, keeping `directory: /`, the
    weekly schedule and the `opentelemetry` group (decided: kept)
  - the `github-actions` block stays unchanged
  - no `docker` ecosystem entry for now (decided)

**Risks and checks**

| Risk | Check |
| --- | --- |
| uv resolves a different version of some transitive dependency | Diff the `uv export` against `requirements.txt` (must be empty), then freeze checks 1 and 2 |
| uv or uvx leaks into the final image, or the copied venv points at a missing interpreter | Check `command -v uv uvx` (expect nothing), `readlink -f /app/.venv/bin/python` (expect `/usr/local/bin/python3.11`), and the smoke test |
| The universal lock adds platform-only packages | The Linux image freeze is the ground truth. Any extra marker-only entries in `uv.lock` are listed in the report |
| The venv changes runtime behaviour (PATH, `sys.prefix`, the `_distutils_hack` hook no longer loaded) | Smoke test, `/health`, the startup-failure checks, and a `sys.modules` comparison between the baseline and new images while serving `/`, `/health` and a static file |
| The base-image tag drifted since 0.4.0-rc.1 | Freeze check 2. If it fails, compare against `main`'s Dockerfile rebuilt the same day |
| Removing `requirements*.txt` breaks something that reads them | Grep the repo, and the karectl repo's `apps/backend`, for references. Only the Dockerfile, CI and README use them today |

**As built (Phase 1 results)**

- Commits use the `(uv)` scope: `d5d8f89`..`cd7e3e2`.
- All freeze checks pass:
  - the venv is the 67 pins
  - the system Python is `packaging pip setuptools wheel`, as in
    `0.4.0-rc.1`
  - `uv export` gives the same 67 pins, plus the Windows-only `colorama`
- The HTTP probes, startup failures and first-party import order are
  identical to `main`. The image config differs only in the `PATH` prefix
  `/app/.venv/bin`. The one module difference is setuptools'
  `_distutils_hack`, which isn't loaded in the venv.

---

## Phase 2: src layout

**Commits**

1. `refactor: move app/ to src/portal/`, a pure `git mv` with no edits, so
   `git log --follow` works
2. `refactor: import portal.* instead of app.*`
3. `refactor: move templates and static into the portal package`, a `git mv`
   plus the path change
4. `build: package portal with uv_build and run portal.main:app`
5. `test: import portal and check package-relative asset paths`
6. `docs: update README layout`

**Files touched**

- all 25 modules under `app/` → `src/portal/` (imports only)
- `templates/*` (11 files) → `src/portal/templates/`
- `static/*` (7 files) → `src/portal/static/`
- `src/portal/main.py`: `StaticFiles(directory=…)`
- `src/portal/templating.py`: `Jinja2Templates(directory=…)`
- `pyproject.toml`, `uv.lock`, `Dockerfile`, `.dockerignore`
- `tests/conftest.py`, `tests/test_shared_state.py`,
  `tests/test_oauth_client.py` (docstring), `tests/test_route_table.py`
  (the `app_wiring()` helper, decided; see below)
- `README.md`

**Details**

- Asset paths: add `PACKAGE_DIR = Path(__file__).resolve().parent` in a
  single place, e.g. `portal/templating.py` or a tiny `portal/paths.py`.
  - `Jinja2Templates(directory=PACKAGE_DIR / "templates")`
  - `StaticFiles(directory=PACKAGE_DIR / "static")`
  - The mount path `/static`, the name `static` and the template names don't
    change.
- Build backend:
  - `[build-system] requires = ["uv_build>=0.13.10,<0.14"]`,
    `build-backend = "uv_build"`
  - the default `module-root = "src"`, module `portal`
  - The docs say files under the module root go into the wheel, so templates
    and static ship as package data. I'll verify this by building the wheel
    with `uv build` and listing its contents.
- Docker:
  - two-step `uv sync --locked --no-dev --no-install-project`, then
    `COPY src/ ./src/` and `uv sync --locked --no-dev --no-editable`
  - `CMD ["uvicorn", "portal.main:app", "--host", "0.0.0.0", "--port", "8000"]`
  - `WORKDIR /app` stays. With `--no-editable`, the runtime doesn't depend on
    `/app/src` at all, so the image only needs the installed package. Whether
    to drop `src/` from the final image is to be decided; it stays copied for
    now for simplicity.
- Tests:
  - `APP_MODULE = "portal.main"`
  - `tests/test_shared_state.py` walks the `portal` package instead of `app`
  - `conftest.py` drops the `os.chdir` and `sys.path` hacks, because `portal`
    is installed (editable) by `uv sync`
  - one new test imports the app from a temp working directory and fetches
    `/` and `/static/css/bootstrap.min.css`, proving the paths no longer
    depend on the working directory
  - **`app_wiring()` helper change (decided).** In `tests/test_route_table.py`
    the helper records the `/static` mount's directory relative to the
    `portal` package directory, so it still emits `"static"` and
    `tests/snapshots/app_wiring.json` stays byte-identical. The same test
    also asserts that the mount's real directory is **absolute** and
    **exists**. The Phase 2 report calls this helper change out explicitly
    as the one test-logic change in the phase.

**Behaviour notes (intended no-ops, called out)**

- Today a wrong working directory makes `StaticFiles` raise at import, and
  templates 500 at render time. After this phase the paths are absolute, so
  that misconfiguration can't happen. No supported deployment is affected,
  because the image and the tests both run from `/app` or the repo root.
- `load_dotenv()` lookup roots:
  - repo checkout: `src/portal` → `src` → repo root, so the repo `.env`
    is still found
  - image: `/app/.venv/lib/python3.11/site-packages/portal` → … → `/app`, so
    `/app/.env` is still found

  The image has no `.env` anyway, because `.dockerignore` excludes it.

**Risks and checks**

| Risk | Check |
| --- | --- |
| A missed `app.` import, or a string such as `"app.main"` | `grep -rn "\bapp\.\(main\|config\|core\|clients\|routers\|state\|templating\)"`, and the AST comparison below |
| The `app_wiring.json` mount directory changes | The helper records it package-relative, the snapshot stays unchanged, and the test asserts the real path is absolute and exists |
| Templates or static are missing from the wheel or image | `unzip -l dist/*.whl`. In the container: `curl /static/css/bootstrap.min.css` and `/static/favicon.png` (200, sha256 equal to `main`), plus `/`, `/logged-out` and a 401 error page (`/projects`) |
| Import order changes, which changes which startup error appears first | Compare the `sys.modules` insertion order (mapping `app.`→`portal.`) between the old and new trees |
| The `git mv` loses history | Check `git log --follow src/portal/main.py` |

**As built (Phase 2 results)**

- Commits use the `(layout)` scope: `70bae1b`..`b0c9f82`.
- Asset paths: `STATIC_DIR` in `main.py` and `TEMPLATES_DIR` in
  `templating.py`, each `Path(__file__).resolve().parent / …`, instead of one
  shared `PACKAGE_DIR`. A shared module would have added a new first-party
  import and changed the import order; this way the order is identical.
- Docker: the final image holds only `/app/.venv` (no `src/`), as in the uv
  Docker guide ("Non-editable installs"). The builder also copies `README.md`
  (the package readme). The second `uv sync` runs with `--no-cache` and no
  cache mount, because uv decides whether to rebuild a local package from
  `pyproject.toml`, not from `src/` (uv cache docs, "Dynamic metadata").
- The intermediate commits 1–4 don't pass the tests on their own; the tree is
  green again from commit 5.
- Static `ETag`/`Last-Modified` now come from the install time of the wheel
  files rather than the build-context mtime. Both already changed on every
  CI build; bodies are byte-identical.

**AST and string-literal comparison** (script in the scratchpad, output in the
report). For each module in `git show origin/main:app/**` and the new
`src/portal/**`:

1. Parse both with `ast`.
2. Rewrite `ImportFrom.module` `app.*`→`portal.*` in the old tree.
3. Compare `ast.dump(…, include_attributes=False)`.

The expected differences are only the two directory arguments plus the new
`Path` import and `PACKAGE_DIR`. Separately, the multiset of all `str`
constants per module is diffed. Expected: `"static"` and `"templates"` change
from directory arguments into path parts. Nothing else.

---

## Phase 3: ruff + prek

**Commits**

| Commit | Content |
| --- | --- |
| A | `chore(lint): configure ruff`. Config only: `ruff` pinned in the dev group, `[tool.ruff]` in `pyproject.toml` |
| B | `style: ruff format`. Output of `ruff format` only |
| C | `style: apply safe ruff autofixes`. Output of `ruff check --fix` only (safe fixes, `unsafe-fixes = false`) |
| D | `chore(lint): ignore remaining findings`. Per-rule or per-file ignores with a comment explaining each; no code edits |
| E | `chore: add prek.toml` |
| F | `ci: add a lint job and gate the image build on it` |
| G | `docs: document ruff and prek` |

**Files touched:** `pyproject.toml`, `uv.lock` (ruff in dev),
`src/portal/**/*.py` and `tests/*.py` (B and C only), `prek.toml` (new),
optionally a `.gitleaksignore` (new), `.github/workflows/image-backend.yml`,
`README.md`.

**ruff config:**

- `target-version = "py311"`, `line-length = 100` (decided),
  `src = ["src", "tests"]`
- `select = ["E", "W", "F", "B", "UP", "C4", "SIM", "RUF"]`
- **`I` (isort) is not selected at all in this epic** (decided). Sorting the
  names in `from portal.routers import auth, forward_auth, projects,
  internal, vdi, tokens, health` changes the order submodules are imported
  in, which can change which startup error appears first. Import sorting is
  left for a later PR.
- `[tool.ruff.format]` uses the defaults

The `ruff` version will be pinned and cited from its docs and changelog at
that time.

**Rules that look safe but could change behaviour.** Each of these gets an
ignore instead of a fix:

- **F401** (unused import): removing the last import of a module with
  import-time side effects changes when config, k8s or oauth load. Removals
  that drop the only import of a first-party module are reverted and ignored.
- **E722, B904, SIM105, B008** (bare `except`, `raise … from`,
  `Depends()`/`Header()` defaults) are code changes with semantic effects, so
  they are ignored.
- **UP rewrites** (e.g. `Optional` → `X | None`) can change the OpenAPI
  schema. The OpenAPI snapshot catches this; any UP rule that moves it gets
  ignored.
- Commit C is also checked with the `sys.modules` insertion-order comparison,
  in case any remaining fix moves an import.

**`ruff format` and docstrings.** ruff format normalises docstrings: their
indentation, trailing whitespace, and the whitespace just inside the quotes.
FastAPI uses endpoint docstrings as OpenAPI `description`s (through
`inspect.cleandoc`). So commit B is **not** claimed to be AST-identical. The
commit B check is:

1. The AST comparison with docstrings removed from every module, class and
   function node must show no differences.
2. Docstrings are compared separately after `inspect.cleandoc` on both sides.
   Any docstring that differs even after `cleandoc` is listed on its own in
   the report as a docstring-only difference.
3. If `tests/snapshots/openapi.json` (or any snapshot) would change, the
   affected file is excluded from formatting (`[tool.ruff.format] exclude`)
   or the docstring change is reverted with a `# fmt: skip`/`# fmt: off`
   region. Whichever is narrower is used, and it is documented. **The
   snapshot is not updated.**

**prek.toml:**

- `repo = "builtin"`: trailing-whitespace, end-of-file-fixer, check-yaml,
  check-toml, check-merge-conflict, check-added-large-files
  (`--maxkb=1024`; `bootstrap.min.css` is about 230 KB), mixed-line-ending,
  detect-private-key
- `repo = "local"`: `uv run ruff check --fix` and `uv run ruff format`
- **No-secrets check:** `gitleaks` via its upstream pre-commit hook. Before
  adding it, I'll confirm prek supports the hook's `golang` language;
  otherwise I'll use the gitleaks Docker hook or Yelp `detect-secrets`
  (python). The dummy secrets in `tests/conftest.py` go in a
  `.gitleaksignore` by fingerprint, not by editing the test.

The trailing-whitespace and end-of-file fixers would also modify templates
and vendored `bootstrap.*` files. Templates are served byte-for-byte, and
`responses.json` snapshots the rendered HTML, so whitespace edits there would
change responses. So I'll set `exclude` for `src/portal/static/` and
`src/portal/templates/`, and for `tests/snapshots/`.

**CI:** a `lint` job (setup-uv, then `uv run ruff check` and
`uv run ruff format --check`) and `image.needs: [test, lint]`. prek itself is
not run in CI in this phase, so it doesn't duplicate ruff. Adding
`j178/prek-action` is to be decided.

**Checks**

- After B and after C: tests and snapshots pass, and the snapshots are
  unchanged.
- After B: the AST comparison without docstrings (Phase 2 script, old =
  Phase 2 HEAD) shows no differences. Docstring-only differences after
  `cleandoc` are listed separately (see above).
- After C: every AST difference is listed and justified as a safe-fix
  category. The goal is none that touch runtime paths.
- `sys.modules` import order is unchanged.
- Image file tree: only the `.py` files changed, and the freeze is identical.

**As built (Phase 3 results)**

- Commits use the `(lint)` scope: `576200e`..`235631a`.
- `[tool.uv] required-version = ">=0.13.7"` (decided). Dependabot's uv
  updater runs 0.13.7 (`dependabot-core/uv/Dockerfile`). It refuses
  `>=0.13.10`, and it leaves this `uv.lock` byte-identical. uv 0.10.7 is
  refused.
- ruff 0.17.6 and prek 0.5.12 are in the `dev` group.
- **Format.** With docstrings set aside, the AST is identical. 52
  docstrings still differ after `inspect.cleandoc`, but only in whitespace
  at the start or end. FastAPI strips that (`routing.py`: `cleandoc`, then
  `.strip()`), so no snapshot moved and nothing was excluded.
- **Safe fixes.** Four: F841 `except … as e` (2), F541, and RUF010.
- **Remaining findings.** B008 is handled with
  `flake8-bugbear.extend-immutable-calls` (`fastapi.Depends`, `Header`,
  `Query`) rather than an ignore. 25 others are per-file ignores, each with
  a reason (see Findings 30).
- **prek.**
  - `check-added-large-files` keeps its default 500 KB, because the largest
    file is 228 KB.
  - The whitespace fixers are excluded per hook (static, templates,
    snapshots), so the large-file check still covers the static files.
- **gitleaks** v8.30.1 runs through its `golang` hook. A `.gitleaks.toml`
  allowlist (decided) replaces `.gitleaksignore`, because fingerprints
  include the commit and line. The allowlist covers only the dummy
  `JSON_SECRET_KEY`, only in `tests/conftest.py`. The path regex is
  `(^|/)tests/conftest\.py$`, because gitleaks matches `./…` or absolute
  paths depending on the mode.
- **CI.** The lint job runs `ruff check --output-format=github` and
  `ruff format --check`. The image job needs `[test, lint]`.

---

## Phase 4: docs, agents, spec (no runtime change)

**Commits**

1. `docs: add Zensical site`
2. `ci: build the docs on pull requests`
3. `docs: add AGENTS.md and vendor the FastAPI skill`
4. `docs(spec): add ADRs 0001-0005 and constraints`. **ADR 0006 is not
   written here**; it is written in Phase 5 only (decided).
5. `docs(spec): add the iteration plan`. This is the first commit of this
   file. It stays uncommitted until here (decided), and is updated with what
   actually happened in Phases 1–3.

**Files touched (all new unless noted)**

- `zensical.toml`
- `docs/index.md` (overview)
- `docs/architecture.md` (what the portal does: login, forward-auth, catalogue,
  VDI, internal API; module map)
- `docs/contract.md`:
  - `/auth/validate` inputs (orig, headers, cookies) and outputs
    (`Remote-User`, `X-Auth-User/Email/Groups/Project`, `Authorization`,
    `X-Auth-Set-Cookie`, `X-Auth-Set-Refresh-Cookie`, and for `/hub` and
    `/user/` paths `X-Auth-Stamp/Signature/Audience` with
    HMAC-SHA256(`AUTH_SIG_SECRET`, `user|project|audience|stamp`))
  - `/internal/*` (TokenReview, `system:serviceaccount:jupyterhub:hub`)
  - all env vars with defaults
  - all cookies (`karectl-session`, `karectl-project`,
    `karectl-auth-token[-<project>]`, `karectl-refresh-token[-<project>]`)
- `docs/development.md` (uv, prek, tests, snapshots, `UPDATE_SNAPSHOTS=1`)
- `docs/release.md` (tag `vX.Y.Z` → CI → GHCR → bump the tag in karectl
  `apps/backend/envs/*/image-patch.yaml`)
- `AGENTS.md`
- `.agents/skills/fastapi/` (from the fastapi 0.140.0 wheel)
- `spec/adr/0001-split-portal-from-karectl.md`
- `spec/adr/0002-pinned-locked-dependencies.md`
- `spec/adr/0003-app-package-restructure.md`
- `spec/adr/0004-uv.md`
- `spec/adr/0005-src-layout.md`
- `spec/constraints.md`
- `spec/iteration-plan.md` (first commit)
- `.dockerignore` (edited: exclude `docs/`, `spec/`, `.agents/`, `site/`)
- `.gitignore` (new or edited: `site/`)
- the CI workflow (docs build step)
- `pyproject.toml` and `uv.lock`, only if Zensical goes in a `docs` group
  (see below)

**Docs build in CI:** a separate `docs` job on `pull_request`:
`uvx zensical==0.1.3 build --strict` (or `uv run --group docs`). It runs no
deploy and has no Pages permissions. It does not gate the image build.

Zensical goes in an isolated tool environment (`uvx`), not in the project
lock. Zensical's own dependencies (click, pygments, markdown, pyyaml, jinja2,
…) overlap the runtime pins. Putting it in the same `uv.lock` could force a
runtime package to move, and the lock has one version per package across
groups. If `uv lock` with a `docs` group leaves every runtime pin unchanged,
I'll use the group (so Dependabot bumps it). Otherwise I'll use
`uvx zensical==<pin>`.

**Checks**

- `zensical build --strict` passes locally.
- The image is unchanged:
  - The Dockerfile copies only `pyproject.toml`, `uv.lock` and `src/`, and
    `.dockerignore` also excludes the new paths.
  - Build the image before and after this phase and compare a file-tree hash
    (`find /app /app/.venv -type f -exec sha256sum`) plus the freeze. Both
    must be equal.
  - `git diff --stat` for the phase touches no file under `src/`, `tests/`
    or the `Dockerfile`.

**As built (Phase 4 results)**

- **Zensical 0.1.4** (latest, 2026-11-27) is in a `docs` group. Adding it
  moved none of the 75 existing pins and added 7, so the group was used
  rather than `uvx`.
- **Docs CI.** A separate `docs.yml` workflow (pull requests, read-only, no
  cache) runs
  `uv run --locked --only-group docs zensical build --clean --strict`.
  Strict mode was checked to fail on a broken link or anchor.
- **The FastAPI skill** (decided: the wheel copy) was copied from the
  0.140.0 wheel. The 8 files match the wheel's RECORD hashes, and the MIT
  `LICENSE` is included. `README.md` holds
  `Source: copied from fastapi 0.140.0` and the refresh commands, which
  were checked to reproduce the copy.
- **Skill check.** A lint-job step fails when that line doesn't match
  fastapi's version in `uv.lock`. It was checked against a simulated bump.
- **This file** was already committed (`cce83a2`), so the last Phase 4
  commit updates it instead.

---

## Phase 5: image rename

**Commits**

1. `ci: publish the image as ghcr.io/karectl/portal`
2. `docs(spec): add ADR 0006 image rename`
3. `docs: add the cutover checklist to release.md`
4. `docs(spec): draft the karectl-side patch`

**Files touched**

- `.github/workflows/image-backend.yml`: `image-name: portal`, the header
  comment, and maybe renaming the file to `image.yml` (to be decided; a rename
  changes the required-check name if branch protection uses it)
- `README.md`, `docs/release.md`, `docs/index.md`
- `spec/adr/0006-image-rename.md`
- `spec/karectl-image-rename.patch`

`reusable-image-build.yml` is unchanged, since it already builds
`IMAGE=${registry}/${owner}/${image-name}`. Cosign signing keeps the same
`COSIGN_PRIVATE_KEY` and `COSIGN_PASSWORD` secrets, so Kyverno's
`k8s://kyverno/cosign-pub` key still verifies.

**The karectl patch.** karectl `main` pins dev to `0.2.0-beta.2` because your
PR deploying 0.4.0-rc.1 to dev is on hold, not because the clone is stale.
The patch is drafted so it applies **with or after** that PR. It changes only
the image repository part of each `image:` line and leaves the tag to that
PR, or documents the tag per environment as a separate step. Before drafting
it, **I'll ask you which karectl branch to base it on**. Its contents:

- `apps/backend/envs/{dev,stg,prd}/image-patch.yaml`: the image becomes
  `ghcr.io/karectl/portal:<tag>`. These overlays use strategic-merge
  `patches`, not kustomize `images:`/`newName`. If any branch has an
  `images:` block, the patch covers it too.
- `apps/backend/base/deployment.yaml`: the placeholder becomes
  `example.org/placeholder/portal:latest`, which is cosmetic.
- `apps/kyverno/envs/dev/policies/verify-image-signatures.yaml`: add
  `ghcr.io/karectl/portal:*` and `ghcr.io/karectl/portal@*` next to
  `ghcr.io/karectl/karectl-backend*`. The old entry is kept until cutover.
  I'll cite the Kyverno docs for wildcard matching at that time.
- The karectl docs that mention `karectl-backend` as the image (not the
  ServiceAccount or RBAC names, which stay).

**Cutover checklist (`docs/release.md`)**

1. The first `v*` tag push creates the GHCR package. Set its visibility to
   public to match `karectl-backend`, and confirm the portal repo has
   Actions write access.
2. Open the karectl PR (above).
3. Rollback: revert the karectl PR. The old image still exists.

**Checks:** `actionlint`, if available, on the workflows.
`docker/metadata-action` output shows `ghcr.io/karectl/portal`, from a local
dry run of the tag derivation where feasible. The image content is unchanged
from Phase 4 (same file-tree hash).

**As built (Phase 5 results)**

- **Portal commits** (`(image)` scope): `d6a00ab`..`483d758`, plus ADR
  0006 (`1869dbc`).
  - `image-name: portal`.
  - The file, workflow and job names are unchanged, so required checks
    still match.
  - `reusable-image-build.yml` is unchanged: it builds
    `${registry}/${owner}/${image-name}`, so a `v1.2.3` tag gives
    `ghcr.io/karectl/portal:1.2.3` and `:sha-<commit>`.
- **No `spec/karectl-image-rename.patch`** (decided). The karectl change is
  committed on karectl's `chore/ss-portal-image` branch (local, not
  pushed), which already held the unmerged 0.4.0-rc.1 dev/stg pins:
  - `3c31ad89`: Kyverno adds `ghcr.io/karectl/portal*`, next to the old
    pattern.
  - `1fb70334`: the base placeholder is renamed.
  - The dev/stg overlays move to `ghcr.io/karectl/portal:<tag>` only once
    that tag exists.
- **Kyverno pattern.** The trailing-`*` form, like the existing entry.
  - The Kyverno 1.18.0 CRD (chart 3.8.0, rendered with
    `kubectl kustomize --enable-helm`) says "Wildcards ('*' and '?') are
    allowed".
  - The 1.18 docs only show this form (`'ghcr.io/kyverno/test-verify-image*'`).
    They don't document `:*` or `@*`, so the plan's `portal:*`/`portal@*`
    were not used.
  - The registry allowlist policy (`ghcr.io/karectl/*`) already admits the
    new name.
- **GHCR visibility.** `ghcr.io/karectl/karectl-backend` answers anonymous
  pulls, and `ghcr.io/karectl/portal` doesn't exist yet. The Deployment has
  no `imagePullSecrets`, so the checklist makes the new package public.
- **Old workflow.** karectl's old `image-backend.yml` is mentioned in the
  karectl commit and the checklist, not removed (decided). It goes later,
  with `ci/backend`.
- **prd tag mismatch** (`v1.0.0` against tags without `v`). It is noted in
  the checklist and ADR 0006. The tag format is unchanged (decided).

---

## Decisions and open questions

Resolved items keep their numbers so the cross-references above still work.

1. **Branching (decided).** One branch, `chore/ss-development-setup`, with
   separate commits per phase.
2. **Snapshot vs package-relative static path (decided).** The
   `app_wiring()` helper records the directory relative to the `portal`
   package, so `app_wiring.json` is unchanged. The test also asserts that the
   real directory is absolute and exists, and the Phase 2 report calls out
   the helper change.
3. **ADR 0006 (decided).** Written in Phase 5 only. Phase 4 writes 0001–0005.
4. **Freeze proof (decided).** The three checks in
   [Freeze proof](#freeze-proof-every-phase). `packaging` is absent from the
   venv and is not added. There is no install into system Python.
5. **fastapi-skills source (decided).** Vendor the copy shipped inside the
   fastapi 0.140.0 wheel, record the version in its README, and fail CI when
   it doesn't match `uv.lock`.
6. **Dependabot (decided).** The `opentelemetry` group is kept, even though
   no `opentelemetry-*` package is in the lock today. No `docker` ecosystem
   entry for now, so the `ghcr.io/astral-sh/uv` and `python:3.11-slim` tags
   are bumped by hand.
7. **ruff line length (decided).** 100.
8. **`origin/main` (resolved).** You confirmed `main` is up to date at
   `a217873`. The branch is cut from it.
9. **karectl dev pin (resolved).** karectl `main` pins dev to `0.2.0-beta.2`
   because your PR deploying 0.4.0-rc.1 is on hold. The clone is not stale
   and the baseline is unaffected. **Decided:** the change goes on that
   PR's branch, `chore/ss-portal-image`, itself.
10. **The karectl repo still has its own `image-backend.yml` (decided).** It is
    a `workflow_dispatch` workflow with `context: ci/backend` that pushes
    `ghcr.io/karectl/karectl-backend`. A manual run there would publish a
    stale image under the old name. **Decided:** mention it only, in the
    karectl commit and the cutover checklist; it is removed later with
    `ci/backend`.
11. **Phase 3 import sorting (decided).** `I` is not selected in this epic.
12. **Phase 3 docstrings (decided).** ruff format's docstring changes are
    compared after `cleandoc` and listed separately. A snapshot change means
    that file is excluded from formatting; the snapshot is not updated.
13. **uv floor (decided).** `required-version = ">=0.13.7"`, not
    `>=0.13.10`, so that Dependabot's uv 0.13.7 can still update the lock.
14. **gitleaks ignores (decided).** A `.gitleaks.toml` allowlist, not
    `.gitleaksignore`.

## Findings (left unchanged, for Epic 2)

Security:

1. `DELETE /internal/vdi/{username}/{project}` has **no auth dependency**.
   Anyone who can reach the service can delete any user's VDI
   (`routers/vdi.py`).
   **Fixed (SEC-02):** the route uses `verify_internal_token`, like the
   other `/internal/` routes, so only the JupyterHub hub's service account
   can call it. `POST /shutdown-vdi` calls the function directly and still
   works.
2. The `/auth/validate` static allowlist uses a substring and suffix match
   on the full URL (`"/static/" in url`, `url.endswith(".json")` etc.,
   `core/static_resources.py`). Any URL that contains `/static/`, or ends in
   an allowlisted extension (including via the query string), is
   authenticated with 200 with no token. The `^/guacamole/api/.*` pattern
   also allows the whole Guacamole API.
   **Fixed (SEC-01):** the check uses only the path of the original URL,
   before URL-decoding, so the query string can't make a URL static. A
   path with `%`, `;` or a `.` or `..` segment never matches, so an encoded
   or dot-segment path can't point a "static" URL at a protected page. The
   `^/guacamole/api/.*` pattern is removed. The patterns match only at
   the start of the path (`/hub/static/`, `/static/`) or the whole path
   (`/favicon.ico`, `/hub/logo`), and the file extensions only on
   Guacamole's own assets, so `/hub/api/users/x.json` or
   `/user/<name>/files/x.json` needs a token.
3. `GET /api/groups` is unauthenticated and lists all groups.
   **Fixed (SEC-10):** it requires a logged-in user (`require_user`), so
   an anonymous caller gets a 401 and no longer learns the group names.
   Nothing in the portal or karectl calls it, so it could also be removed.
4. `POST /api/cleanup-session` trusts a client-supplied `X-Auth-User` header
   to revoke someone's tokens. It raises `KeyError` (500) when the user has
   no entry.
   **Fixed (SEC-03):** the route uses `verify_internal_token`, so only the
   JupyterHub hub's service account can call it, and `X-Auth-User` can only
   come from the hub. karectl's logout hook sends the hub token to the
   in-cluster Service. An unknown user returns 200.
5. `POST /api/vdi/refresh-token`: a bare `except: pass` swallows the
   "Token user mismatch" 403, and the tokens are passed in query strings.
   **Fixed (SEC-06):** `current_token` is checked with `verify_token`
   (Keycloak's signature, issuer and audience), so a forged token gets a
   401 and another user's token a 403, before Keycloak is called. Expiry
   isn't checked here, because an expired token is why the caller
   refreshes. The access token Keycloak returns must also belong to
   `user`, otherwise a 403 is returned instead of the tokens, so someone
   else's refresh token can't be exchanged. The tokens are still in the
   query string (SEC-08).
6. `GET /api/refresh-token` decodes without verification and always returns
   the input token as `"valid"`.
   **Fixed (SEC-06):** it answers `"valid"` only for a token that
   `verify_token` accepts (signature, issuer, audience and expiry) and that
   belongs to `user`. Otherwise it returns 401, or 403 for another user's
   token. It still doesn't refresh anything.
7. Insecure defaults: `SESSION_SECRET="dev-secret-key"` and
   `AUTH_SIG_SECRET="change-me"`.
   **Fixed (SEC-05):** both are required and have no default. The portal
   doesn't start if either is missing, empty or one of the old defaults,
   so nobody can forge a session cookie or a JupyterHub identity signature
   with a known key. karectl sets them from the secret store.
8. `SessionMiddleware(https_only=False)`; every cookie has `secure=False`.
   **Fixed (SEC-09):** the session cookie, every `set_cookie` and the
   `X-Auth-Set-Cookie` headers are `Secure`, so a browser never sends the
   session or a token over plain HTTP. The portal now reads
   `SESSION_HTTPS_ONLY`, which karectl already sets to `true`. Only `false`
   turns it off, for local development.
9. TLS verification is disabled for Keycloak, Guacamole and JWKS
   (`verify=False`, `CERT_NONE`).
   **Fixed (SEC-04):** every outbound client (Authlib, httpx and
   `PyJWKClient`) uses one `ssl.create_default_context()` from
   `core/tls.py`, which checks the certificate and the hostname against
   the system CA bundle. A man in the middle can no longer serve its own
   JWKS keys or read the client secret and tokens. An internal CA is added
   through `SSL_CERT_FILE`, as in karectl's `karectl-ca-bundle`.
10. Guacamole JSON auth uses AES-CBC with a null IV (this matches Guacamole's
    spec, but is noted).
    **Kept (SEC-13):** Guacamole requires the all-zero IV, so it can't
    change on the portal side. A comment in `core/guacamole.py` cites the
    Guacamole manual. Also noted: the manual asks for a 128-bit
    `json-secret-key` (32 hex digits), but `_aes256_cbc_encrypt` only
    accepts a 256-bit key (64 hex digits).
11. Secrets in logs:
    - `auth_callback` prints the whole session, including tokens
    - the tunnel debug prints the `Authorization` and `Cookie` headers
    - `/internal/.../profiles` prints the profile env values
    **Fixed (SEC-10):** none of these values reach the log now. The
    session dump and the OAuth state value are gone, the tunnel debug says
    only whether each header is present, and the profiles print is a
    count. Also found and fixed: `/auth/validate` printed the original
    URL and the post-login redirect was printed whole, and both can carry
    `?token=`, so their query string is dropped. So is a rejected
    post-login redirect's. The Guacamole redirect is
    printed without its token.
12. Access tokens in URLs: `/launch` puts `token=…` in the JupyterHub login
    URL; `/api/vdi/connect` puts the Guacamole token in the redirect.
    **Partly fixed (SEC-08):** ADR 0008 lists every place a token
    travels in a URL or the `VDIInstance` spec, and the steps to move them
    to cookies, Secrets and POST bodies, with their owners. Done: `/launch`
    no longer puts the token in the JupyterHub URL (the project cookie
    carries it), karectl's JupyterHub authenticator ignores URL tokens, and
    neither the portal's access log nor the auth proxies' log query
    strings. Still open, for the VDI controller (`cr8tor`) and VDI image
    owners: the tokens in the `VDIInstance` spec and pod env, and in the
    VDI's `/auth/sso` and refresh-route URLs.
13. VDI-context detection trusts `X-Forwarded-For` and `X-Real-IP`, which
    clients can spoof.
    **Fixed (SEC-07):** the client address is the TCP peer, unless the peer
    is the Cilium gateway. Then it is the last `X-Forwarded-For` entry,
    which the gateway's Envoy appends. The gateway addresses are read from
    the `CiliumNode` resources, because they are per-node and change when
    a node is replaced: the ingress IP (AKS) and the `CiliumInternalIP`
    (k3s with Cilium's external Envoy). `X-Real-IP` is no longer read. A VDI user can no
    longer escape the project limit by sending their own header. If the
    `CiliumNode` list fails, no address is trusted and `X-Forwarded-For`
    is ignored. An old list isn't kept, because a replaced node's ingress
    IP can be given to a pod, which could then set its own header.
14. CORS: `allow_headers=["*"]` with credentials.
15. `_safe_internal_redirect` accepts `http://`.
    **Fixed (with SEC-09):** an `http` target is changed to `https`, so the
    user isn't sent to plain HTTP, where the `Secure` cookies aren't sent.
    It isn't rejected, because the auth proxies build it from nginx's
    `$scheme`, which is `http` behind the gateway.
16. The container runs as root. The base image is a floating tag with no
    digest pin.
    **Fixed (SEC-11):** the image runs as `10001:10001`, a system user with
    no home or shell, so a code execution bug no longer gives root in the
    container. The app files stay root-owned and read-only to it. The
    base images were already pinned by digest (`7858721`). karectl adds
    `runAsNonRoot`, `allowPrivilegeEscalation: false` and drops all
    capabilities.
17. In karectl's Kyverno policy, signature verification is
    `validationFailureAction: Audit` with `required: false`, so it isn't
    enforced.

Bugs and quality:

18. `GET /vdi/reconnect` renders `guacamole-redirect-helper.html`, which
    doesn't exist, so it returns 500 (`TemplateNotFound`).
19. `POST /shutdown-vdi` with no `project` field deletes `<user>-none`.
    `delete_vdi_instance`'s error JSON is discarded and it always redirects.
    **Fixed (with SEC-12):** a missing or invalid `project` is a 400, and a
    failed delete shows an error page with the Kubernetes API's status. A
    404 still redirects, because the VDI is already gone. SEC-12 also
    added an `Origin`/`Referer` check to this route.
20. `verify_token` builds a new `PyJWKClient` per call, fetching JWKS on
    every request. It also checks the issuer against
    `build_service_url('keycloak')`, not `KEYCLOAK_EXTERNAL_URL`, which
    breaks if they differ.
    **Fixed (with SEC-06):** one `PyJWKClient` is shared, so the JWKS is
    cached for 5 minutes and fetched again for an unknown key id. The
    issuer is `KEYCLOAK_EXTERNAL_URL`'s realm, as in the OAuth client.
21. `revoke_user_tokens` swallows all errors (`except Exception as e: pass`).
22. Error responses and pages include raw exception text
    (`Project not found: {e}`, etc.).
    **Fixed (SEC-10):** the responses keep their message and status but
    no longer include the exception text, which could carry Kubernetes API
    details. The detail is printed in the portal's log instead.
23. `print(…, flush=True)` everywhere instead of `logging`.
24. `fastapi[all]` pulls dev and cloud tooling into the runtime image
    (`fastapi-cli`, `fastapi-cloud-cli`, `sentry-sdk`, `rich`, `typer`,
    `watchfiles`, `rignore`, `fastar`). This is allowed by the pins, but it
    is image bloat and attack surface.
25. `requirements-dev.txt` didn't pin `packaging`, which pytest requires.
    **Resolved in Phase 1:** `uv.lock` pins it (26.4) in the dev group.
26. The Dependabot `opentelemetry` group is dead config (see Decisions #6).

Found during Phases 1–4:

27. Config that is read but never used: `AUTH_SIG_TTL` (JupyterHub's
    authenticator has its own), `KARECTL_PLATFORM`, `KARECTL_BACKEND` and
    `MAX_RETRIES` (`config.py`).
28. **To verify in karectl.** The auth proxies set `X-Auth-Token-Cookie` and
    `X-Project-Cookie` from nginx's `$cookie_karectl_auth_token` and
    `$cookie_karectl_project`. nginx's `$cookie_` variables match the name
    literally, and the cookies are named with dashes (`karectl-auth-token`,
    `karectl-project`), so these headers may always be empty. The portal
    still finds both cookies through the `Cookie` header.
29. karectl's `prd` overlay pins `ghcr.io/karectl/karectl-backend:v1.0.0`.
    This repo's pipeline publishes tags without the `v` (`1.0.0`), so that
    tag can't come from here. dev and stg pin `0.2.0-beta.2`. Relevant to
    the Phase 5 cutover.
30. ruff findings in code that predates ruff, ignored per file in
    `pyproject.toml`:
    - B904 `raise` in `except` without `from` (7)
    - E501 long lines (11)
    - F841 unused `email` and `vdi_created` in `projects.py` (2)
    - E722 bare `except` in `routers/tokens.py` (1). Gone with the SEC-06
      fix, and its ignore with it.
    - SIM102, SIM108, SIM110 (1 each)
    - B905 `zip` without `strict=` in `tests/test_route_table.py` (1)
31. gitleaks is feature-complete: upstream now ships security patches
    only and points to Betterleaks. Revisit the secret scanner later.
32. Static `ETag` and `Last-Modified` come from file mtimes, which are set
    at image build (wheel install) time. Every build gets new values, as
    before Phase 2.
