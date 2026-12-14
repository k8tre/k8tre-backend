"""Kubernetes config load (in-cluster, then kubeconfig) and API clients."""

from kubernetes import client, config


# K8s config
try:
    config.load_incluster_config()
except Exception:
    config.load_kube_config()
k8s_api = client.CustomObjectsApi()
k8s_auth_api = client.AuthenticationV1Api()
