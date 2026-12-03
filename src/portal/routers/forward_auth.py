"""Forward-auth for nginx (/auth/validate), SSO links and /api/context."""

import urllib.parse

from fastapi import APIRouter, HTTPException, Header, Query, Request
from fastapi.responses import RedirectResponse, Response

from portal.clients.k8s import k8s_api
from portal.config import (
    ACCESS_COOKIE_MAX_AGE,
    NAMESPACE,
    REFRESH_COOKIE_MAX_AGE,
    SESSION_HTTPS_ONLY,
    build_service_url,
    get_session_domain,
)
from portal.core.access import _get_user_groups_and_projects, _user_has_project_access
from portal.core.sessions import get_token_for_project, set_project_token, set_refresh_cookie
from portal.core.signing import _sign
from portal.core.static_resources import is_static_resource
from portal.core.tokens import TokenExpiredError, refresh_access_token, verify_token
from portal.core.validation import _safe_project_name
from portal.core.vdi import _is_request_vdi_pod, get_vdi_refresh_token


router = APIRouter()


@router.get("/api/context")
def api_context(authorisation=Header(None, alias="Authorization"), user=Query(None)):
    """API call to get the current context information based on keycloak
    (Include user, project and groups)
    """
    claims = verify_token(authorisation)
    username = claims.get("preferred_username")
    if user and user != username:
        raise HTTPException(status_code=403, detail="User mismatch")

    try:
        groups, project_names = _get_user_groups_and_projects(username)
    except Exception as e:
        print(f"Failed to resolve groups for {username}: {e}", flush=True)
        raise HTTPException(status_code=503, detail="Failed to resolve groups")
    projects = {}
    for proj in project_names:
        try:
            proj_cr = k8s_api.get_namespaced_custom_object(
                "research.karectl.io", "v1alpha1", NAMESPACE, "projects", proj
            )
            projects[proj] = {
                "name": proj,
                "description": proj_cr["spec"].get("description", ""),
                "apps": proj_cr["spec"].get("resources", []),
            }
        except Exception:
            continue

    return {"user": username, "groups": groups, "projects": list(projects.values())}


