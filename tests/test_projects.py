"""The project catalogue and app launch, with k8tre-shaped Project CRs."""

import importlib
from unittest import mock

import pytest
from fastapi.testclient import TestClient

from conftest import session_cookie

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


# As in k8tre/k8tre apps/keycloak/base/identity-management/groups.yaml.
GROUPS = {
    "items": [
        {"metadata": {"name": "asthma"}, "spec": {"projects": ["asthma"]}},
        {
            "metadata": {"name": "asthma-analyst"},
            "spec": {"projects": ["asthma"], "members": ["alice"]},
        },
        {
            "metadata": {"name": "diabetes-analyst"},
            "spec": {"projects": ["diabetes"], "members": ["bob"]},
        },
    ]
}


@pytest.fixture(autouse=True)
def groups(main_module):
    """Group CRs: alice is in asthma, bob in diabetes, mallory in nothing."""
    access = importlib.import_module("portal.core.access")
    access._groups_cache.clear()
    with mock.patch.object(access.k8s_api, "list_namespaced_custom_object", return_value=GROUPS):
        yield
    access._groups_cache.clear()


@pytest.fixture
def client(fastapi_app):
    yield TestClient(fastapi_app, follow_redirects=False)
    fastapi_app.dependency_overrides.clear()


@pytest.fixture
def alice(fastapi_app):
    require_user = importlib.import_module("portal.core.dependencies").require_user
    fastapi_app.dependency_overrides[require_user] = lambda: {"preferred_username": "alice"}


@pytest.fixture
def mallory(fastapi_app):
    """A logged-in user who isn't a member of the asthma project."""
    require_user = importlib.import_module("portal.core.dependencies").require_user
    fastapi_app.dependency_overrides[require_user] = lambda: {"preferred_username": "mallory"}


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


IN_VDI = session_cookie(vdi_context=True, vdi_project="asthma")


def test_api_apps_outside_a_vdi_lists_only_the_vdi(client, alice, project_cr) -> None:
    response = client.get("/api/projects/asthma/apps")
    assert response.status_code == 200
    assert response.json() == {"apps": [GUACAMOLE], "vdi_context": False}


def test_api_apps_inside_a_vdi_lists_the_other_apps(client, alice, project_cr) -> None:
    response = client.get("/api/projects/asthma/apps", headers=IN_VDI)
    assert response.status_code == 200
    assert response.json() == {"apps": [JUPYTERHUB], "vdi_context": True}


@pytest.mark.parametrize(
    "app", [{"name": "vdi", "type": "custom"}, {"name": "x", "type": "guacamole"}]
)
def test_api_apps_inside_a_vdi_hides_vdi_by_name_or_type(client, alice, project_cr, app) -> None:
    project = {"spec": {"apps": [app, JUPYTERHUB]}}
    project_cr.return_value = project
    response = client.get("/api/projects/asthma/apps", headers=IN_VDI)
    assert response.json()["apps"] == [JUPYTERHUB]


def test_apps_page_shows_the_app_type(client, alice, project_cr) -> None:
    response = client.get("/projects/asthma/apps")
    assert response.status_code == 200
    assert 'src="/static/vdi.png"' in response.text
    assert "Type: vdi" in response.text
    assert "/launch/asthma/guacamole" in response.text
    assert "/launch/asthma/jupyterhub" not in response.text


def test_apps_page_inside_a_vdi_hides_the_vdi(client, alice, project_cr) -> None:
    response = client.get("/projects/asthma/apps", headers=IN_VDI)
    assert response.status_code == 200
    assert "/launch/asthma/jupyterhub" in response.text
    assert "/launch/asthma/guacamole" not in response.text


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


def test_launch_refuses_a_non_vdi_app_outside_a_vdi(client, alice, project_cr, launch) -> None:
    projects = importlib.import_module("portal.routers.projects")
    response = client.get("/launch/asthma/jupyterhub")
    assert response.status_code == 200
    assert "VDI Session Required" in response.text
    assert "k8tre-auth-token-asthma" not in response.headers.get("set-cookie", "")
    projects.ensure_valid_token.assert_not_called()
    launch.assert_not_called()


