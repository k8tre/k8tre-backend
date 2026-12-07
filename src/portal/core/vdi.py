"""VDIInstance lookups, VDI pod detection and project namespaces."""

import time

from fastapi import Request
from kubernetes import client

from portal.clients.k8s import k8s_api
from portal.config import NAMESPACE


def get_proj_namespace(project_name):
    """Get the namespace for the project"""
    return f"project-{project_name}"


def _list_vdi_instances():
    """List all VDI instances from all project namespaces."""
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
                    group="karectl.io", version="v1alpha1", namespace=ns, plural="vdiinstances"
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
    """Check if user has a VDI instance running for the project"""
    try:
        vdi_name = f"{username}-{project}".lower()
        vdi_cr = k8s_api.get_namespaced_custom_object(
            group="karectl.io",
            version="v1alpha1",
            namespace=get_proj_namespace(project),
            plural="vdiinstances",
            name=vdi_name,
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


# (expires at, addresses) of the Cilium gateway
_gateway_cache = (0.0, frozenset())
_GATEWAY_CACHE_TTL = 60
# After a failed lookup, try again sooner.
_GATEWAY_RETRY_AFTER = 10
_GATEWAY_LOOKUP_TIMEOUT = 5


def _node_gateway_ips(node):
    """The addresses a node's Cilium gateway Envoy can connect from.

    On the AKS clusters it was the node's ingress IP. On a k3s cluster with
    Cilium's external Envoy it was the node's CiliumInternalIP. The node's
    own InternalIP isn't trusted.
    """
    spec = node.get("spec", {})
    ips = {spec.get("ingress", {}).get(family) for family in ("ipv4", "ipv6")}
    ips.update(
        a.get("ip") for a in spec.get("addresses", []) if a.get("type") == "CiliumInternalIP"
    )
    ips.discard(None)
    return ips


def _gateway_ips():
    """The addresses the Cilium gateway connects from, on every node.

    If they can't be listed, the set is empty, so X-Forwarded-For isn't
    trusted. An old set isn't kept: a replaced node's addresses can be
    given to a pod.
    """
    global _gateway_cache
    expires_at, ips = _gateway_cache
    if time.time() < expires_at:
        return ips
    try:
        nodes = k8s_api.list_cluster_custom_object(
            "cilium.io", "v2", "ciliumnodes", _request_timeout=_GATEWAY_LOOKUP_TIMEOUT
        )
        ips = frozenset(ip for node in nodes.get("items", []) for ip in _node_gateway_ips(node))
        ttl = _GATEWAY_CACHE_TTL
    except Exception as e:
        print(f"Could not list CiliumNodes, ignoring X-Forwarded-For: {e}", flush=True)
        ips, ttl = frozenset(), _GATEWAY_RETRY_AFTER
    if not ips:
        print("No Cilium gateway addresses known, ignoring X-Forwarded-For", flush=True)
    _gateway_cache = (time.time() + ttl, ips)
    return ips


def _get_client_ip(request: Request):
    """The client's address. X-Forwarded-For is only trusted from the gateway."""
    peer = request.client.host if request.client else "unknown"
    if peer in _gateway_ips():
        # The gateway's Envoy appends the address it received the request
        # from. The entries before it come from the client.
        forwarded = ",".join(request.headers.getlist("x-forwarded-for"))
        if forwarded:
            return forwarded.split(",")[-1].strip()
    return peer


def _is_request_vdi_pod(request: Request, username: str):
    """Detect if the request is coming from a VDI pod."""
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
                pod = v1.read_namespaced_pod(
                    name=pod_name, namespace=get_proj_namespace(vdi_project)
                )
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
    """Get the refresh token injected into the user VDI pod."""
    pod_name = f"vdi-{username}-{project}".lower()
    try:
        v1 = client.CoreV1Api()
        pod = v1.read_namespaced_pod(name=pod_name, namespace=get_proj_namespace(project))
        for container in pod.spec.containers:
            for env in container.env or []:
                if env.name == "KARECTL_REFRESH_TOKEN" and env.value:
                    print(f"Recovered refresh token via pod {pod_name}", flush=True)
                    return env.value
    except Exception as e:
        print(f"Could not read refresh token from pod {pod_name}: {e}", flush=True)
    return None
