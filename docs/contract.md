# Contract

Other services depend on this behaviour. Changing anything on this page
needs a matching change in `k8tre/k8tre` (the auth proxies, JupyterHub,
the Deployment). The snapshot tests in `tests/snapshots/` pin the routes,
the OpenAPI schema and a set of responses.

## Forward-auth: `GET /auth/validate`

The JupyterHub and Guacamole auth proxies call this with nginx
`auth_request` for every request to their app. A 200 lets the request
through, and the proxy copies the identity headers onto it. A 401 or 403
blocks it.

### Inputs

**The original URL.** This is the request the user made. It is taken from
the first of these that is set:

1. the `orig` query parameter
2. the `X-Original-URL` header
3. the `X-Auth-Request-Redirect` header
4. the `X-Original-URI` header
5. the request path

A path-only value is completed with `X-Forwarded-Proto` (default `http`) and
`X-Original-Host` (or `Host`). The result is URL-decoded.

**Static resources.** If the path of the original URL matches the static
allowlist in `core/static_resources.py`, the answer is 200 with no headers.
The check uses the path before URL-decoding, without the query string. A
path with percent-encoding, `;` or a `.` or `..` segment never matches.
`/guacamole/api/` is not allowlisted, apart from `patches` and `languages`.
The allowlist is `/hub/static/` and `/static/` at the start of the path,
the exact paths `/favicon.ico`, `/hub/favicon.ico` and `/hub/logo`, and
Guacamole's own assets (`/guacamole/assets/`, `translations/`, `fonts/`,
`images/`, and `.js`, `.css` and the like outside `/guacamole/api/`). A
file extension elsewhere, such as `/user/<name>/files/x.json` or
JupyterLab's `/user/<name>/static/`, needs a token like any other path.

**The access token.** The first token found wins:

1. a `token` query parameter in the original URL (not for
   `/guacamole/tunnel` or `/guacamole/websocket-tunnel`)
2. for `/hub/login?next=…`: the `token` (and `project`) in `next`, if it
   points to `/hub` or `/user/` on the same host