@router.get("/auth/validate")
async def auth_validate(request: Request):
    """Function to validate each subsequent requests from application against keycloak or
    login information.

    This is the main important function which decides the overall flow and control on how each application
    behaves and works with portal service.
    """
    o_param = request.query_params.get("orig")

    # Figure out original URL (from ingress-safe headers)
    orig = o_param or (
        request.headers.get("x-original-url")
        or request.headers.get("x-auth-request-redirect")
        or request.headers.get("x-original-uri")
        or request.url.path
    )
    scheme = request.headers.get("x-forwarded-proto", "http")
    host = request.headers.get("x-original-host") or request.headers.get("host", "")

    original = f"{scheme}://{host}{orig}" if orig.startswith("/") else orig
    # Before unquoting, which would turn an encoded "?" into a query string.
    is_static = is_static_resource(original)
    original = urllib.parse.unquote(original)

    p = urllib.parse.urlparse(original)
    q = urllib.parse.parse_qs(p.query)
    path = p.path

    print(f"Auth/validate original: {original}", flush=True)

    # Special handling for Guacamole tunnel endpoints
    # These use Guacamole's auth token in query params, not JWT
    is_tunnel_endpoint = path.startswith("/guacamole/tunnel") or path.startswith(
        "/guacamole/websocket-tunnel"
    )
    if is_tunnel_endpoint:
        print(f"Tunnel endpoint detected: {path}", flush=True)
        print(
            f"  Headers: x-auth-token-cookie={request.headers.get('x-auth-token-cookie', 'NOT PRESENT')}",
            flush=True,
        )
        print(f"  Cookie header: {request.headers.get('cookie', 'NOT PRESENT')[:100]}", flush=True)
        print(f"  Authorization: {request.headers.get('authorization', 'NOT PRESENT')}", flush=True)

    # Allowlisted static
    if is_static:
        return Response(status_code=200)

    # We'll get JWT from cookies/headers instead for proper authentication
    if is_tunnel_endpoint:
        token = None
    else:
        token = q.get("token", [None])[0]

    # Used for a refresh attempt if no valid token found.
    expired_candidate = None
    refreshed_token = None

    project = q.get("project", [None])[0]
    if not project:
        project = request.cookies.get("karectl-project", "")

    if not token and path.startswith("/hub/login") and "next" in q:
        np = urllib.parse.urlparse(q["next"][0])
        same_host_or_path = (not np.netloc) or (np.netloc == p.netloc)
        if same_host_or_path and np.path.startswith(("/hub", "/user/")):
            nq = urllib.parse.parse_qs(np.query)
            token = token or (nq.get("token") or [None])[0]
            project = project or (nq.get("project") or [""])[0]
            print("Using token from next= param", flush=True)

    # If not available, try from Authorization header for every path
    if not token:
        ah = request.headers.get("authorization", "")
        if ah.startswith("Bearer "):
            token = ah.split(" ", 1)[1]
            print("Using token from Authorization header", flush=True)

    if not token:
        auth_token_header = request.headers.get("x-auth-token-cookie")
        if auth_token_header:
            try:
                # Verify the cookie token is valid
                claims = verify_token(f"Bearer {auth_token_header}")
                username = claims.get("preferred_username")
                if username:
                    token = auth_token_header
                    print(f"Using auth token from nginx header for user: {username}", flush=True)
            except TokenExpiredError:
                expired_candidate = expired_candidate or auth_token_header
                print("Expired auth token from nginx header", flush=True)
            except HTTPException as e:
                print(f"Auth token header verification failed: {e.detail}", flush=True)
            except Exception as e:
                print(f"Auth token header verification failed: {e}", flush=True)

    # Project from nginx-forwarded project cookie header
    if not project:
        project_header = request.headers.get("x-project-cookie")
        if project_header:
            project = project_header
            print(f"Using project from nginx header: {project}", flush=True)

    if not token or not project:
        cookie_header = request.headers.get("cookie", "")
        if cookie_header:
            # Parse cookies manually
            cookies = {}
            for cookie_pair in cookie_header.split(";"):
                cookie_pair = cookie_pair.strip()
                if "=" in cookie_pair:
                    key, value = cookie_pair.split("=", 1)
                    cookies[key.strip()] = value.strip()

            # Get project if possible
            if not project and "karectl-project" in cookies:
                project = cookies["karectl-project"]
                print(f"Found project from cookie: {project}", flush=True)

            # Get project-specific auth token
            if not token and project:
                project_token_cookie = f"karectl-auth-token-{project}"
                if project_token_cookie in cookies:
                    auth_cookie = cookies[project_token_cookie]
                    try:
                        claims = verify_token(f"Bearer {auth_cookie}")
                        username = claims.get("preferred_username")
                        if username:
                            token = auth_cookie
                            print(
                                f"Using project-specific token for {username} in project {project}",
                                flush=True,
                            )
                    except TokenExpiredError:
                        expired_candidate = expired_candidate or auth_cookie
                        print(
                            f"Expired project token for {project}, keep as refresh candidate",
                            flush=True,
                        )
                    except HTTPException as e:
                        print(
                            f"Project-specific cookie auth token verification failed: {e.detail}",
                            flush=True,
                        )
                    except Exception as e:
                        print(
                            f"Project-specific cookie auth token verification failed: {e}",
                            flush=True,
                        )

            # Fallback to global auth token
            if not token and "karectl-auth-token" in cookies:
                auth_cookie = cookies["karectl-auth-token"]
                try:
                    claims = verify_token(f"Bearer {auth_cookie}")
                    username = claims.get("preferred_username")
                    if username:
                        token = auth_cookie
                        print(f"Using global token for {username} (backward compat)", flush=True)
                except TokenExpiredError:
                    expired_candidate = expired_candidate or auth_cookie
                    print("Expired global cookie token, keep as refresh candidate", flush=True)
                except HTTPException as e:
                    print(f"Cookie auth token verification failed: {e.detail}", flush=True)
                except Exception as e:
                    print(f"Cookie auth token verification failed: {e}", flush=True)

    # If not available, try from server side session via cookie
    if not token:
        if project:
            token = get_token_for_project(request, project)
            if token:
                print(f"Using session project-specific token for project {project}", flush=True)

        # Fallback to global session token
        if not token:
            token = request.session.get("token")
            if token:
                print("Using global session token (backward compat)", flush=True)

    if not token:
        referer = request.headers.get("referer", "")
        if referer:
            try:
                parsed_referer = urllib.parse.urlparse(referer)
                referer_query = urllib.parse.parse_qs(parsed_referer.query)
                token = referer_query.get("token", [None])[0]

                # Also get project from referer if not already set
                if not project:
                    project = referer_query.get("project", [None])[0]
            except Exception as e:
                print(f"Failed to parse referer: {e}", flush=True)

    # No valid token and keep an expired one so the refresh
    # path can attempt a renewal instead of forcing re-login.
    if not token and expired_candidate:
        token = expired_candidate
        print("No valid token found, using current token for refresh attempt", flush=True)

    if not token:
        print("No access token found, attempting refresh before 401...", flush=True)
        new_token = await refresh_access_token(request, project=project or None)
        if new_token:
            token = new_token
            refreshed_token = new_token

    if (path.startswith("/hub") or path.startswith("/user/")) and not token:
        print("Hub path without query token -> 401", flush=True)
        return Response(status_code=401)

    if not token:
        print("No token found -> 401", flush=True)
        return Response(status_code=401)

    # Verify JWT - if verification fails, try a silent token refresh before giving up
    try:
        claims = verify_token(f"Bearer {token}")
    except HTTPException:
        print("Token verification failed in auth/validate, attempting refresh...", flush=True)
        new_token = await refresh_access_token(request, project=project or None)
        if not new_token:
            print("Refresh failed -> 401", flush=True)
            return Response(status_code=401)
        token = new_token
        refreshed_token = new_token
        try:
            claims = verify_token(f"Bearer {token}")
        except HTTPException:
            print("Refreshed token also invalid -> 401", flush=True)
            return Response(status_code=401)

    username = claims.get("preferred_username", "")

    if (path.startswith("/hub") or path.startswith("/user/")) and not project:
        print("Hub path missing ?project= -> 401", flush=True)
        return Response(status_code=401)

    # Authorization check: Verify user has access to the requested project
    if project:
        if not _user_has_project_access(username, project):
            print(
                f"AUTHORISATION DENIED: User {username} attempted to access"
                f" project {project} without permission",
                flush=True,
            )
            return Response(status_code=403)

    # Creating all the headers that we needed for nginx annotations and authentication.
    headers = {
        "Remote-User": claims.get("preferred_username", ""),
        "X-Auth-User": claims.get("preferred_username", ""),
        "X-Auth-Email": claims.get("email", ""),
        "X-Auth-Groups": ",".join(claims.get("groups", []) or []),
        "X-Auth-Project": project,
        "Authorization": f"Bearer {token}",
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Pragma": "no-cache",
        "Vary": "Cookie, Authorization",
    }

    if refreshed_token:
        secure = "; Secure" if SESSION_HTTPS_ONLY else ""
        cookie_name = f"karectl-auth-token-{project}" if project else "karectl-auth-token"
        headers["X-Auth-Set-Cookie"] = (
            f"{cookie_name}={refreshed_token}; Domain={get_session_domain()}; "
            f"Path=/; Max-Age={ACCESS_COOKIE_MAX_AGE}; HttpOnly; SameSite=lax{secure}"
        )

        new_refresh = getattr(request.state, "new_refresh_token", None)
        if new_refresh:
            refresh_cookie_name = (
                f"karectl-refresh-token-{project}" if project else "karectl-refresh-token"
            )
            headers["X-Auth-Set-Refresh-Cookie"] = (
                f"{refresh_cookie_name}={new_refresh}; Domain={get_session_domain()}; "
                f"Path=/; Max-Age={REFRESH_COOKIE_MAX_AGE}; HttpOnly; SameSite=lax{secure}"
            )

    if path.startswith("/hub") or path.startswith("/user/"):
        stamp, sig, aud = _sign(headers["X-Auth-User"], headers["X-Auth-Project"], "jupyterhub")
        headers["X-Auth-Stamp"] = stamp
        headers["X-Auth-Signature"] = sig
        headers["X-Auth-Audience"] = aud

    return Response(status_code=200, headers=headers)


