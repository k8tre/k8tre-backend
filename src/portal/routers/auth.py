"""Portal login/logout (OIDC) and session cleanup."""

import time
from urllib.parse import parse_qs, urlparse

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from portal.clients.oauth import oauth
from portal.config import (
    ACCESS_COOKIE_MAX_AGE,
    SESSION_HTTPS_ONLY,
    build_service_url,
    get_session_domain,
    keycloak_internal_url,
    keycloak_realm,
)
from portal.core.dependencies import verify_internal_token
from portal.core.sessions import set_project_token, set_refresh_cookie
from portal.core.tls import SSL_CONTEXT
from portal.core.tokens import revoke_user_tokens
from portal.core.validation import _safe_internal_redirect, _safe_project_name
from portal.core.vdi import _is_request_vdi_pod
from portal.state import active_user_sessions
from portal.templating import templates


router = APIRouter()


def _without_query(url):
    """The URL for logging: its query string can carry a token."""
    return urlparse(url)._replace(query="", fragment="").geturl()


@router.get("/", response_class=HTMLResponse)
async def homepage(request: Request):
    """Main route for the homepage"""
    user = request.session.get("user")
    if not user:
        return templates.TemplateResponse(request, "login.html")

    username = user.get("preferred_username")
    return templates.TemplateResponse(request, "home.html", {"user": user, "username": username})


@router.options("/login")
async def login_options():
    """Login option to return it is valid on subsequent requests."""
    return Response(status_code=204)


@router.get("/login")
async def login(request: Request):
    """Main route to login with the portal service."""
    # Preserve where the user was headed
    post_login_redirect = _safe_internal_redirect(request.query_params.get("redirect"))

    request.session.clear()

    if post_login_redirect:
        request.session["post_login_redirect"] = post_login_redirect
        print(f"Stored post login redirect: {_without_query(post_login_redirect)}", flush=True)

    redirect_uri = build_service_url("portal", "/auth/callback")
    print(f"Login redirect URI: {redirect_uri}", flush=True)

    return await oauth.keycloak.authorize_redirect(request, redirect_uri)


