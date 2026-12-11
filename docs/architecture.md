# Architecture

## What talks to the portal

```mermaid
flowchart LR
    browser[Browser] -->|portal pages, login| portal
    jhproxy[JupyterHub auth proxy<br/>nginx] -->|auth_request /auth/validate| portal
    guacproxy[Guacamole auth proxy<br/>nginx] -->|auth_request /auth/validate| portal
    hub[JupyterHub hub] -->|/internal/* with its SA token| portal
    portal -->|OIDC, token refresh, JWKS| keycloak[Keycloak]
    portal -->|Project, Group, VDIInstance CRs<br/>TokenReview| k8s[Kubernetes API]
    portal -->|encrypted JSON auth| guac[Guacamole]
```

- **Browser.** Users open the portal, log in through Keycloak, pick a
  project and launch its VDI desktop. From inside the desktop they launch
  the project's other apps, such as JupyterHub.
- **Auth proxies.** The JupyterHub and Guacamole auth proxies in `k8tre/k8tre`
  (`apps/jupyterhub/base/auth-proxy-nginx.yaml`,
  `apps/guacamole/base/guacamole-auth-proxy.yaml`) send each request to
  `http://portal.backend.svc.cluster.local/auth/validate` and pass the
  identity headers it returns on to the app. See [Contract](contract.md).
- **JupyterHub hub.** Calls `/internal/projects` and
  `/internal/projects/{project}/profiles` to build its spawn options.
- **Keycloak.** Login (Authlib OIDC client), token refresh and revocation,
  and the JWKS used to verify access tokens.
- **Kubernetes API.** The app reads `projects.research.k8tre.io` (the
  catalogue), `groups.identity.k8tre.io` (who belongs to which project) and
  `vdiinstances.k8tre.io` (VDI desktops), all `v1alpha1`. It also uses
  TokenReview to check the callers of `/internal/*`. It uses the in-cluster
  config, or a kubeconfig outside a cluster.
- **Guacamole.** VDI connections use Guacamole's encrypted JSON
  authentication.

## Code layout

```
src/portal/
  main.py               creates the FastAPI app: middleware, /static mount, exception handler, routers
  config.py             env var settings and URL helpers
  state.py              shared in-memory state (active_user_sessions)
  templating.py         the shared Jinja2 templates instance
  clients/              Keycloak OAuth client, Kubernetes API clients
  core/                 helpers shared by the routers (tokens, sessions, access, VDI, Guacamole, ...)
  routers/              one APIRouter per area: auth, forward_auth, projects, internal, vdi, tokens, health
  templates/, static/   Jinja2 templates and static files, found from the package directory
```

The modules import shared objects with `from portal.x import name`, so every
module uses the same OAuth registry, Kubernetes clients and session store.
`tests/test_shared_state.py` checks this.

Importing `portal.main` does real work. It reads the required env vars,
loads the Kubernetes config and registers the OAuth client, and the app
fails to start if any of them is missing. The order the routers are imported
in therefore decides which error appears first, which is why imports are not
sorted automatically.

## State

- **Server-side session.** Starlette's `SessionMiddleware` keeps the
  session in the signed `k8tre-session` cookie. It holds the user, the
  tokens and the current project.
- **`active_user_sessions`.** An in-memory dict in `portal.state`. It is per
  process and is lost on restart.
- **Per-project cookies.** These hold the project-scoped access and refresh
  tokens, so JupyterHub and Guacamole requests can be checked without the
  portal session. See [Contract](contract.md#cookies).
