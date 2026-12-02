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


def _validate(client, uri):
    """Call /auth/validate the way the karectl nginx auth proxies do."""
    return client.get(
        "/auth/validate",
        headers={
            "X-Original-URI": uri,
            "X-Original-URL": f"https://jupyter.karectl.test{uri}",
            "X-Original-Host": "jupyter.karectl.test",
            "X-Forwarded-Proto": "https",
        },
    )


@pytest.mark.parametrize(
    "uri",
    [
        "/user/alice/api/contents?x=/static/",
        "/user/alice/api/contents?.json",
        "/user/alice/api/contents?x=/favicon.ico",
        "/user/alice/api/contents%3F.css",
        "/user/alice/api/contents%3Fx=/static/",
        "/hub/static/../../user/alice/api/contents",
        "/user/alice%2F..%2F..%2Fhub%2Fstatic%2Fa.css",
        "/user/alice/api/contents;.css",
        "/guacamole/api/session/data/json/connections",
    ],
)
def test_validate_does_not_allowlist_protected_paths(client, uri) -> None:
    assert _validate(client, uri).status_code == 401


@pytest.mark.parametrize(
    "uri",
    [
        "/hub/static/js/home.js?v=123",
        "/user/alice/static/lab/main.js",
        "/favicon.ico",
        "/hub/logo",
        "/guacamole/api/languages",
        "/guacamole/translations/en.json",
    ],
)
def test_validate_still_allowlists_static_paths(client, uri) -> None:
    assert _validate(client, uri).status_code == 200


@pytest.fixture
def outbound(main_module):
    """Record how outbound HTTP clients are built, and fail every call."""
    built = []

    class Recorder:
        def __init__(self, **kwargs):
            built.append(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, *args, **kwargs):
            raise RuntimeError("no network in tests")

        post = get

    with mock.patch("httpx.AsyncClient", Recorder):
        yield built


def _assert_verifies(context) -> None:
    import ssl

    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname


@pytest.mark.anyio
async def test_outbound_https_verifies_certificates(outbound) -> None:
    tokens = importlib.import_module("portal.core.tokens")
    guacamole = importlib.import_module("portal.core.guacamole")
    session = SimpleNamespace(session={"refresh_token": "r"}, cookies={}, state=SimpleNamespace())

    await tokens.revoke_user_tokens("alice", token="t")
    await tokens.refresh_access_token(session)
    with (
        mock.patch.object(guacamole, "_aes256_cbc_encrypt", return_value=b""),
        pytest.raises(RuntimeError),
    ):
        await guacamole._get_guac_auth_token({})

    assert len(outbound) == 3
    for kwargs in outbound:
        _assert_verifies(kwargs["verify"])


def test_login_callback_verifies_certificates(client, outbound) -> None:
    oauth = importlib.import_module("portal.clients.oauth").oauth
    token = mock.AsyncMock(return_value={"access_token": "a"})
    with mock.patch.object(oauth.keycloak, "authorize_access_token", token):
        client.get("/auth/callback")
    _assert_verifies(outbound[0]["verify"])


def test_keycloak_client_and_jwks_verify_certificates(main_module) -> None:
    oauth = importlib.import_module("portal.clients.oauth").oauth
    tokens = importlib.import_module("portal.core.tokens")
    _assert_verifies(oauth.keycloak.client_kwargs["verify"])

    with (
        mock.patch.object(tokens, "PyJWKClient", side_effect=RuntimeError) as jwks,
        pytest.raises(RuntimeError),
    ):
        tokens.verify_token("Bearer t")
    _assert_verifies(jwks.call_args.kwargs["ssl_context"])