@router.get("/auth/sso")
async def sso_redirect(
    request: Request,
    token: str = Query(...),
    project: str = Query(...),
    app: str = Query(default="jupyter"),
):
    """SSO endpoint for VDI desktop shortcuts - authenticates with JWT token and sets cookies"""
    if not _safe_project_name(project):
        raise HTTPException(status_code=400, detail="Invalid project")
    try:
        claims = verify_token(f"Bearer {token}")
    except Exception as e:
        print(
            f"SSO token invalid/expired for project {project} ({e}); redirecting to login",
            flush=True,
        )
        if app == "guacamole":
            dest = build_service_url("guacamole", "/guacamole/")
        elif app == "jupyter":
            dest = build_service_url("jupyter", "/hub")
        else:
            dest = build_service_url("portal", "/")
        resp = RedirectResponse(
            f"{build_service_url('portal', '/login')}?redirect={urllib.parse.quote(dest, safe='')}"
        )
        # Preserve project so the post login cookie can establish the
        # project-scoped auth-token cookie.
        resp.set_cookie(
            "karectl-project",
            project,
            samesite="lax",
            secure=SESSION_HTTPS_ONLY,
            httponly=False,
            domain=get_session_domain(),
            path="/",
        )
        return resp

    username = claims.get("preferred_username")

    print(f"SSO authentication for user: {username}, project: {project}, app: {app}", flush=True)

    # Verify user access
    if not _user_has_project_access(username, project):
        print(
            f"AUTHORISATION DENIED: User {username} attempted SSO to project {project} without permission",
            flush=True,
        )
        raise HTTPException(status_code=403, detail=f"Access denied to project {project}")

    # The SSO link carries an access token. Reuse the session's global refresh token when there is one
    refresh_token = request.session.get("refresh_token") or get_vdi_refresh_token(username, project)
    if not refresh_token:
        print(
            f"WARNING: no refresh token for {username}/{project}; "
            "session will hard expire at access token expiry",
            flush=True,
        )
    set_project_token(request, project, token, refresh_token)
    is_from_vdi, detected_project = _is_request_vdi_pod(request, username)

    if is_from_vdi and detected_project:
        # Restrict to that project only
        request.session["vdi_context"] = True
        request.session["vdi_project"] = detected_project
        print(
            f"SSO: User {username} accessing from inside VDI (project: {detected_project})",
            flush=True,
        )
    else:
        # Portal access
        request.session["vdi_context"] = False
        request.session.pop("vdi_project", None)
        print(f"SSO: User {username} accessing from host", flush=True)

    # Build redirect URL based on app
    if app == "jupyter":
        redirect_url = build_service_url("jupyter", "/hub")
    elif app == "guacamole":
        redirect_url = build_service_url("guacamole", "/guacamole/")
    else:
        redirect_url = build_service_url("portal", "/")

    response = RedirectResponse(redirect_url)
    cookie_domain = get_session_domain()

    # Set project cookie
    response.set_cookie(
        "karectl-project",
        project,
        samesite="lax",
        secure=SESSION_HTTPS_ONLY,
        httponly=False,
        domain=cookie_domain,
        path="/",
    )

    # Set project-scoped auth token
    response.set_cookie(
        f"karectl-auth-token-{project}",
        token,
        samesite="lax",
        secure=SESSION_HTTPS_ONLY,
        httponly=True,
        domain=cookie_domain,
        max_age=ACCESS_COOKIE_MAX_AGE,
        path="/",
    )

    # Refresh token
    set_refresh_cookie(response, refresh_token, project)

    print(
        f"SSO cookies set for {username} project {project}, redirecting to {redirect_url}",
        flush=True,
    )
    return response