def test_launch_refuses_the_vdi_inside_a_vdi(client, alice, project_cr, launch) -> None:
    response = client.get("/launch/asthma/guacamole", headers=IN_VDI)
    assert response.status_code == 200
    assert "VDI from VDI Warning" in response.text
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


def test_non_member_does_not_see_the_apps_page(client, mallory, project_cr) -> None:
    response = client.get("/projects/asthma/apps")
    assert "Project not found" in response.text
    assert "/launch/asthma/" not in response.text


def test_non_member_does_not_get_the_apps_api(client, mallory, project_cr) -> None:
    response = client.get("/api/projects/asthma/apps")
    assert response.status_code == 404
    assert response.json() == {"error": "Project not found"}


@pytest.mark.parametrize("headers", [{}, IN_VDI])
def test_non_member_cannot_launch(client, mallory, project_cr, launch, headers) -> None:
    projects = importlib.import_module("portal.routers.projects")
    response = client.get("/launch/asthma/guacamole", headers=headers)
    assert response.status_code in (200, 404)
    assert "k8tre-auth-token-asthma" not in response.headers.get("set-cookie", "")
    projects.ensure_valid_token.assert_not_called()
    launch.assert_not_called()


def test_member_of_another_project_cannot_launch(client, fastapi_app, project_cr, launch) -> None:
    require_user = importlib.import_module("portal.core.dependencies").require_user
    fastapi_app.dependency_overrides[require_user] = lambda: {"preferred_username": "bob"}
    response = client.get("/launch/asthma/guacamole")
    assert response.status_code == 404
    launch.assert_not_called()


def test_non_member_cannot_connect_to_a_vdi(client, mallory) -> None:
    vdi = importlib.import_module("portal.routers.vdi")
    with (
        mock.patch.object(vdi, "_build_connections_for_user", return_value={"asthma-x": {}}),
        mock.patch.object(vdi, "_get_guac_auth_token", mock.AsyncMock()) as guac,
    ):
        response = client.get("/api/vdi/connect/mallory/asthma")
    assert response.status_code == 404
    guac.assert_not_called()


def test_member_can_connect_to_their_vdi(client, alice) -> None:
    vdi = importlib.import_module("portal.routers.vdi")
    with (
        mock.patch.object(vdi, "_build_connections_for_user", return_value={"asthma-x": {}}),
        mock.patch.object(vdi, "_get_guac_auth_token", mock.AsyncMock(return_value="g")),
    ):
        response = client.get("/api/vdi/connect/alice/asthma")
    assert response.status_code == 307
    assert response.headers["location"] == "https://guacamole.k8tre.test/guacamole/?token=g"


def test_non_vdi_warning_links_to_the_projects_vdi_app(client, alice, project_cr, launch) -> None:
    response = client.get("/launch/asthma/jupyterhub")
    assert 'href="/launch/asthma/guacamole"' in response.text
    assert 'href="/launch/asthma/vdi"' not in response.text


def test_non_vdi_warning_without_a_vdi_app_has_no_launch_button(
    client, alice, project_cr, launch
) -> None:
    project_cr.return_value = {"spec": {"apps": [JUPYTERHUB]}}
    response = client.get("/launch/asthma/jupyterhub")
    assert "VDI Session Required" in response.text
    assert "Launch VDI" not in response.text


def test_launch_refuses_a_vdi_app_by_type_inside_a_vdi(client, alice, project_cr, launch) -> None:
    desktop = {**GUACAMOLE, "name": "desktop"}
    project_cr.return_value = {"spec": {"apps": [JUPYTERHUB, desktop]}}
    response = client.get("/launch/asthma/desktop", headers=IN_VDI)
    assert "VDI from VDI Warning" in response.text
    launch.assert_not_called()
