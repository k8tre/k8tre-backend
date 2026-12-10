"""Per-project tokens in the session and the refresh-token cookie."""

from fastapi import Request

from portal.config import REFRESH_COOKIE_MAX_AGE, SESSION_HTTPS_ONLY, get_session_domain


def get_project_tokens(request: Request):
    """Get project-scoped tokens from session."""
    return request.session.get("project_tokens", {})


def get_project_refresh_tokens(request: Request):
    """Get project-scoped refresh tokens from session."""
    return request.session.get("project_refresh_tokens", {})


def set_project_token(request: Request, project, token, refresh_token=None):
    """Store the project's refresh token in the session, if there is one.
    The access token isn't stored here: it lives in the
    k8tre-auth-token-<project> cookie.
    """
    if refresh_token:
        if "project_refresh_tokens" not in request.session:
            request.session["project_refresh_tokens"] = {}
        request.session["project_refresh_tokens"][project] = refresh_token
        print(f"Stored the refresh token for project: {project}", flush=True)
    else:
        print(f"No refresh token to store for project: {project}", flush=True)


def get_token_for_project(request: Request, project):
    """Get access token for a specific project."""
    project_tokens = get_project_tokens(request)
    return project_tokens.get(project) or request.cookies.get(f"k8tre-auth-token-{project}")


def clear_project_token(request: Request, project):
    """Remove tokens for a specific project."""
    project_tokens = request.session.get("project_tokens", {})
    project_refresh_tokens = request.session.get("project_refresh_tokens", {})

    if project in project_tokens:
        del project_tokens[project]
    if project in project_refresh_tokens:
        del project_refresh_tokens[project]

    print(f"Cleared tokens for project: {project}", flush=True)


def set_refresh_cookie(response, refresh_token, project=None):
    """Persist the refresh token in http only cookie as a fallback"""
    if not refresh_token:
        print(
            "No refresh token to persist for "
            f"{'project ' + project if project else 'global session'}",
            flush=True,
        )
        return
    name = f"k8tre-refresh-token-{project}" if project else "k8tre-refresh-token"
    response.set_cookie(
        name,
        refresh_token,
        samesite="lax",
        secure=SESSION_HTTPS_ONLY,
        httponly=True,
        domain=get_session_domain(),
        max_age=REFRESH_COOKIE_MAX_AGE,
        path="/",
    )
