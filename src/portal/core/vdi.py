"""VDIInstance lookups, VDI pod detection and project namespaces."""

from fastapi import Request
from kubernetes import client

from portal.clients.k8s import k8s_api
from portal.config import NAMESPACE


def get_proj_namespace(project_name):
    """ Get the namespace for the project"""
    return f"project-{project_name}"


def _list_vdi_instances():
    """ List all VDI instances from all project namespaces.
    """
    all_items = []
    try:
        projects = k8s_api.list_namespaced_custom_object(
            "research.karectl.io", "v1alpha1", NAMESPACE, "projects"
        )
        for proj in projects.get("items", []):
            proj_name = proj["metadata"]["name"]
            ns = get_proj_namespace(proj_name)
            try:
                crd = k8s_api.list_namespaced_custom_object(
                    group="karectl.io", version="v1alpha1",
                    namespace=ns, plural="vdiinstances"
                )
                all_items.extend(crd.get("items", []))
            except Exception as e:
                print(
                    f"Error listing VDI instances in namespace '{ns}' for project '{proj_name}': {e}",
                    flush=True,
                )
                continue
    except Exception as e:
        print(f"Error listing VDI instances across namespaces: {e}", flush=True)
    return all_items


def _is_user_vdi(username, project):
    """ Check if user has a VDI instance running for the project
    """
    try:
        vdi_name = f"{username}-{project}".lower()
        vdi_cr = k8s_api.get_namespaced_custom_object(
            group="karectl.io",
            version="v1alpha1",
            namespace=get_proj_namespace(project),
            plural="vdiinstances",
            name=vdi_name
        )

        status = vdi_cr.get("status", {})
        phase = status.get("phase", "Unknown")
        if phase in ("Running", "Ready"):
            print(f"VDI context detected: {username}/{project} (phase: {phase})", flush=True)
            return True
        else:
            print(f"VDI exists but not running: {username}/{project} (phase: {phase})", flush=True)
            return False

    except Exception as e:
        print(f"No running VDI found for {username}/{project}: {e}", flush=True)
        return False

def _get_client_ip(request: Request):
    """ Get client IP from request headers.
    """
    # Check X-Forwarded-For
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()

    # Check X-Real-IP
    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        return real_ip

    # Check request
    if request.client:
        return request.client.host

    return "unknown"

def _is_request_vdi_pod(request: Request, username: str):
    """ Detect if the request is coming from a VDI pod.
    """
    client_ip = _get_client_ip(request)
    try:
        # Get all VDI instances for this user
        all_vdis = _list_vdi_instances()
        v1 = client.CoreV1Api()
        for vdi in all_vdis:
            spec = vdi.get("spec", {})
            status = vdi.get("status", {})
            vdi_user = spec.get("user")
            vdi_project = spec.get("project")
            phase = status.get("phase", "Unknown")

            # Check running VDIs
            if vdi_user != username or phase not in ("Running", "Ready"):
                continue

            # Get the pod IP for this VDI
            try:
                pod_name = f"vdi-{username}-{vdi_project}".lower()
                pod = v1.read_namespaced_pod(name=pod_name, namespace=get_proj_namespace(vdi_project))
                pod_ip = pod.status.pod_ip
                if pod_ip and client_ip == pod_ip:
                    print(f"Request from inside VDI pod: {pod_name} (IP: {pod_ip})", flush=True)
                    return True, vdi_project

            except Exception as e:
                print(f"Error checking pod IP for {pod_name}: {e}", flush=True)
                continue

        return False, None

    except Exception as e:
        print(f"Error detecting VDI context from IP: {e}", flush=True)
        return False, None


def get_vdi_refresh_token(username, project):
    """ Get the refresh token injected into the user VDI pod.
    """
    pod_name = f"vdi-{username}-{project}".lower()
    try:
        v1 = client.CoreV1Api()
        pod = v1.read_namespaced_pod(
            name=pod_name,
            namespace=get_proj_namespace(project)
        )
        for container in pod.spec.containers:
            for env in (container.env or []):
                if env.name == "KARECTL_REFRESH_TOKEN" and env.value:
                    print(f"Recovered refresh token via pod {pod_name}", flush=True)
                    return env.value
    except Exception as e:
        print(f"Could not read refresh token from pod {pod_name}: {e}", flush=True)
    return None
