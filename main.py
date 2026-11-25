import os
import socket
import time

import httpx
import jwt
from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi import HTTPException as FastAPIHTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from kubernetes import client
from kubernetes.client.exceptions import ApiException
from starlette.middleware.sessions import SessionMiddleware

from app.clients.k8s import k8s_api
from app.config import NAMESPACE, build_service_url, get_session_domain, internal_base
from app.core.dependencies import require_user, verify_internal_token
from app.core.errors import custom_http_exception_handler
from app.core.guacamole import _build_connections_for_user, _get_guac_auth_token
from app.core.tokens import ensure_valid_token
from app.core.vdi import _list_vdi_instances, get_proj_namespace
from app.templating import templates
from app.routers import auth, forward_auth, projects


app = FastAPI()

# login sessions
# temp for http
app.add_middleware(
    SessionMiddleware,
    secret_key=os.environ.get("SESSION_SECRET", "dev-secret-key"),
    session_cookie="karectl-session",
    same_site="lax",
    https_only=False,
    max_age=86400 * 2,
    # refresh token token connected to domain -> every expired access token with a login redirect.
    domain=get_session_domain(),
)
# Will update once we confirm from the Azure App gateway integration using env
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        build_service_url("jupyter"),
        build_service_url("guacamole"),
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory="static"), name="static")

app.add_exception_handler(FastAPIHTTPException, custom_http_exception_handler)

app.include_router(auth.router)
app.include_router(forward_auth.router)
app.include_router(projects.router)


@app.get("/internal/projects", dependencies=[Depends(verify_internal_token)])
def get_projects_internal():
    """ List all project names for internal use
    """
    try:
        project_list = k8s_api.list_namespaced_custom_object(
            "research.karectl.io", "v1alpha1", NAMESPACE, "projects"
        )
        projects = [{"name": p["metadata"]["name"]} for p in project_list.get("items", [])]
        return {"projects": projects}
    except ApiException as e:
        print(f"K8s API error listing projects: {e}", flush=True)
        raise HTTPException(status_code=e.status, detail=f"Failed to list projects: {e.reason}")
    except Exception as e:
        print(f"Unexpected error listing projects: {e}", flush=True)
        raise HTTPException(status_code=500, detail="Failed to list projects")

@app.get("/internal/projects/{project}/profiles", dependencies=[Depends(verify_internal_token)])
def get_profiles_internal(project: str):
    """ To get all the profiles associated with a project
        It is mainly used for jupyterhub custom spawn
    """
    try:
        print(f"Fetching profiles for project: {project}", flush=True)
        project_cr = k8s_api.get_namespaced_custom_object(
            "research.karectl.io", "v1alpha1", NAMESPACE, "projects", project
        )
        resources = project_cr['spec'].get('resources', [])
        jupyter = next(
            (resource for resource in resources
             if resource.get('resource_type') == 'Jupyter'
             and resource.get('enabled', True)),
            None
        )
        profiles = jupyter.get('profiles', []) if jupyter else []
        for profile in profiles:
            override = profile.get('kubespawner_override') or {}
            env = override.get('env')
            if isinstance(env, list):
                override['env'] = {e['name']: e['value'] for e in env}
        print(f"Profiles for project '{project}': {profiles}", flush=True)
        return JSONResponse(content={"profiles": profiles})

    except Exception as e:
        print(f"Error fetching profiles for project '{project}': {e}", flush=True)
        return JSONResponse(
            {"error": f"Project not found: {e}"},
            status_code=404
        )


@app.get("/vdi/reconnect", response_class=HTMLResponse)
async def vdi_reconnect_helper(request: Request, project: str = Query(None)):
    """ Detects project and redirects to logout endpoint
    """
    return templates.TemplateResponse(
        request,
        "guacamole-redirect-helper.html",
        {"project": project}
    )


@app.get("/vdi/logout")
async def vdi_logout(request: Request, project: str = Query(None)):
    """ Process logout/disconnect
        - session valid: redirect to VDI status with auto-connect
        - session expired: redirect to keycloak login then auto-connect
    """
    user = request.session.get("user")
    username = user.get("preferred_username") if user else None

    # Get from session
    if not project:
        project = request.session.get("current_project")

    # Get user and project from session
    # Check token validity
    if username and project:
        valid_token = await ensure_valid_token(request, project=project)

        if valid_token:
            # Valid and redirection
            print(f"VDI logout: Session valid for {username}/{project}, redirecting to status page", flush=True)
            status_url = build_service_url("portal", f"/vdi/status/{username}/{project}?auto_connect=true")
            return RedirectResponse(status_url)

    # Expired/invalid session
    # Redirect to login with return path
    print(f"VDI logout: Session invalid or expired, redirecting to login", flush=True)

    if username and project:
        request.session["post_login_action"] = "vdi_connect"
        request.session["post_login_project"] = project

    login_url = build_service_url("portal", "/login")
    return RedirectResponse(login_url)


