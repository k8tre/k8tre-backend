"""Regression tests for the security fixes."""

import importlib
from unittest import mock

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(fastapi_app):
    yield TestClient(fastapi_app, follow_redirects=False)
    fastapi_app.dependency_overrides.clear()


@pytest.fixture
def k8s_delete(main_module):
    vdi = importlib.import_module("portal.routers.vdi")
    with mock.patch.object(vdi.k8s_api, "delete_namespaced_custom_object") as delete:
        yield delete


def test_internal_vdi_delete_requires_token(client, k8s_delete) -> None:
    response = client.delete("/internal/vdi/alice/p1")
    assert response.status_code == 401
    k8s_delete.assert_not_called()


def test_shutdown_vdi_still_deletes_the_users_vdi(client, fastapi_app, k8s_delete) -> None:
    require_user = importlib.import_module("portal.core.dependencies").require_user
    fastapi_app.dependency_overrides[require_user] = lambda: {"preferred_username": "alice"}
    response = client.post("/shutdown-vdi", data={"project": "p1"})
    assert response.status_code == 302
    assert k8s_delete.call_args.kwargs["name"] == "alice-p1"
