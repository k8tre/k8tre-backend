"""Project/app catalogue pages and API, and app launch."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from kubernetes import client
from kubernetes.client.exceptions import ApiException

from portal.clients.k8s import k8s_api
from portal.config import (
    ACCESS_COOKIE_MAX_AGE,
    KARECTL_ENV,
    KARECTL_EXTERNAL_DOMAIN,
    NAMESPACE,
    SESSION_HTTPS_ONLY,
    build_service_url,
    get_session_domain,
)
from portal.core.access import _get_user_groups_and_projects
from portal.core.dependencies import require_user
from portal.core.sessions import get_project_refresh_tokens, set_project_token, set_refresh_cookie
from portal.core.tokens import ensure_valid_token
from portal.core.vdi import get_proj_namespace
from portal.templating import templates


router = APIRouter()


@router.get("/projects", response_class=HTMLResponse)
def get_projects(request: Request, user=Depends(require_user)):
    """To access all the projects from the CRDs"""
    # user's groups
    username = user["preferred_username"]

    # Checks for vdi context
    vdi_context = request.session.get("vdi_context", False)
    vdi_project = request.session.get("vdi_project")

    try:
        _, projects = _get_user_groups_and_projects(username)
    except Exception as e:
        print(f"Failed to resolve projects for {username}: {e}", flush=True)
        return templates.TemplateResponse(
            request, "error.html", {"error": "Failed to resolve projects"}
        )

    # Filter projects if in VDI context
    if vdi_context and vdi_project:
        projects = {vdi_project} if vdi_project in projects else set()
        print(f"VDI context detected, filtering to project: {vdi_project}", flush=True)

    project_objs = []
    for proj in projects:
        try:
            project = k8s_api.get_namespaced_custom_object(
                "research.karectl.io", "v1alpha1", NAMESPACE, "projects", proj
            )
            project_objs.append(
                {"name": proj, "description": project["spec"].get("description", "")}
            )
        except Exception:
            continue

    return templates.TemplateResponse(
        request, "projects.html", {"projects": project_objs, "vdi_context": vdi_context}
    )


@router.get("/projects/{project}/apps", response_class=HTMLResponse)
def get_apps(project: str, request: Request, user=Depends(require_user)):
    """To get all the applications supported for a specified project (Per project configurations)
    Eg: Asthma project supports Jupyerhuab and guacamole, but
        Diabetes project supports only Jupyterhub instance and not vdi
    """
    # Check if accessing from VDI context and access a different project
    vdi_context = request.session.get("vdi_context", False)
    vdi_project = request.session.get("vdi_project")
    if vdi_context and vdi_project and project != vdi_project:
        print(
            f"BLOCKED: User in VDI context (project: {vdi_project}) attempting to view apps for project: {project}",
            flush=True,
        )
        return templates.TemplateResponse(
            request,
            "project-restricted.html",
            {"vdi_project": vdi_project, "requested_project": project},
        )

    try:
        project_cr = k8s_api.get_namespaced_custom_object(
            "research.karectl.io", "v1alpha1", NAMESPACE, "projects", project
        )
        all_apps = project_cr["spec"].get("resources", [])
        # TODO: replace with portal_visible flag on resource spec
        apps = [
            a for a in all_apps if a.get("enabled", True) and a.get("resource_type") != "Jupyter"
        ]
        return templates.TemplateResponse(
            request, "apps.html", {"project": project, "apps": apps, "vdi_context": vdi_context}
        )

    except Exception as e:
        print(f"Failed to load project {project}: {e}", flush=True)
        return templates.TemplateResponse(request, "error.html", {"error": "Project not found"})


@router.get("/launch/{project}/{app}")
async def launch_app(project: str, app: str, request: Request, user=Depends(require_user)):
    """To launch an application from the portal service"""
    username = user["preferred_username"]
    email = user.get("email", "")
    print(f"Launching {app} for user {username} in project {project}", flush=True)

    # Prevent VDI from VDI
    vdi_context = request.session.get("vdi_context", False)
    vdi_project = request.session.get("vdi_project")
    if vdi_context and app in ["vdi", "guacamole"]:
        print(
            f"WARNING: User attempting to launch VDI from within VDI (project: {vdi_project})",
            flush=True,
        )
        return templates.TemplateResponse(request, "vdi-warning.html", {"project": vdi_project})

    # Prevent access to other projects
    if vdi_context and vdi_project and project != vdi_project:
        print(
            f"BLOCKED: User in VDI context (project: {vdi_project}) attempting to access different project: {project}",
            flush=True,
        )
        return templates.TemplateResponse(
            request,
            "project-restricted.html",
            {"vdi_project": vdi_project, "requested_project": project},
        )

    # Get or refresh project token
    valid_token = await ensure_valid_token(request, project=project)
    if not valid_token:
        print(f"No valid token available for project {project}, redirecting to login", flush=True)
        return RedirectResponse("/login")

    # Get project refresh token
    project_refresh_tokens = get_project_refresh_tokens(request)
    refresh_token = project_refresh_tokens.get(project) or request.session.get("refresh_token")
    set_project_token(request, project, valid_token, refresh_token)
    request.session["current_project"] = project
    request.session["user"] = user

    try:
        project_cr = k8s_api.get_namespaced_custom_object(
            "research.karectl.io", "v1alpha1", NAMESPACE, "projects", project
        )
        app_cfg = next(
            (a for a in project_cr["spec"].get("resources", []) if a["name"] == app), None
        )

        if not app_cfg:
            raise HTTPException(status_code=404, detail="App not found for this project")

        if not app_cfg.get("enabled", True):
            raise HTTPException(status_code=404, detail="App not found for this project")

        if app_cfg.get("resource_type") == "VDI":
            vdi_name = f"{username}-{project}"
            vdi_spec = {
                "apiVersion": "karectl.io/v1alpha1",
                "kind": "VDIInstance",
                "metadata": {"name": vdi_name, "namespace": get_proj_namespace(project)},
                "spec": {
                    "name": vdi_name,
                    "enabled": True,
                    "url": build_service_url("guacamole"),
                    "user": username,
                    "project": project,
                    "image": "ghcr.io/karectl/vdi-mate:v1.0.0-light",
                    "connection": "rdp",
                    "env": [
                        {"name": "KARECTL_TOKEN", "value": valid_token},
                        {"name": "KARECTL_REFRESH_TOKEN", "value": refresh_token},
                        {"name": "KARECTL_PROJECT", "value": project},
                        {"name": "KARECTL_USER", "value": username},
                        {"name": "KARECTL_BACKEND_URL", "value": build_service_url("portal")},
                        {
                            "name": "KARECTL_SESSION_ID",
                            "value": request.session.get("_session_id", ""),
                        },
                        {"name": "KARECTL_ENVIRONMENT", "value": KARECTL_ENV},
                        {"name": "KARECTL_DOMAIN", "value": KARECTL_EXTERNAL_DOMAIN},
                    ],
                },
            }

            crd_client = client.CustomObjectsApi()
            vdi_created = False
            try:
                crd_client.create_namespaced_custom_object(
                    group="karectl.io",
                    version="v1alpha1",
                    namespace=get_proj_namespace(project),
                    plural="vdiinstances",
                    body=vdi_spec,
                )
                vdi_created = True
                print(f"Created new VDI instance: {vdi_name}", flush=True)
            except ApiException as e:
                if e.status == 409:
                    print(f"VDI instance {vdi_name} already exists", flush=True)
                else:
                    raise

            # Redirect to status page - it will wait for VDI to be ready
            status_url = build_service_url("portal", f"/vdi/status/{username}/{project}")
            print(f"Redirecting to status page: {status_url}", flush=True)
            return RedirectResponse(status_url)

        # Gitea app handling
        # auto-authenticated via keycloak session
        if app_cfg.get("type") == "gitea":
            gitea_url = build_service_url("gitea", "/")
            print(f"Redirecting to Gitea for project {project}", flush=True)
            return RedirectResponse(gitea_url)

        # For Jupyter and other apps
        login_url = build_service_url("jupyter", "/hub/login")

        # Only the project goes in the URL. The token travels in the
        # karectl-auth-token-<project> cookie set below, which
        # /auth/validate reads, so it doesn't reach URL logs or history.
        separator = "&" if "?" in login_url else "?"
        final_url = f"{login_url}{separator}project={project}&auto=1"

        cookie_domain = get_session_domain()
        resp = RedirectResponse(final_url)

        # Set project context cookie
        resp.set_cookie(
            "karectl-project",
            project,
            samesite="lax",
            secure=SESSION_HTTPS_ONLY,
            httponly=False,
            domain=cookie_domain,
            path="/",
        )

        # Set project-scoped auth token
        resp.set_cookie(
            f"karectl-auth-token-{project}",
            valid_token,
            samesite="lax",
            secure=SESSION_HTTPS_ONLY,
            httponly=True,
            domain=cookie_domain,
            max_age=ACCESS_COOKIE_MAX_AGE,
            path="/",
        )

        # This is to avoid portal launch to fall back to the global refresh cookie.
        set_refresh_cookie(resp, refresh_token, project)

        # Clear JupyterHub session cookies to force re-authentication
        resp.delete_cookie("jupyterhub-hub-login", domain=cookie_domain, path="/hub/")
        resp.delete_cookie("jupyterhub-session-id", domain=cookie_domain, path="/")
        resp.delete_cookie("_xsrf", domain=cookie_domain, path="/")

        print(f"Redirecting for project {project} with scoped token", flush=True)
        return resp

    except Exception:
        import traceback

        traceback.print_exc()
        raise HTTPException(status_code=404, detail="Project/app not found")


@router.get("/api/projects")
def get_projects_json(request: Request, user=Depends(require_user)):
    """Get the list of projects from the CRD"""
    username = user["preferred_username"]
    vdi_context = request.session.get("vdi_context", False)
    vdi_project = request.session.get("vdi_project")
    try:
        _, projects = _get_user_groups_and_projects(username)
    except Exception as e:
        print(f"Failed to resolve projects for {username}: {e}", flush=True)
        return JSONResponse({"error": "Failed to resolve projects"}, status_code=500)

    # Filter projects if in VDI context
    if vdi_context and vdi_project:
        projects = {vdi_project} if vdi_project in projects else set()
        print(f"API: VDI context detected, filtering to project: {vdi_project}", flush=True)

    project_objs = []
    for proj in projects:
        try:
            project = k8s_api.get_namespaced_custom_object(
                "research.karectl.io", "v1alpha1", NAMESPACE, "projects", proj
            )
            project_objs.append(
                {"name": proj, "description": project["spec"].get("description", "")}
            )
        except Exception:
            continue

    return {"projects": project_objs, "vdi_context": vdi_context}


@router.get("/api/projects/{project}/apps")
def get_apps_json(project: str, request: Request, user=Depends(require_user)):
    """Get the list of all apps supported by a project"""
    vdi_context = request.session.get("vdi_context", False)
    vdi_project = request.session.get("vdi_project")

    if vdi_context and vdi_project and project != vdi_project:
        print(
            f"API BLOCKED: User in VDI context (project: {vdi_project}) attempting to access apps for project: {project}",
            flush=True,
        )
        return JSONResponse(
            {
                "error": f"Cannot access project '{project}' from within VDI session for project '{vdi_project}'"
            },
            status_code=403,
        )

    try:
        project_cr = k8s_api.get_namespaced_custom_object(
            "research.karectl.io", "v1alpha1", NAMESPACE, "projects", project
        )
        all_apps = project_cr["spec"].get("resources", [])
        apps = [a for a in all_apps if a.get("enabled", True)]
        return {"apps": apps, "vdi_context": vdi_context}
    except Exception as e:
        print(f"Failed to load project {project}: {e}", flush=True)
        return JSONResponse({"error": "Project not found"}, status_code=404)


@router.get("/api/groups", dependencies=[Depends(require_user)])
def get_all_groups():
    """Get all groups that we currently have from the CRD"""
    groups = []
    try:
        group_cr_list = k8s_api.list_namespaced_custom_object(
            "identity.karectl.io", "v1alpha1", NAMESPACE, "groups"
        )
        for group_cr in group_cr_list.get("items", []):
            groups.append(group_cr["metadata"]["name"])
    except Exception as e:
        print(f"Failed to fetch groups: {e}", flush=True)
        return JSONResponse({"error": "Failed to fetch groups"}, status_code=500)

    return {"groups": groups}
