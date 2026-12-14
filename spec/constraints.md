# Constraints

What any change to the portal must respect. The details are in
`docs/contract.md`, and the reasons are in the ADRs in `spec/adr/`.

## Runtime and image

- **Python 3.14.** The image is `python:3.14-slim`, and `requires-python`
  is `>=3.14,<3.15`.
- **The container contract.** k8tre's Deployment
  (`k8tre/k8tre`, `apps/backend`) relies on these:
  - `WORKDIR /app`
  - port 8000
  - `CMD ["uvicorn", "portal.main:app", "--host", "0.0.0.0", "--port", "8000"]`
  - no entrypoint wrapper
  - `USER 10001:10001`, numeric so that `runAsNonRoot` can be checked. The
    app doesn't write to its files at run time
- **The image name.** It is `ghcr.io/k8tre/k8tre-backend`. The k8tre
  GitOps repository (`k8tre/k8tre`, `apps/backend`) pins it, so changing
  it needs a matching change there.
- **The image must stay pullable without credentials.** k8tre's
  Deployment has no `imagePullSecrets`, so the GHCR package must be
  public.
- **The runtime dependencies are the locked pins.** Nothing else goes into
  the image venv. Changing a pin is a reviewed change to `pyproject.toml`
  and `uv.lock`, and it must pass the CVE audit and the image scan
  (ADR 0007, `docs/patch-and-update-strategy.md`).
- **Everything else is pinned too:** the base images by digest and the CI
  actions by commit.
- **Start-up fails loudly.** A missing `JSON_SECRET_KEY`, `SESSION_SECRET`,
  `AUTH_SIG_SECRET`, `KEYCLOAK_CLIENT_ID` or `KEYCLOAK_CLIENT_SECRET`, a
  default or empty `SESSION_SECRET` or `AUTH_SIG_SECRET`, or a missing
  Kubernetes config, makes the import of `portal.main` fail. `tests/test_startup.py`
  pins this.

## Interfaces other services depend on

- **`/auth/validate`.** The JupyterHub and Guacamole auth proxies in `k8tre/k8tre`
  call it at `http://portal.backend.svc.cluster.local/auth/validate` and
  depend on:
  - the inputs it accepts (`X-Original-*`, `X-Auth-Token-Cookie`,
    `X-Project-Cookie`, cookies)
  - its status codes
  - the headers it returns (`X-Auth-*`, `Remote-User`, `Authorization`,
    `X-Auth-Set-Cookie`, `X-Auth-Set-Refresh-Cookie`)
- **The `X-Auth-Signature` scheme.** HMAC-SHA256 with `AUTH_SIG_SECRET` over
  `user|project|jupyterhub|stamp`. JupyterHub verifies it.
- **`/internal/*`.** It is for JupyterHub. Callers are checked with a
  Kubernetes TokenReview, and only `system:serviceaccount:jupyterhub:hub`
  is accepted.
- **Cookie names and domain.** `k8tre-session`, `k8tre-project`,
  `k8tre-auth-token[-<project>]` and `k8tre-refresh-token[-<project>]`,
  on `.<K8TRE_EXTERNAL_DOMAIN>`. The proxies and JupyterHub read them.
- **The CRDs.** `projects.research.k8tre.io`, `groups.identity.k8tre.io`
  and `vdiinstances.k8tre.io`, all `v1alpha1`, in `K8TRE_NAMESPACE` or
  the project namespaces.
- **The env var names and defaults** in `docs/contract.md`. k8tre's
  Deployment sets them.

## How changes are made

- **Behaviour is pinned by the snapshots** in `tests/snapshots/`. A refactor
  passes them unchanged, and an API change updates them on purpose and says
  so.
- **The import order of the package is behaviour,** because it decides
  which start-up error appears first. Imports are not sorted mechanically
  (ruff's `I` rules are off).
- **Templates and static files are served byte for byte.** Formatters and
  whitespace fixers exclude them.
- **Security findings** are fixed in their own reviewed changes, not as
  side effects.