@app.get("/vdi/status/{username}/{project}", response_class=HTMLResponse)
async def vdi_status_page(username: str, project: str, request: Request, auto_connect: bool = Query(False), user=Depends(require_user)):
    """ VDI status page
    """
    current_user = user.get("preferred_username")
    if current_user != username:
        raise HTTPException(status_code=403, detail="Access denied")

    return templates.TemplateResponse(
        request,
        "vdi-status.html",
        {"username": username, "project": project, "auto_connect": auto_connect}
    )


@app.get("/api/vdi/status/{username}/{project}")
async def get_vdi_status(username: str, project: str, user=Depends(require_user)):
    """ Get VDI instance status for polling
    """
    current_user = user.get("preferred_username")
    if current_user != username:
        raise HTTPException(status_code=403, detail="Access denied")

    instance_name = f"{username}-{project}".lower()

    try:
        vdi_cr = k8s_api.get_namespaced_custom_object(
            group="karectl.io",
            version="v1alpha1",
            namespace=get_proj_namespace(project),
            plural="vdiinstances",
            name=instance_name
        )

        status = vdi_cr.get("status", {})
        phase = status.get("phase", "Unknown")
        has_password = bool(status.get("password"))

        # Check if RDP port
        is_ready = False
        if phase in ("Running", "Ready") and has_password:
            service_name = f"vdi-{username}-{project}"
            hostname = f"{service_name}.{get_proj_namespace(project)}.svc.cluster.local"

            service_ready = False
            try:
                v1 = client.CoreV1Api()
                endpoints = v1.read_namespaced_endpoints(
                    name=service_name,
                    namespace=get_proj_namespace(project)
                )
                if endpoints.subsets:
                    for subset in endpoints.subsets:
                        if subset.addresses:
                            service_ready = True
                            break
            except Exception as e:
                print(f"Error checking endpoint readiness: {e}", flush=True)

            if service_ready:
                try:
                    with socket.create_connection((hostname, 3389), timeout=2):
                        is_ready = True
                except Exception as probe_err:
                    print(f"TCP readiness probe failed: {probe_err}", flush=True)

        return {
            "phase": phase,
            "has_password": has_password,
            "is_ready": is_ready,
            "name": instance_name
        }
    except client.exceptions.ApiException as e:
        if e.status == 404:
            return JSONResponse({"error": "VDI instance not found"}, status_code=404)
        return JSONResponse({"error": f"Failed to get VDI status: {e.reason}"}, status_code=e.status)


@app.get("/api/vdi/connect/{username}/{project}")
async def connect_to_vdi(username: str, project: str, request: Request, user=Depends(require_user)):
    """ Generate Guacamole token and redirect to VDI
    """
    current_user = user.get("preferred_username")
    if current_user != username:
        raise HTTPException(status_code=403, detail="Access denied")

    # Build connections for this user
    all_connections = _build_connections_for_user(username)
    print(f"All connections for {username}: {list(all_connections.keys())}", flush=True)

    project_connections = {
        conn_id: conn_data
        for conn_id, conn_data in all_connections.items()
        if conn_id.startswith(f"{project}-")
    }
    print(f"Project connections for {project}: {list(project_connections.keys())}", flush=True)

    if not project_connections:
        raise HTTPException(status_code=404, detail=f"No VDI connection available for project {project}")

    # Generate auth token
    expiry_ms = int(time.time() * 1000) + 60_000
    data = {
        "username": username,
        "expires": expiry_ms,
        "connections": project_connections,
    }
    print(f"Guacamole token data: username={username}, connections={list(data['connections'].keys())}", flush=True)

    auth_token = await _get_guac_auth_token(data)
    guacamole_url = build_service_url("guacamole")
    redirect_url = f"{guacamole_url}/guacamole/?token={auth_token}"
    print(f"Redirecting to: {redirect_url}", flush=True)

    return RedirectResponse(redirect_url)


