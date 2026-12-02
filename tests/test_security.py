"""Regression tests for the security fixes."""

import importlib
from types import SimpleNamespace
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


@pytest.fixture
def token_review(main_module):
    dependencies = importlib.import_module("portal.core.dependencies")
    with mock.patch.object(dependencies.k8s_auth_api, "create_token_review") as review:
        yield review


def _reviewed_as(review, username) -> None:
    review.return_value = SimpleNamespace(
        status=SimpleNamespace(authenticated=True, user=SimpleNamespace(username=username))
    )


@pytest.fixture
def sessions(main_module):
    auth = importlib.import_module("portal.routers.auth")
    with (
        mock.patch.dict(auth.active_user_sessions, clear=True),
        mock.patch.object(auth, "revoke_user_tokens", mock.AsyncMock()) as revoke,
    ):
        yield auth.active_user_sessions, revoke


def test_cleanup_session_requires_token(client, sessions) -> None:
    active, revoke = sessions
    active["alice"] = {"token": "t", "refresh_token": "r"}
    response = client.post("/api/cleanup-session", headers={"X-Auth-User": "alice"})
    assert response.status_code == 401
    assert "alice" in active
    revoke.assert_not_called()


def test_cleanup_session_rejects_other_service_accounts(client, sessions, token_review) -> None:
    _reviewed_as(token_review, "system:serviceaccount:default:default")
    response = client.post(
        "/api/cleanup-session", headers={"X-Auth-User": "alice", "Authorization": "Bearer t"}
    )
    assert response.status_code == 403


def test_cleanup_session_from_the_hub(client, sessions, token_review) -> None:
    active, revoke = sessions
    active["alice"] = {"token": "t", "refresh_token": "r"}
    _reviewed_as(token_review, "system:serviceaccount:jupyterhub:hub")
    headers = {"Authorization": "Bearer hub-token"}

    response = client.post("/api/cleanup-session", headers={"X-Auth-User": "alice", **headers})
    assert response.json() == {"status": "cleaned", "user": "alice"}
    assert "alice" not in active
    revoke.assert_awaited_once_with("alice", "t", "r")

    # A user without a stored session used to raise KeyError (500).
    response = client.post("/api/cleanup-session", headers={"X-Auth-User": "bob", **headers})
    assert response.json() == {"status": "cleaned", "user": "bob"}