@router.get("/auth/callback")
async def auth_callback(request: Request):
    """Call back function to retrieve the login details based on keycloak."""
    try:
        if "_state" in request.session:
            print("Found existing state", flush=True)

        token = await oauth.keycloak.authorize_access_token(request)
        access_token = token.get("access_token") if hasattr(token, "get") else token["access_token"]
        refresh_token = token.get("refresh_token")
        userinfo_url = (
            f"{keycloak_internal_url}/realms/{keycloak_realm}/protocol/openid-connect/userinfo"
        )

        async with httpx.AsyncClient(timeout=30.0, verify=SSL_CONTEXT) as client:
            response = await client.get(
                userinfo_url, headers={"Authorization": f"Bearer {access_token}"}
            )

        if response.status_code == 200:
            user = response.json()
            username = user.get("preferred_username", "unknown")
            print(f"User authenticated: {username}", flush=True)

            request.session["user"] = dict(user)
            request.session["token"] = access_token
            request.session["refresh_token"] = refresh_token
            request.session["session_created"] = int(time.time())

            # Check if request coming from VDI pod
            is_from_vdi, vdi_project = _is_request_vdi_pod(request, username)

            if is_from_vdi and vdi_project:
                # restrict to that project only
                request.session["vdi_context"] = True
                request.session["vdi_project"] = vdi_project
                print(f"User {username} logged in using VDI (project: {vdi_project})", flush=True)
            else:
                # full portal access
                request.session["vdi_context"] = False
                request.session.pop("vdi_project", None)
                print(f"User {username} logged in using host", flush=True)

            # Store session info for cleanup
            active_user_sessions[username] = {
                "token": access_token,
                "refresh_token": refresh_token,
                "session_id": request.session.get("_session_id", "unknown"),
            }

            # Post login action
            post_login_action = request.session.get("post_login_action")
            post_login_project = request.session.get("post_login_project")

            if post_login_action == "vdi_connect" and post_login_project:
                request.session.pop("post_login_action", None)
                request.session.pop("post_login_project", None)

                # Store token with project
                set_project_token(request, post_login_project, access_token, refresh_token)
                request.session["current_project"] = post_login_project
                print(f"Post-login VDI connect for {username}/{post_login_project}", flush=True)

                # Redirect with auto-connect
                resp = RedirectResponse(
                    f"/vdi/status/{username}/{post_login_project}?auto_connect=true"
                )
                set_refresh_cookie(resp, refresh_token)
                set_refresh_cookie(resp, refresh_token, post_login_project)
                return resp

            # Return user to their original destination when a login is required
            post_login_redirect = request.session.pop("post_login_redirect", None)
            if post_login_redirect:
                resp = RedirectResponse(post_login_redirect)

                # Re-mint the project-scoped auth-token cookie with the fresh token
                redirect_project = (
                    request.cookies.get("karectl-project")
                    or parse_qs(urlparse(post_login_redirect).query).get("project", [None])[0]
                )
                if redirect_project and _safe_project_name(redirect_project):
                    set_project_token(request, redirect_project, access_token, refresh_token)
                    cookie_domain = get_session_domain()
                    resp.set_cookie(
                        f"karectl-auth-token-{redirect_project}",
                        access_token,
                        samesite="lax",
                        secure=SESSION_HTTPS_ONLY,
                        httponly=True,
                        domain=cookie_domain,
                        max_age=ACCESS_COOKIE_MAX_AGE,
                        path="/",
                    )
                    set_refresh_cookie(resp, refresh_token, redirect_project)
                    resp.set_cookie(
                        "karectl-project",
                        redirect_project,
                        samesite="lax",
                        secure=SESSION_HTTPS_ONLY,
                        httponly=False,
                        domain=cookie_domain,
                        path="/",
                    )
                    request.session["current_project"] = redirect_project

                print(
                    "Post-login set to original destination: "
                    f"{_without_query(post_login_redirect)}",
                    flush=True,
                )
                set_refresh_cookie(resp, refresh_token)
                return resp

            resp = RedirectResponse("/")
            set_refresh_cookie(resp, refresh_token)
            return resp
        else:
            raise Exception(f"Userinfo request failed: {response.status_code} - {response.text}")

    except Exception as e:
        print(f"Auth callback error: {e}", flush=True)
        print(f"Error type: {type(e).__name__}", flush=True)
        print(f"Error details: {e!r}", flush=True)
        import traceback

        print(f"Traceback: {traceback.format_exc()}", flush=True)
        request.session.clear()
        return RedirectResponse("/")


@router.get("/logout")
async def logout(request: Request):
    """Route to call the logout"""
    user = request.session.get("user")
    username = user.get("preferred_username") if user else "unknown"
    token = request.session.get("token")
    refresh_token = request.session.get("refresh_token")

    request.session.clear()

    if username in active_user_sessions:
        del active_user_sessions[username]

    await revoke_user_tokens(username, token, refresh_token)
    response = RedirectResponse("/logged-out")
    response.delete_cookie("karectl-session")
    return response


@router.get("/logged-out", response_class=HTMLResponse)
async def logged_out(request: Request):
    """Simple logged out page that doesn't require authentication"""
    return templates.TemplateResponse(request, "logged_out.html")


@router.post("/api/cleanup-session", dependencies=[Depends(verify_internal_token)])
async def cleanup_session(request: Request):
    """Clean up backend session when JupyterHub logs out"""
    # Get user info from auth headers
    username = request.headers.get("X-Auth-User")

    if not username:
        return {"status": "no_user"}

    # Get stored tokens for this user
    user_session = active_user_sessions.get(username)
    if user_session:
        await revoke_user_tokens(
            username, user_session.get("token"), user_session.get("refresh_token")
        )

    active_user_sessions.pop(username, None)

    return {"status": "cleaned", "user": username}