@app.delete("/internal/vdi/{username}/{project}")
def delete_vdi_instance(username: str = Path(...), project: str = Path(...)):
    """ Function to delete a vdi instance.
    """
    instance_name = f"{username}-{project}".lower()
    try:
        k8s_api.delete_namespaced_custom_object(
            group="karectl.io",
            version="v1alpha1",
            namespace=get_proj_namespace(project),
            plural="vdiinstances",
            name=instance_name,
            body=client.V1DeleteOptions()
        )
        return {"status": "deleted", "instance": instance_name}
    except client.exceptions.ApiException as e:
        return JSONResponse({"error": f"Failed to delete VDIInstance: {e.reason}"}, status_code=e.status)

@app.post("/shutdown-vdi")
async def shutdown_vdi(request: Request, user=Depends(require_user)):
    """ Shutdown a running VDI
    """
    form = await request.form()
    project = form.get("project")
    username = user["preferred_username"]
    delete_vdi_instance(username=username, project=project)
    return RedirectResponse("/vdi", status_code=302)

@app.get("/vdi", response_class=HTMLResponse)
def get_vdi_instances(request: Request, user=Depends(require_user)):
    """ Show user's VDI instances with shutdown option
    """
    username = user["preferred_username"]
    
    try:
        # Get all VDI instances for this user
        vdi_instances = []
        vdi_items = _list_vdi_instances()

        for vdi in vdi_items:
            spec = vdi.get("spec", {})
            status = vdi.get("status", {})
            metadata = vdi.get("metadata", {})
            
            if spec.get("user") == username:
                vdi_instances.append({
                    "name": metadata.get("name"),
                    "project": spec.get("project"),
                    "image": spec.get("image"),
                    "phase": status.get("phase", "Unknown"),
                    "created": metadata.get("creationTimestamp"),
                    "has_password": bool(status.get("password"))
                })
        
        return templates.TemplateResponse(
            request,
            "vdi.html",
            {"user": user, "vdi_instances": vdi_instances}
        )
        
    except Exception as e:
        return templates.TemplateResponse(
            request,
            "error.html",
            {"error": f"Failed to fetch VDI instances: {e}"}
        )

@app.post("/api/vdi/refresh-token")
async def vdi_refresh_token(
    current_token: str = Query(...),
    refresh_token: str = Query(...),
    project: str = Query(...),
    user: str = Query(...)
):
    """ Refresh token specifically for VDI environments
    """
    try:
        # Verify current token is from the expected user
        try:
            decoded = jwt.decode(current_token, options={"verify_signature": False})
            token_user = decoded.get('preferred_username')
            if token_user != user:
                raise HTTPException(status_code=403, detail="Token user mismatch")
        except:
            pass
        
        # Use refresh token to get new access token
        async with httpx.AsyncClient(verify=False) as client:
            response = await client.post(
                f"{internal_base}/protocol/openid-connect/token",
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                    "client_id": os.environ["KEYCLOAK_CLIENT_ID"],
                    "client_secret": os.environ["KEYCLOAK_CLIENT_SECRET"],
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"}
            )
        
        if response.status_code == 200:
            token_data = response.json()
            new_access_token = token_data["access_token"]
            new_refresh_token = token_data.get("refresh_token", refresh_token)
            
            return {
                "token": new_access_token,
                "refresh_token": new_refresh_token,
                "status": "refreshed",
                "expires_in": token_data.get("expires_in", 3600)
            }
        else:
            return JSONResponse({"error": "Token refresh failed"}, status_code=401)
            
    except Exception as e:
        print(f"VDI token refresh error: {e}", flush=True)
        return JSONResponse({"error": "Token refresh failed"}, status_code=401)

@app.get("/api/refresh-token")
async def refresh_token_api(
    current_token: str = Query(...),
    project: str = Query(...),
    user: str = Query(...)
):
    """ Refresh token for VDI users
    """
    try:
        decoded = jwt.decode(current_token, options={"verify_signature": False})
        exp = decoded.get('exp', 0)
        current_time = int(time.time())
        
        if exp - current_time > 300:  # Token valid for more than 5 minutes
            return {"token": current_token, "status": "valid"}
        
        return {"token": current_token, "status": "valid"}
        
    except Exception as e:
        return JSONResponse({"error": "Token refresh failed"}, status_code=401)

@app.get("/health")
async def health_check():
    """ Health end point if it is reachable.
    """
    return {"status": "healthy", "service": "karectl-portal"}
