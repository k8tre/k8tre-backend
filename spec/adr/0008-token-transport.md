# 0008. Keep tokens out of URLs and the VDI pod spec

- Status: accepted; step 2 done here, step 1 needs the matching
  `k8tre/k8tre` change, steps 3 to 5 wait for the VDI owners
- Date: 2026-12-03, updated 2026-12-08

## Context

The security report's SEC-08: access and refresh tokens travel in URL
query strings and in plain text in the `VDIInstance` spec. The portal
stopped printing them, but they still travel this way.

| Where | Token | Read by |
| --- | --- | --- |
| `/launch/{project}/{app}` redirects to `https://jupyter.<domain>/hub/login?token=…&project=…&auto=1` | Keycloak access token | `/auth/validate` (the `token` query parameter, or the one in `next=`); the JupyterHub authenticator |
| `/api/vdi/connect/…` redirects to `https://guacamole.<domain>/guacamole/?token=…` | Guacamole auth token | the Guacamole web app |
| `/launch` creates a `VDIInstance` with `spec.env` `K8TRE_TOKEN` and `K8TRE_REFRESH_TOKEN` | access and refresh token | the VDI controller, which puts them in the VDI pod's env; the portal reads the refresh token back from the pod (`get_vdi_refresh_token`) |
| VDI desktop shortcuts open `/auth/sso?token=…&project=…` | access token | `/auth/sso` |
| VDI sessions call `/api/vdi/refresh-token?current_token=…&refresh_token=…` and `/api/refresh-token?current_token=…` | access and refresh token | the portal |
| `/auth/validate` also takes a `token` from the `Referer` query | access token | the portal |

Where a token in a URL ends up:

- the auth proxies' nginx access log. Their `nginx.conf.template` sets no
  `access_log`, so nginx's default `combined` format logs the request
  line, query included. The official `nginx:1.25` image logs to
  `/var/log/nginx/access.log`, a link to stdout. Checked with that image:
  `GET /hub/login?token=…` appears in full in `docker logs`
- JupyterHub's log: the authenticator logs `Request URL:` with the query,
  and every header with `auth`, `user` or `remote` in its name
- browser history, and the `Referer` within the same origin

Where a token in the `VDIInstance` spec ends up: etcd, and anyone who can
`get` VDIInstances or Pods in the project namespace. The user owns these
tokens, but so can others with read access to the namespace.

**A related problem in the JupyterHub authenticator**
(`k8tre/k8tre` `apps/jupyterhub/base/config/authenticator.py`). Its Methods 2 and 3 take
a JWT from the `token` query parameter or the `Authorization` header and
decode it **without checking the signature**. They run when the signed
`X-Auth-*` headers are missing or invalid. Through the auth proxy those
headers are always valid, so the fallbacks aren't reached. But anything
that reaches JupyterHub's proxy (`proxy-public`) directly can log in as any
user and project with a forged token. On karectl's dev cluster, a k8tre
derivative (2026-12-04), the `proxy` NetworkPolicy has an ingress rule for
its `http` port with no `from`, so it admits any source;
`singleuser.networkPolicy` is off, and the VDI policy allows egress to the
whole `jupyterhub` namespace.
No forged request was sent to prove it end to end. The fix doesn't depend
on that test.

## Decision

Proposed, in steps that can ship separately. The owner of each step is
named.

1. **JupyterHub authenticator (`k8tre/k8tre`).** Remove Methods 2 and 3,
   so only the signed headers from the portal authenticate. Stop logging
   the request URL and the auth headers. This closes the forged-token
   login and doesn't need any other step. Done in karectl ("fix(jupyterhub):
   accept only the portal's signed headers at login", which also stops
   `pre_spawn_hook` logging header values); the same change goes to
   `k8tre/k8tre` with this backend.