3. `Authorization: Bearer <token>`
4. the `X-Auth-Token-Cookie` header, if the token verifies (the proxies
   set it from nginx's `$cookie_k8tre_auth_token`)
5. from the `Cookie` header: `k8tre-auth-token-<project>`, then
   `k8tre-auth-token`, each only if it verifies
6. the portal session: the project's token, then the global `token`
7. a `token` query parameter in the `Referer`

An expired token from steps 4–5 is kept as a refresh candidate. If no token
is found, the portal tries to refresh one with the refresh token for the
project, or the global one.

**The project.** It is taken from the first of these that is set:

1. the `project` query parameter of the original URL
2. the `k8tre-project` cookie
3. the `project` in `next` (see step 2 above)
4. the `X-Project-Cookie` header (set by the proxies from
   `$cookie_k8tre_project`)
5. `k8tre-project` in the `Cookie` header
6. the `project` query parameter of the `Referer`

### Outputs

| Status | When |
| --- | --- |
| 200 | static resource, or a valid token for a user with access to the project |
| 401 | no token and no refresh possible; the token is invalid and the refresh failed; or a `/hub` or `/user/` path has no project |
| 403 | the user is not a member of the project (`groups.identity.k8tre.io`) |

A 200 for an authenticated request carries these headers:

| Header | Value |
| --- | --- |
| `Remote-User`, `X-Auth-User` | the token's `preferred_username` |
| `X-Auth-Email` | `email` |
| `X-Auth-Groups` | `groups`, joined with `,` |
| `X-Auth-Project` | the project (may be empty) |
| `Authorization` | `Bearer <access token>` |
| `Cache-Control`, `Pragma`, `Vary` | `no-store, no-cache, must-revalidate, max-age=0`; `no-cache`; `Cookie, Authorization` |
| `X-Auth-Set-Cookie` | only after a refresh: a full `Set-Cookie` value for `k8tre-auth-token-<project>` (or `k8tre-auth-token`), `Max-Age=ACCESS_COOKIE_MAX_AGE`, `HttpOnly; SameSite=lax`, `Domain=.<K8TRE_EXTERNAL_DOMAIN>`, and `Secure` as for the other cookies |
| `X-Auth-Set-Refresh-Cookie` | only after a refresh that returned a new refresh token: the same for `k8tre-refresh-token[-<project>]`, `Max-Age=REFRESH_COOKIE_MAX_AGE` |

For `/hub` and `/user/` paths, three more headers let JupyterHub check that
the identity came from the portal:

| Header | Value |
| --- | --- |
| `X-Auth-Stamp` | the current Unix time in seconds |
| `X-Auth-Audience` | `jupyterhub` |
| `X-Auth-Signature` | hex HMAC-SHA256 with key `AUTH_SIG_SECRET` over `<user>\|<project>\|jupyterhub\|<stamp>` |

The portal reads `AUTH_SIG_TTL` but doesn't use it. JupyterHub's
authenticator in `k8tre/k8tre` (`apps/jupyterhub/base/config/authenticator.py`)
checks the signature, and rejects a stamp older than its own `AUTH_SIG_TTL`
(default 60 seconds).

## Login redirect: `GET /login?redirect=<url>`

The auth proxies send a user without a valid token here, with the URL they
asked for. After login the portal redirects there, if the host is
`<K8TRE_EXTERNAL_DOMAIN>` or a subdomain. The proxies build the URL from
nginx's `$scheme`, which is `http` behind the gateway, so an `http` URL is
changed to `https` unless `SESSION_HTTPS_ONLY` is `false`.

## Form posts from portal pages

`POST /shutdown-vdi` is authenticated by the session cookie, so it also
needs an `Origin` header (or, without one, a `Referer`) whose host is
`portal.<K8TRE_EXTERNAL_DOMAIN>`. Otherwise it returns 403. `SameSite=lax`
alone doesn't stop a post from another app on `*.<K8TRE_EXTERNAL_DOMAIN>`.

## Project apps

A project's apps come from its `projects.research.k8tre.io` CR, in
`spec.apps`. Each entry has `name`, `type` (`vdi` or `jupyterhub`), `url`
and `config`. An entry with `enabled: false` is skipped. JupyterHub's
spawn profiles come from `spec.profiles`.

What a user can launch depends on where the request comes from (see
[VDI detection](#vdi-detection)):

- outside a VDI, only apps of type `vdi`. `/launch/{project}/{app}` for
  any other app returns `non-vdi-warning.html`;
- inside a VDI, every app except the VDI itself (name or type `vdi` or
  `guacamole`). `/launch/{project}/{app}` for a VDI returns
  `vdi-warning.html`.

`/projects/{project}/apps` and `/api/projects/{project}/apps` list the
same apps.

Only members of the project (a `groups.identity.k8tre.io` that lists the
user in `members` and the project in `projects`) can list its apps, launch
them, or connect to its VDI (`/api/vdi/connect/{username}/{project}`).
Anyone else gets the answer for a project that doesn't exist: the error
page, 404 `{"error": "Project not found"}`, or 404 from `/launch` and
`/api/vdi/connect`.

## Internal API: `/internal/*`

For the JupyterHub hub. The caller sends its Kubernetes service account token
as `Authorization: Bearer <token>`. The portal checks the token with a
TokenReview and accepts only `system:serviceaccount:jupyterhub:hub`.

| Route | Returns |
| --- | --- |
| `GET /internal/projects` | `{"projects": [{"name": …}, …]}`: every `projects.research.k8tre.io` in `K8TRE_NAMESPACE` |
| `GET /internal/projects/{project}/profiles` | `{"profiles": […]}`: the project's `spec.profiles`. A `kubespawner_override.env` list is turned into a `{name: value}` map |
| `DELETE /internal/vdi/{username}/{project}` | `{"status": "deleted", "instance": "<username>-<project>"}`: deletes that `VDIInstance` in the project namespace. On a Kubernetes API error, `{"error": …}` with the API's status |

The error responses are:

- 401 when the header is missing or not `Bearer`, the token is not
  authenticated, or the TokenReview fails
- 403 for any other service account
- for `/projects`, the Kubernetes API's status on an API error, otherwise
  500
- for `/profiles`, 404 when the project can't be read

`POST /api/cleanup-session` has the same token check. It is for
JupyterHub's logout hook, which sends `X-Auth-User: <user>`. In
`k8tre/k8tre` (`apps/jupyterhub/base/config/hooks.py`) that hook doesn't
send the hub's token yet, so it needs the matching change there. The
portal revokes that user's stored Keycloak
tokens and drops their entry. It returns
`{"status": "cleaned", "user": "<user>"}`, or `{"status": "no_user"}` without
the header.

## VDI token routes

Called from inside VDI sessions. The callers are in the VDI image, not in
`k8tre/k8tre`. All
parameters are query parameters.

| Route | Returns |
| --- | --- |
| `POST /api/vdi/refresh-token?current_token=…&refresh_token=…&project=…&user=…` | `{"token", "refresh_token", "status": "refreshed", "expires_in"}` from Keycloak's refresh grant |
| `GET /api/refresh-token?current_token=…&project=…&user=…` | `{"token": <current_token>, "status": "valid"}`. It doesn't refresh |

`current_token` must be signed by Keycloak, for the portal's client, and
its `preferred_username` must be `user`. The POST route accepts an expired
token, the GET route doesn't. Otherwise both return 401
`{"error": "Token refresh failed"}`, or 403 `{"error": "Token user mismatch"}`
for another user's token. The POST route also returns that 401 when
Keycloak rejects the refresh token, and that 403 when the access token
Keycloak issues for `refresh_token` isn't `user`'s, so a caller can't
exchange someone else's refresh token.

The tokens are still in the query string of these routes and of
`/auth/sso` (SEC-08: the callers are in the VDI image). uvicorn's access
log drops every query string, so the portal doesn't log them.

## VDI detection

After a login (`/auth/callback`) or `/auth/sso`, the portal checks whether
the request came from one of the user's VDI pods, and if so limits the
session to that VDI's project. It compares the client address with the VDI
pod's IP.

The client address is the TCP peer. Only when the peer is the Cilium
gateway does the portal use the last `X-Forwarded-For` entry instead: the
gateway's Envoy (`use_remote_address: true`) appends the address it
received the request from, after any entries the client sent. The gateway
addresses are read from every `CiliumNode`: `spec.ingress.ipv4` and `ipv6`
(the address the gateway connects from on AKS) and the `spec.addresses`
entry of type `CiliumInternalIP` (on k3s with Cilium's external Envoy). The
node's `InternalIP` is not trusted. They are listed with the
portal's service account (`get` and `list` on `ciliumnodes.cilium.io`, 5 s
timeout) and cached for 60 seconds. If the list fails, no address is
trusted, so `X-Forwarded-For` is ignored and the client address is the
TCP peer; the list is tried again after 10 seconds. While that lasts, a
login from a VDI pod isn't recognised as one, and the portal logs
`ignoring X-Forwarded-For`. `X-Real-IP` is not used.

## Environment variables

| Variable | Default | Used for |
| --- | --- | --- |
| `JSON_SECRET_KEY` | **required** | Guacamole encrypted JSON auth key |
| `KEYCLOAK_CLIENT_ID` | **required** | OIDC client |
| `KEYCLOAK_CLIENT_SECRET` | **required** | OIDC client |
| `SESSION_SECRET` | **required** | signs the `k8tre-session` cookie |
| `AUTH_SIG_SECRET` | **required** | `X-Auth-Signature` key. JupyterHub's authenticator must use the same value |
| `K8TRE_EXTERNAL_DOMAIN` | `k8tre.internal` | service URLs `https://<service>.<domain>` and the cookie domain `.<domain>` |
| `K8TRE_ENV` | `dev` | passed to launched apps as `K8TRE_ENVIRONMENT` |
| `K8TRE_NAMESPACE` | `default` | namespace of the Project and Group CRs |
| `KEYCLOAK_INTERNAL_URL` | `http://keycloak.keycloak` | token, refresh, revocation and JWKS calls |
| `KEYCLOAK_EXTERNAL_URL` | `https://keycloak.<domain>` | browser-facing OIDC endpoints, and the issuer access tokens must have |
| `KEYCLOAK_REALM` | `k8tre-app` | realm in both URLs |
| `GUACAMOLE_HOST` | `https://guacamole.<domain>` | Guacamole token API |
| `AUTH_SIG_TTL` | `60` | read, not used |
| `ACCESS_COOKIE_MAX_AGE` | `12600` (3.5 h) | access-token cookies |
| `REFRESH_COOKIE_MAX_AGE` | `28800` (8 h) | refresh-token cookies |
| `SESSION_HTTPS_ONLY` | `true` | `false` leaves `Secure` off every cookie, for plain-HTTP development. Any other value keeps it |
| `K8TRE_PLATFORM` | `k3s` | read, not used |
| `K8TRE_BACKEND` | `https://portal.<domain>` | read, not used |
| `SSL_CERT_FILE`, `SSL_CERT_DIR` | the image's system CA bundle | the CAs trusted for outbound HTTPS (Keycloak, Guacamole, JWKS). Read by OpenSSL |

A `.env` file is loaded with `python-dotenv` if one is found in or above the
package directory. The image doesn't contain one.

The app also needs a Kubernetes config. It uses the in-cluster config, and
otherwise falls back to the kubeconfig (`KUBECONFIG`, or `~/.kube/config`).
If any of the five required variables or the Kubernetes config is missing,
`import portal.main` fails and the container exits. It also fails if
`SESSION_SECRET` or `AUTH_SIG_SECRET` is empty or one of their old defaults
(`dev-secret-key`, `change-me`). `tests/test_startup.py`
checks this.

## Cookies

All cookies are set with `Path=/`, `Domain=.<K8TRE_EXTERNAL_DOMAIN>` and
`Secure`, unless `SESSION_HTTPS_ONLY` is `false`.

| Cookie | Content | Flags | Set by |
| --- | --- | --- | --- |
| `k8tre-session` | the signed Starlette session (user, tokens, current project) | `SameSite=lax`, `Max-Age=172800` (2 days) | `SessionMiddleware`; deleted by `/logout` |
| `k8tre-project` | the current project name | `SameSite=lax`, readable by scripts, no `Max-Age` | `/auth/callback`, `/auth/sso`, `/launch/{project}/{app}` |
| `k8tre-auth-token-<project>` | the project's access token | `HttpOnly`, `SameSite=lax`, `Max-Age=ACCESS_COOKIE_MAX_AGE` | the same three routes, or `X-Auth-Set-Cookie` after a refresh |
| `k8tre-auth-token` | an access token with no project | as above | only `X-Auth-Set-Cookie`, after a refresh with no project |
| `k8tre-refresh-token[-<project>]` | the refresh token | `HttpOnly`, `SameSite=lax`, `Max-Age=REFRESH_COOKIE_MAX_AGE` | `/auth/callback`, `/auth/sso`, `/launch`, or `X-Auth-Set-Refresh-Cookie` |

`/launch/{project}/{app}` also deletes JupyterHub's `jupyterhub-hub-login`,
`jupyterhub-session-id` and `_xsrf` cookies, so JupyterHub authenticates
again for the new project.

For a JupyterHub app, `/launch/{project}/{app}` redirects to
`https://jupyter.<domain>/hub/login?project=<project>&auto=1`. The access
token is not in that URL (SEC-08): `/auth/validate` finds it in the
`k8tre-auth-token-<project>` cookie set by the same response.
