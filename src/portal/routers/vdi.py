"""VDI lifecycle: status, connect, shutdown and delete."""

import socket
import time

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from kubernetes import client

from portal.clients.k8s import k8s_api
from portal.config import build_service_url
from portal.core.access import _user_has_project_access
from portal.core.dependencies import require_same_origin, require_user, verify_internal_token
from portal.core.guacamole import _build_connections_for_user, _get_guac_auth_token
from portal.core.tokens import ensure_valid_token
from portal.core.validation import _safe_project_name
from portal.core.vdi import _list_vdi_instances, get_proj_namespace
from portal.templating import templates


router = APIRouter()


@router.get("/vdi/reconnect", response_class=HTMLResponse)
async def vdi_reconnect_helper(request: Request, project: str = Query(None)):
    """Detects project and redirects to logout endpoint"""
    return templates.TemplateResponse(
        request, "guacamole-redirect-helper.html", {"project": project}
    )


@router.get("/vdi/logout")
async def vdi_logout(request: Request, project: str = Query(None)):
    """Process logout/disconnect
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
            print(
                f"VDI logout: Session valid for {username}/{project}, redirecting to status page",
                flush=True,
            )
            status_url = build_service_url(
                "portal", f"/vdi/status/{username}/{project}?auto_connect=true"
            )
            return RedirectResponse(status_url)

    # Expired/invalid session
    # Redirect to login with return path
    print("VDI logout: Session invalid or expired, redirecting to login", flush=True)

    if username and project:
        request.session["post_login_action"] = "vdi_connect"
        request.session["post_login_project"] = project

    login_url = build_service_url("portal", "/login")
    return RedirectResponse(login_url)


@router.get("/vdi/status/{username}/{project}", response_class=HTMLResponse)
async def vdi_status_page(
    username: str,
    project: str,
    request: Request,
    auto_connect: bool = Query(False),
    user=Depends(require_user),
):
    """VDI status page"""
    current_user = user.get("preferred_username")
    if current_user != username:
        raise HTTPException(status_code=403, detail="Access denied")

    return templates.TemplateResponse(
        request,
        "vdi-status.html",
        {"username": username, "project": project, "auto_connect": auto_connect},
    )


@router.get("/api/vdi/status/{username}/{project}")
async def get_vdi_status(username: str, project: str, user=Depends(require_user)):
    """Get VDI instance status for polling"""
    current_user = user.get("preferred_username")
    if current_user != username:
        raise HTTPException(status_code=403, detail="Access denied")

    instance_name = f"{username}-{project}".lower()

    try:
        vdi_cr = k8s_api.get_namespaced_custom_object(
            group="k8tre.io",
            version="v1alpha1",
            namespace=get_proj_namespace(project),
            plural="vdiinstances",
            name=instance_name,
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
                    name=service_name, namespace=get_proj_namespace(project)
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
            "name": instance_name,
        }
    except client.exceptions.ApiException as e:
        if e.status == 404:
            return JSONResponse({"error": "VDI instance not found"}, status_code=404)
        return JSONResponse(
            {"error": f"Failed to get VDI status: {e.reason}"}, status_code=e.status
        )


@router.get("/api/vdi/connect/{username}/{project}")
async def connect_to_vdi(username: str, project: str, request: Request, user=Depends(require_user)):
    """Generate Guacamole token and redirect to VDI"""
    current_user = user.get("preferred_username")
    if current_user != username:
        raise HTTPException(status_code=403, detail="Access denied")
    if not _user_has_project_access(username, project):
        raise HTTPException(
            status_code=404, detail=f"No VDI connection available for project {project}"
        )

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
        raise HTTPException(
            status_code=404, detail=f"No VDI connection available for project {project}"
        )

    # Generate auth token
    expiry_ms = int(time.time() * 1000) + 60_000
    data = {
        "username": username,
        "expires": expiry_ms,
        "connections": project_connections,
    }
    print(
        f"Guacamole token data: username={username}, connections={list(data['connections'].keys())}",
        flush=True,
    )

    auth_token = await _get_guac_auth_token(data)
    guacamole_url = build_service_url("guacamole")
    redirect_url = f"{guacamole_url}/guacamole/?token={auth_token}"
    print(f"Redirecting to: {guacamole_url}/guacamole/", flush=True)

    return RedirectResponse(redirect_url)


@router.delete("/internal/vdi/{username}/{project}", dependencies=[Depends(verify_internal_token)])
def delete_vdi_instance(username: str = Path(...), project: str = Path(...)):
    """Function to delete a vdi instance."""
    instance_name = f"{username}-{project}".lower()
    try:
        k8s_api.delete_namespaced_custom_object(
            group="k8tre.io",
            version="v1alpha1",
            namespace=get_proj_namespace(project),
            plural="vdiinstances",
            name=instance_name,
            body=client.V1DeleteOptions(),
        )
        return {"status": "deleted", "instance": instance_name}
    except client.exceptions.ApiException as e:
        return JSONResponse(
            {"error": f"Failed to delete VDIInstance: {e.reason}"}, status_code=e.status
        )


@router.post("/shutdown-vdi", dependencies=[Depends(require_same_origin)])
async def shutdown_vdi(request: Request, user=Depends(require_user)):
    """Shutdown a running VDI"""
    form = await request.form()
    project = form.get("project")
    if not _safe_project_name(project):
        raise HTTPException(status_code=400, detail="Invalid project")
    username = user["preferred_username"]
    result = delete_vdi_instance(username=username, project=project)
    # A 404 means it is already gone.
    if isinstance(result, JSONResponse) and result.status_code != 404:
        return templates.TemplateResponse(
            request,
            "error.html",
            {"error": "Failed to shut down the VDI"},
            status_code=result.status_code,
        )
    return RedirectResponse("/vdi", status_code=302)


@router.get("/vdi", response_class=HTMLResponse)
def get_vdi_instances(request: Request, user=Depends(require_user)):
    """Show user's VDI instances with shutdown option"""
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
                vdi_instances.append(
                    {
                        "name": metadata.get("name"),
                        "project": spec.get("project"),
                        "image": spec.get("image"),
                        "phase": status.get("phase", "Unknown"),
                        "created": metadata.get("creationTimestamp"),
                        "has_password": bool(status.get("password")),
                    }
                )

        return templates.TemplateResponse(
            request, "vdi.html", {"user": user, "vdi_instances": vdi_instances}
        )

    except Exception as e:
        print(f"Failed to fetch VDI instances for {username}: {e}", flush=True)
        return templates.TemplateResponse(
            request, "error.html", {"error": "Failed to fetch VDI instances"}
        )
