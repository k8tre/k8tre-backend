# 0005. Use a src layout with an installable `portal` package

- Status: accepted
- Date: 2026-11-30

## Context

The package was `app/` at the repo root, and the templates and static
files were found relative to the working directory. The app only worked
when started from the repo root or `/app`. The tests had to `chdir` and
patch `sys.path`.

## Decision

- Move the package to `src/portal/`, built with the `uv_build` backend.
  Its default module root is `src/`.
- Move `templates/` and `static/` into the package, so they ship in the
  wheel as package data. `main.py` and `templating.py` find them from their
  own location (`STATIC_DIR`, `TEMPLATES_DIR`).
- The image installs the package non-editable and runs
  `uvicorn portal.main:app`.

## Consequences

- The app works from any working directory. A test starts it from an empty
  temporary directory.
- `import portal` works without path tricks, because `uv sync` installs it
  (editable) in development.
- The image contains only the venv, and the source tree isn't needed at run
  time.
- The snapshot of the static mount records the directory relative to the
  package. A test checks that the real directory is absolute and exists.
- Static responses' `ETag` and `Last-Modified` come from the install time
  of the files in the image, as they came from the build context before.
  They change on every build.
