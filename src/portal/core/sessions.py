"""Per-project tokens in the session and the refresh-token cookie."""

from fastapi import Request

from portal.config import REFRESH_COOKIE_MAX_AGE, get_session_domain


def get_project_tokens(request: Request):
    """ Get project-scoped tokens from session.
    """
    return request.session.get("project_tokens", {})


def get_project_refresh_tokens(request: Request):
    """ Get project-scoped refresh tokens from session.
    """
    return request.session.get("project_refresh_tokens", {})


def set_project_token(request: Request, project, token, refresh_token=None):
    """ Store tokens for a specific project in session.
        The access token lives in karectl-auth-token-<project> cookie
    """
    if refresh_token:
        if "project_refresh_tokens" not in request.session:
            request.session["project_refresh_tokens"] = {}
        request.session["project_refresh_tokens"][project] = refresh_token

    print(f"Stored tokens for project: {project}", flush=True)


def get_token_for_project(request: Request, project):
    """ Get access token for a specific project.
    """
    project_tokens = get_project_tokens(request)
    return project_tokens.get(project) or request.cookies.get(f"karectl-auth-token-{project}")


def clear_project_token(request: Request, project):
    """ Remove tokens for a specific project.
    """
    project_tokens = request.session.get("project_tokens", {})
    project_refresh_tokens = request.session.get("project_refresh_tokens", {})

    if project in project_tokens:
        del project_tokens[project]
    if project in project_refresh_tokens:
        del project_refresh_tokens[project]

    print(f"Cleared tokens for project: {project}", flush=True)


def set_refresh_cookie(response, refresh_token, project=None):
    """ Persist the refresh token in http only cookie as a fallback
    """
    if not refresh_token:
        print(
            "No refresh token to persist for "
            f"{'project ' + project if project else 'global session'}",
            flush=True,
        )
        return
    name = f"karectl-refresh-token-{project}" if project else "karectl-refresh-token"
    response.set_cookie(
        name,
        refresh_token,
        samesite="lax",
        secure=False,
        httponly=True,
        domain=get_session_domain(),
        max_age=REFRESH_COOKIE_MAX_AGE,
        path="/",
    )
