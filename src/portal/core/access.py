"""Group/project membership from Group CRDs, with a short cache."""

import time

from portal.clients.k8s import k8s_api
from portal.config import NAMESPACE


_groups_cache: dict = {}
_GROUPS_CACHE_TTL = 30


def _get_user_groups_and_projects(username):
    """ Resolve a user's groups and projects via Group CRDs.
    """
    now = time.time()
    cached = _groups_cache.get(username)
    if cached and (now - cached[2]) < _GROUPS_CACHE_TTL:
        return cached[0], cached[1]

    all_groups = k8s_api.list_namespaced_custom_object(
        "identity.karectl.io", "v1alpha1", NAMESPACE, "groups"
    )
    groups = []
    projects = set()
    for group_cr in all_groups.get("items", []):
        members = group_cr.get("spec", {}).get("members", [])
        if username in members:
            group_name = group_cr["metadata"]["name"]
            groups.append(group_name)
            projects.update(group_cr["spec"].get("projects", []))

    _groups_cache[username] = (groups, projects, now)
    return groups, projects


def _user_has_project_access(username, project):
    """ Check if user has access to a project from group crd.
    """
    try:
        _, projects = _get_user_groups_and_projects(username)
        if project in projects:
            print(
                f"User {username} authorised for project {project}",
                flush=True,
            )
            return True
        print(
            f"User {username} not authorised for project {project}",
            flush=True,
        )
        return False
    except Exception as e:
        print(
            f"Authorisation failed for user {username}: {e}",
            flush=True,
        )
        return False