2. **`/launch` (portal).** Stop putting `token=` in the JupyterHub URL. The
   same response already sets the `k8tre-auth-token-<project>` cookie
   (`HttpOnly`, `Secure`, `Domain=.<domain>`), which `/auth/validate`
   reads from the `Cookie` header, and `project=` stays in the URL. Check
   in a cluster first that the JupyterHub login still works. **Done** in
   "fix(launch): keep the access token out of the JupyterHub login URL",
   with a test that `/auth/validate` accepts the cookie on
   `/hub/login?project=…`.
3. **VDI tokens (portal, VDI controller and CRD owners, VDI image).** The
   portal writes the tokens to a Secret in the project namespace, owned by
   the `VDIInstance` so that it is deleted with it. The `VDIInstance`
   names the Secret instead of holding the values. The controller mounts
   it into the pod as a file or `secretKeyRef` env. The portal reads the
   refresh token from the Secret, not from the pod. Needs a CRD field and
   a controller change, so it is designed with their owners.
4. **VDI calls to the portal (VDI image, portal).** The refresh routes
   accept the tokens in a POST body, and `/auth/sso` accepts a POST, which
   the desktop shortcut sends from a local page. The query forms stay
   until the VDI images have moved, then are removed. The callers live in
   the VDI image, so its owners decide the timing.
5. **`/auth/validate` (portal).** Once steps 2 and 4 have shipped, drop the
   `token` query, `next=` and `Referer` sources.

Also done, so that tokens still in URLs don't reach the logs:

- "fix(logging): drop query strings from uvicorn's access log":
  the portal's access log has no query strings, so `/auth/sso?token=`
  and the refresh routes' tokens aren't logged
- the auth proxies log requests without the query string or Referer:
  both set an `access_log` format with `$uri` and no Referer. Done in
  karectl ("fix(auth-proxy): log requests without the query string or
  Referer"); the same change goes to `k8tre/k8tre` with this backend.
  nginx's error log still prints the request line when a request fails.

Steps 3 to 5 are not done. Step 3 needs a change to the VDI controller
and the `VDIInstance` CRD. In k8tre that is `cr8tor-operator`, deployed
from `k8tre/k8tre` `apps/cr8tor` (chart 0.1.0-beta.2), whose VDI pod
template sets every env entry from its `value`. Step 4 needs the VDI
image. Both are owned outside this repository and `k8tre/k8tre`.

Not changed: the Guacamole token in `/guacamole/?token=`. It is how
Guacamole's web app receives its own auth token, not a Keycloak token, and
it only gives access to that user's Guacamole session. Removing it needs a
change in Guacamole, so it is a known remaining risk.

Considered and not chosen: Keycloak token exchange, to give the VDI a
narrower token instead of the user's refresh token. It needs token
exchange enabled and configured in Keycloak, which is a bigger change than
moving the same tokens to a Secret.

## Consequences

- After steps 1 and 2, no Keycloak token appears in a URL on the JupyterHub
  path, and a forged token no longer logs anyone into JupyterHub.
- After steps 3 to 5, no Keycloak token is in a URL, a log line or a
  resource spec. The tokens are in Secrets and cookies only.
- The portal's service account needs `create`, `get` and `delete` on
  Secrets in the project namespaces (step 3).
- Steps 3 and 4 change the interface between the portal, the VDI
  controller and the VDI image, so they ship in a set order: portal and
  controller first, accepting both forms, then the image, then the old
  forms are removed.

Open questions for the VDI owners:

- Where does the VDI image use `K8TRE_TOKEN` and `K8TRE_REFRESH_TOKEN`
  (desktop shortcuts, a refresh script, anything else)?
- Does anything other than the VDI image call `/api/refresh-token`,
  `/api/vdi/refresh-token` or `/auth/sso`?
- Can the VDI controller mount a Secret named in the `VDIInstance` spec?

References:

- the security report's SEC-08
- [nginx `access_log`](https://nginx.org/en/docs/http/ngx_http_log_module.html#access_log)
- [z2jh network policies](https://z2jh.jupyter.org/en/stable/administrator/security.html)
- [Kubernetes Secrets](https://kubernetes.io/docs/concepts/configuration/secret/)
