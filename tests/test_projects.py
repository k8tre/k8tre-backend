"""The project catalogue and app launch, with k8tre-shaped Project CRs."""

import base64
import importlib
import json
from unittest import mock

import itsdangerous
import pytest
from fastapi.testclient import TestClient

from conftest import DUMMY_ENV

# As in k8tre/k8tre apps/keycloak/base/identity-management/projects.yaml.
JUPYTERHUB = {
    "name": "jupyterhub",
    "type": "jupyterhub",
    "url": "https://jupyter.k8tre.test/hub",
    "config": {"workspace": "/asthma", "quota": "2CPU"},
}
GUACAMOLE = {
    "name": "guacamole",
    "type": "vdi",
    "url": "https://guacamole.k8tre.test",
    "config": {"protocol": "rdp", "resolution": "1920x1080", "desktop": "ubuntu-mate"},
}
PROFILE = {
    "display_name": "Asthma Workspace 1",
    "slug": "asthma-ws1",
    "kubespawner_override": {"env": {"PROJECT_NAME": "asthma"}},
}
ASTHMA = {
    "apiVersion": "research.k8tre.io/v1alpha1",
    "kind": "Project",
    "metadata": {"name": "asthma"},
    "spec": {
        "description": "Asthma research project",
        "apps": [JUPYTERHUB, GUACAMOLE],
        "profiles": [PROFILE],
    },
}


@pytest.fixture
def client(fastapi_app):
    yield TestClient(fastapi_app, follow_redirects=False)
    fastapi_app.dependency_overrides.clear()


@pytest.fixture
def alice(fastapi_app):
    require_user = importlib.import_module("portal.core.dependencies").require_user
    fastapi_app.dependency_overrides[require_user] = lambda: {"preferred_username": "alice"}


@pytest.fixture
def project_cr(main_module):
    """Every Project lookup returns the asthma Project."""
    k8s_api = importlib.import_module("portal.clients.k8s").k8s_api
    with mock.patch.object(k8s_api, "get_namespaced_custom_object", return_value=ASTHMA) as get:
        yield get


@pytest.fixture
def launch(main_module):
    """Stub the token and the VDIInstance create for /launch."""
    projects = importlib.import_module("portal.routers.projects")
    with (
        mock.patch.object(projects, "ensure_valid_token", mock.AsyncMock(return_value="tok")),
        mock.patch.object(projects.client, "CustomObjectsApi") as crd_api,
    ):
        yield crd_api.return_value.create_namespaced_custom_object


def session_cookie(**session) -> dict:
    """A Cookie header carrying a signed portal session."""
    data = base64.b64encode(json.dumps(session).encode())
    signed = itsdangerous.TimestampSigner(DUMMY_ENV["SESSION_SECRET"]).sign(data).decode()
    return {"Cookie": f"k8tre-session={signed}"}


IN_VDI = session_cookie(vdi_context=True, vdi_project="asthma")


def test_api_apps_lists_the_projects_apps(client, alice, project_cr) -> None:
    response = client.get("/api/projects/asthma/apps")
    assert response.status_code == 200
    assert response.json()["apps"] == [JUPYTERHUB, GUACAMOLE]


def test_apps_page_shows_the_app_type(client, alice, project_cr) -> None:
    response = client.get("/projects/asthma/apps")
    assert response.status_code == 200
    assert 'src="/static/vdi.png"' in response.text
    assert "Type: vdi" in response.text
    assert "/launch/asthma/guacamole" in response.text


def test_launch_vdi_creates_a_vdiinstance(client, alice, project_cr, launch) -> None:
    response = client.get("/launch/asthma/guacamole")
    assert response.status_code == 307
    assert response.headers["location"] == "https://portal.k8tre.test/vdi/status/alice/asthma"
    kwargs = launch.call_args.kwargs
    assert kwargs["group"] == "k8tre.io"
    assert kwargs["namespace"] == "project-asthma"
    body = kwargs["body"]
    assert body["apiVersion"] == "k8tre.io/v1alpha1"
    assert {e["name"] for e in body["spec"]["env"]} >= {"K8TRE_TOKEN", "K8TRE_PROJECT"}


def test_launch_jupyterhub_redirects_to_the_hub(client, alice, project_cr, launch) -> None:
    response = client.get("/launch/asthma/jupyterhub", headers=IN_VDI)
    assert response.status_code == 307
    assert response.headers["location"] == (
        "https://jupyter.k8tre.test/hub/login?project=asthma&auto=1"
    )
    launch.assert_not_called()


def test_launch_rejects_an_unknown_app(client, alice, project_cr, launch) -> None:
    response = client.get("/launch/asthma/gitea")
    assert response.status_code == 404
    launch.assert_not_called()


def test_api_context_lists_the_projects_apps(client, project_cr) -> None:
    forward_auth = importlib.import_module("portal.routers.forward_auth")
    with (
        mock.patch.object(forward_auth, "verify_token", return_value={"preferred_username": "a"}),
        mock.patch.object(
            forward_auth, "_get_user_groups_and_projects", return_value=(["g"], {"asthma"})
        ),
    ):
        response = client.get("/api/context", headers={"Authorization": "Bearer t"})
    assert response.status_code == 200
    assert response.json()["projects"][0]["apps"] == [JUPYTERHUB, GUACAMOLE]


def test_internal_profiles_come_from_the_project_spec(client, project_cr) -> None:
    dependencies = importlib.import_module("portal.core.dependencies")
    with mock.patch.object(dependencies.k8s_auth_api, "create_token_review") as review:
        review.return_value = mock.Mock(
            status=mock.Mock(
                authenticated=True,
                user=mock.Mock(username="system:serviceaccount:jupyterhub:hub"),
            )
        )
        response = client.get(
            "/internal/projects/asthma/profiles", headers={"Authorization": "Bearer hub-token"}
        )
    assert response.status_code == 200
    assert response.json() == {"profiles": [PROFILE]}
