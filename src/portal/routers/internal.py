"""Internal API for JupyterHub (Kubernetes TokenReview protected)."""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from kubernetes.client.exceptions import ApiException

from portal.clients.k8s import k8s_api
from portal.config import NAMESPACE
from portal.core.dependencies import verify_internal_token


router = APIRouter()


@router.get("/internal/projects", dependencies=[Depends(verify_internal_token)])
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

@router.get("/internal/projects/{project}/profiles", dependencies=[Depends(verify_internal_token)])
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
