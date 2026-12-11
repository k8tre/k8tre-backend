# 0003. Split the single main.py into a package, behind characterisation tests

- Status: accepted
- Date: 2026-11-25

## Context

The whole app was one `main.py`: config, clients, helpers and every route.
It was hard to review, and there were no tests to show that a change kept
behaviour.

## Decision

1. Add characterisation tests first (`19eb9af`, `a00a625`):
   - snapshots of the route table, the OpenAPI schema and the app wiring
     (middleware in order, mounts, exception handlers)
   - recorded responses for a set of requests
   - start-up tests with and without the required env vars and the
     Kubernetes config
   - a check that no two routes match the same request
2. Move the code, without changing it, into a package (`app/`, now
   `src/portal/`; see ADR 0005):
   - `config`, `state` and `templating`
   - `clients/` (OAuth, Kubernetes)
   - `core/` (shared helpers)
   - `routers/`, one `APIRouter` per area
   - `main.py`, which creates the app
3. Shared objects are imported with `from <package>.x import name`, so
   there is one instance of each. A test checks this.
4. CI runs the tests and only builds the image if they pass.

This was PR #8.

## Consequences

- Behaviour is pinned. A refactor must pass the snapshots unchanged, and a
  deliberate API change updates them visibly.
- Because routes can't overlap, the order the routers are included in
  doesn't matter.
- Importing the package still has side effects (env vars, Kubernetes
  config, the OAuth client), so the import order still decides which
  start-up error appears first. Imports must not be reordered
  mechanically (see ADR 0005 and the ruff config).
