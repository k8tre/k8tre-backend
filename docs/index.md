# karectl portal

The portal is the FastAPI backend of the karectl Trusted Research Environment.
It:

- logs users in with Keycloak (OIDC) and keeps a server-side session
- answers forward-auth requests from the JupyterHub and Guacamole auth
  proxies (`/auth/validate`), so those apps only see authenticated,
  authorised requests with identity headers
- lists the projects a user belongs to and the apps each project offers,
  and launches them
- creates, shows and shuts down VDI desktops (Guacamole)
- serves a small internal API to JupyterHub (project list and spawn
  profiles)

It runs as the image `ghcr.io/karectl/portal` (up to 0.4.0-rc.1:
`ghcr.io/karectl/karectl-backend`). The Kubernetes
manifests live in the `karectl/karectl` repository (`apps/backend`), and
ArgoCD deploys them.

| Page | What it covers |
| --- | --- |
| [Architecture](architecture.md) | the parts of the app and the systems it talks to |
| [Contract](contract.md) | what other services rely on: forward-auth headers, the internal API, env vars, cookies |
| [Development](development.md) | uv, tests, snapshots, ruff, prek, these docs |
| [Releases](release.md) | from a git tag to a running image |

Design decisions are recorded as ADRs in `spec/adr/`, and the constraints
any change must respect are in `spec/constraints.md`.
