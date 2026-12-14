"""Regression tests for the security fixes."""

import importlib
import time
from types import SimpleNamespace
from unittest import mock

import pytest
from fastapi.testclient import TestClient

from conftest import session_cookie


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


PORTAL_ORIGIN = {"Origin": "https://portal.k8tre.test"}


@pytest.fixture
def alice(fastapi_app):
    require_user = importlib.import_module("portal.core.dependencies").require_user
    fastapi_app.dependency_overrides[require_user] = lambda: {"preferred_username": "alice"}


def test_shutdown_vdi_still_deletes_the_users_vdi(client, alice, k8s_delete) -> None:
    response = client.post("/shutdown-vdi", data={"project": "p1"}, headers=PORTAL_ORIGIN)
    assert response.status_code == 302
    assert k8s_delete.call_args.kwargs["name"] == "alice-p1"


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": "https://jupyter.k8tre.test"},
        {"Origin": "null"},
        {"Referer": "https://evil.test/portal.k8tre.test"},
    ],
)
def test_shutdown_vdi_rejects_other_origins(client, alice, k8s_delete, headers) -> None:
    response = client.post("/shutdown-vdi", data={"project": "p1"}, headers=headers)
    assert response.status_code == 403
    k8s_delete.assert_not_called()


def test_shutdown_vdi_accepts_the_portal_referer(client, alice, k8s_delete) -> None:
    headers = {"Referer": "https://portal.k8tre.test/vdi"}
    assert client.post("/shutdown-vdi", data={"project": "p1"}, headers=headers).status_code == 302


@pytest.mark.parametrize("data", [{}, {"project": ""}, {"project": "../p1"}])
def test_shutdown_vdi_requires_a_project(client, alice, k8s_delete, data) -> None:
    response = client.post("/shutdown-vdi", data=data, headers=PORTAL_ORIGIN)
    assert response.status_code == 400
    k8s_delete.assert_not_called()


def test_shutdown_vdi_reports_a_failed_delete(client, alice, k8s_delete) -> None:
    from kubernetes.client.exceptions import ApiException

    k8s_delete.side_effect = ApiException(status=500, reason="Internal Server Error")
    response = client.post("/shutdown-vdi", data={"project": "p1"}, headers=PORTAL_ORIGIN)
    assert response.status_code == 500

    k8s_delete.side_effect = ApiException(status=404, reason="Not Found")
    response = client.post("/shutdown-vdi", data={"project": "p1"}, headers=PORTAL_ORIGIN)
    assert response.status_code == 302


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
    """Call /auth/validate the way the nginx auth proxies do."""
    return client.get(
        "/auth/validate",
        headers={
            "X-Original-URI": uri,
            "X-Original-URL": f"https://jupyter.k8tre.test{uri}",
            "X-Original-Host": "jupyter.k8tre.test",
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
        "/hub/api/users/alice.json",
        "/user/alice-p1/files/report.json",
        "/user/alice-p1/api/contents/static/secret",
        "/user/alice-p1/files/hub/static/a.css",
        "/user/alice-p1/static/lab/main.js",
        "/guacamole/api/session/data/json/a.js",
        "/hub/logout",
        "/hub/logo/../api/users",
    ],
)
def test_validate_does_not_allowlist_protected_paths(client, uri) -> None:
    assert _validate(client, uri).status_code == 401


@pytest.mark.parametrize(
    "uri",
    [
        "/hub/static/js/home.js?v=123",
        "/static/components/a.css",
        "/favicon.ico",
        "/hub/logo",
        "/guacamole/api/languages",
        "/guacamole/translations/en.json",
        "/guacamole/app/app.js",
        "/guacamole/fonts/carlito.woff2",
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

    _assert_verifies(tokens.jwks_client.ssl_context)


@pytest.fixture
def signing(main_module):
    """Sign tokens with a test key that the portal's JWKS lookup returns."""
    import time

    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    tokens = importlib.import_module("portal.core.tokens")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwks = mock.Mock()
    jwks.get_signing_key_from_jwt.return_value = SimpleNamespace(key=key.public_key())

    def sign(user, expires_in=600, signing_key=key):
        claims = {
            "preferred_username": user,
            "aud": "portal-test",
            "iss": "https://keycloak.test/realms/k8tre-app",
            "exp": int(time.time()) + expires_in,
        }
        return jwt.encode(claims, signing_key, algorithm="RS256")

    with (
        mock.patch.object(tokens, "jwks_client", jwks),
        mock.patch.object(tokens, "PyJWKClient", side_effect=AssertionError("new JWKS client")),
    ):
        yield sign


@pytest.fixture
def keycloak_refresh(main_module):
    response = mock.Mock(status_code=200)
    response.json.return_value = {"access_token": "new", "refresh_token": "new-r"}
    keycloak = mock.AsyncMock()
    keycloak.post.return_value = response
    keycloak.__aenter__.return_value = keycloak
    with mock.patch("httpx.AsyncClient", return_value=keycloak):
        yield keycloak.post


def _vdi_refresh(client, token, user="alice"):
    params = {"current_token": token, "refresh_token": "r", "project": "p1", "user": user}
    return client.post("/api/vdi/refresh-token", params=params)


def test_vdi_refresh_rejects_a_forged_token(client, signing, keycloak_refresh) -> None:
    from cryptography.hazmat.primitives.asymmetric import rsa

    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    response = _vdi_refresh(client, signing("alice", signing_key=other_key))
    assert response.status_code == 401
    keycloak_refresh.assert_not_called()


def test_vdi_refresh_rejects_another_users_token(client, signing, keycloak_refresh) -> None:
    response = _vdi_refresh(client, signing("bob"))
    assert response.status_code == 403
    keycloak_refresh.assert_not_called()


def test_vdi_refresh_accepts_an_expired_token(client, signing, keycloak_refresh) -> None:
    new_token = signing("alice")
    keycloak_refresh.return_value.json.return_value = {"access_token": new_token}
    response = _vdi_refresh(client, signing("alice", expires_in=-60))
    assert response.status_code == 200
    assert response.json()["token"] == new_token


def test_vdi_refresh_rejects_another_users_refresh_token(client, signing, keycloak_refresh) -> None:
    # alice's own token, with a refresh token that Keycloak says is bob's.
    keycloak_refresh.return_value.json.return_value = {"access_token": signing("bob")}
    response = _vdi_refresh(client, signing("alice"))
    assert response.status_code == 403
    assert "token" not in response.json()


def _check(client, token, user="alice"):
    params = {"current_token": token, "project": "p1", "user": user}
    return client.get("/api/refresh-token", params=params)


def test_refresh_token_check_verifies_the_token(client, signing) -> None:
    from cryptography.hazmat.primitives.asymmetric import rsa

    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert _check(client, signing("alice", signing_key=other_key)).status_code == 401
    assert _check(client, signing("alice", expires_in=-60)).status_code == 401
    assert _check(client, signing("bob")).status_code == 403

    token = signing("alice")
    assert _check(client, token).json() == {"token": token, "status": "valid"}


def test_verify_token_checks_the_external_issuer(main_module, signing) -> None:
    tokens = importlib.import_module("portal.core.tokens")
    assert tokens.verify_token(f"Bearer {signing('alice')}")["preferred_username"] == "alice"


def _set_cookies(response):
    return {c.split("=", 1)[0]: c.lower() for c in response.headers.get_list("set-cookie")}


def test_session_cookie_is_secure(client) -> None:
    cookies = _set_cookies(client.get("/login"))
    assert "; secure" in cookies["k8tre-session"]


def test_refresh_cookie_is_secure(main_module) -> None:
    from starlette.responses import Response

    sessions = importlib.import_module("portal.core.sessions")
    response = Response()
    sessions.set_refresh_cookie(response, "r", "p1")
    assert "; secure" in response.headers["set-cookie"].lower()


def test_sso_cookies_are_secure(client, signing) -> None:
    cookies = _set_cookies(client.get("/auth/sso", params={"token": "bad", "project": "p1"}))
    assert "; secure" in cookies["k8tre-project"]

    forward_auth = importlib.import_module("portal.routers.forward_auth")
    with (
        mock.patch.object(forward_auth, "_user_has_project_access", return_value=True),
        mock.patch.object(forward_auth, "_is_request_vdi_pod", return_value=(False, None)),
        mock.patch.object(forward_auth, "get_vdi_refresh_token", return_value=None),
    ):
        response = client.get("/auth/sso", params={"token": signing("alice"), "project": "p1"})
    cookies = _set_cookies(response)
    assert "; secure" in cookies["k8tre-project"]
    assert "; secure" in cookies["k8tre-auth-token-p1"]


def test_launch_keeps_the_token_out_of_the_jupyterhub_url(client, alice) -> None:
    projects = importlib.import_module("portal.routers.projects")
    project_cr = {"spec": {"apps": [{"name": "jupyter", "type": "jupyterhub"}]}}
    with (
        mock.patch.object(
            projects, "ensure_valid_token", mock.AsyncMock(return_value="tok-secret")
        ),
        mock.patch.object(
            projects.k8s_api, "get_namespaced_custom_object", return_value=project_cr
        ),
        mock.patch.object(projects, "_user_has_project_access", return_value=True),
    ):
        response = client.get(
            "/launch/p1/jupyter", headers=session_cookie(vdi_context=True, vdi_project="p1")
        )
    assert response.status_code == 307
    location = response.headers["location"]
    assert location == "https://jupyter.k8tre.test/hub/login?project=p1&auto=1"
    assert "tok-secret" not in location
    cookie = _set_cookies(response)["k8tre-auth-token-p1"]
    assert "tok-secret" in cookie and "; httponly" in cookie and "; secure" in cookie


def test_validate_accepts_the_launch_cookie_on_the_hub_login(client, signing) -> None:
    forward_auth = importlib.import_module("portal.routers.forward_auth")
    with mock.patch.object(forward_auth, "_user_has_project_access", return_value=True):
        response = client.get(
            "/auth/validate",
            headers={
                "X-Original-URI": "/hub/login?project=p1&auto=1",
                "X-Original-Host": "jupyter.k8tre.test",
                "X-Forwarded-Proto": "https",
                "Cookie": f"k8tre-auth-token-p1={signing('alice')}",
            },
        )
    assert response.status_code == 200
    assert response.headers["x-auth-user"] == "alice"
    assert response.headers["x-auth-project"] == "p1"


def test_refreshed_cookie_headers_are_secure(client, signing) -> None:
    forward_auth = importlib.import_module("portal.routers.forward_auth")

    async def refresh(request, project=None):
        request.state.new_refresh_token = "new-r"
        return signing("alice")

    with mock.patch.object(forward_auth, "refresh_access_token", refresh):
        response = client.get(
            "/auth/validate",
            headers={
                "X-Original-URI": "/guacamole/",
                "X-Original-URL": "https://guacamole.k8tre.test/guacamole/",
                "Authorization": "Bearer expired",
            },
        )
    assert response.status_code == 200
    assert response.headers["X-Auth-Set-Cookie"].endswith("; Secure")
    assert response.headers["X-Auth-Set-Refresh-Cookie"].endswith("; Secure")


def test_login_redirect_is_upgraded_to_https(main_module) -> None:
    validation = importlib.import_module("portal.core.validation")
    # The auth proxies build it from nginx's $scheme, which is http behind the gateway.
    target = "http://jupyter.k8tre.test/hub/login?next=%2Fhub%2F"
    assert validation._safe_internal_redirect(target) == f"https{target[4:]}"
    assert validation._safe_internal_redirect("http://evil.test/") is None


def test_groups_require_a_user(client) -> None:
    projects = importlib.import_module("portal.routers.projects")
    with mock.patch.object(projects.k8s_api, "list_namespaced_custom_object") as list_groups:
        response = client.get("/api/groups")
    assert response.status_code == 401
    list_groups.assert_not_called()


SECRET_DETAIL = "internal-detail-xyz"


@pytest.fixture
def k8s_fails(main_module):
    from kubernetes.client import CustomObjectsApi

    access = importlib.import_module("portal.core.access")
    error = RuntimeError(SECRET_DETAIL)
    with (
        mock.patch.dict(access._groups_cache, clear=True),
        mock.patch.object(CustomObjectsApi, "get_namespaced_custom_object", side_effect=error),
        mock.patch.object(CustomObjectsApi, "list_namespaced_custom_object", side_effect=error),
        mock.patch.object(CustomObjectsApi, "list_cluster_custom_object", side_effect=error),
    ):
        yield


@pytest.mark.parametrize(
    "path",
    [
        "/projects",
        "/projects/p1/apps",
        "/launch/p1/jupyter",
        "/api/projects",
        "/api/projects/p1/apps",
        "/api/groups",
        "/vdi",
    ],
)
def test_user_routes_hide_error_details(client, fastapi_app, k8s_fails, path) -> None:
    require_user = importlib.import_module("portal.core.dependencies").require_user
    fastapi_app.dependency_overrides[require_user] = lambda: {"preferred_username": "alice"}
    projects = importlib.import_module("portal.routers.projects")
    vdi = importlib.import_module("portal.routers.vdi")
    with (
        mock.patch.object(projects, "ensure_valid_token", mock.AsyncMock(return_value="t")),
        mock.patch.object(vdi, "_list_vdi_instances", side_effect=RuntimeError(SECRET_DETAIL)),
    ):
        response = client.get(path)
    assert response.status_code >= 400 or "error" in response.text.lower()
    assert SECRET_DETAIL not in response.text


def test_api_context_hides_error_details(client, k8s_fails, signing) -> None:
    response = client.get("/api/context", headers={"Authorization": f"Bearer {signing('alice')}"})
    assert response.status_code == 503
    assert SECRET_DETAIL not in response.text


def test_internal_profiles_hide_error_details(client, k8s_fails, token_review) -> None:
    _reviewed_as(token_review, "system:serviceaccount:jupyterhub:hub")
    response = client.get(
        "/internal/projects/p1/profiles", headers={"Authorization": "Bearer hub-token"}
    )
    assert response.status_code == 404
    assert SECRET_DETAIL not in response.text


def test_login_does_not_log_tokens(client, capsys) -> None:
    oauth = importlib.import_module("portal.clients.oauth").oauth
    auth = importlib.import_module("portal.routers.auth")
    userinfo = mock.Mock(status_code=200)
    userinfo.json.return_value = {"preferred_username": "alice"}
    keycloak = mock.AsyncMock()
    keycloak.get.return_value = userinfo
    keycloak.__aenter__.return_value = keycloak
    token = {"access_token": "access-secret", "refresh_token": "refresh-secret"}

    client.get("/login", params={"redirect": "https://jupyter.k8tre.test/hub/?token=url-secret"})
    with (
        mock.patch.object(oauth.keycloak, "authorize_access_token", return_value=token),
        mock.patch("httpx.AsyncClient", return_value=keycloak),
        mock.patch.object(auth, "_is_request_vdi_pod", return_value=(False, None)),
    ):
        response = client.get("/auth/callback")
    assert response.status_code == 307

    out = capsys.readouterr().out
    assert "User authenticated: alice" in out
    for secret in ("access-secret", "refresh-secret", "url-secret"):
        assert secret not in out


def test_rejected_redirect_does_not_log_its_query(client, capsys) -> None:
    client.get("/login", params={"redirect": "https://evil.test/a?token=url-secret#frag-secret"})
    out = capsys.readouterr().out
    assert "Rejected unsafe post login redirect: https://evil.test/a" in out
    assert "url-secret" not in out
    assert "frag-secret" not in out


def test_validate_does_not_log_tokens(client, capsys) -> None:
    for uri in ("/guacamole/websocket-tunnel?token=url-secret", "/hub/login?token=url-secret"):
        client.get(
            "/auth/validate",
            headers={
                "X-Original-URI": uri,
                "Authorization": "Bearer header-secret",
                "Cookie": "k8tre-auth-token=cookie-secret",
                "X-Auth-Token-Cookie": "nginx-secret",
            },
        )
    out = capsys.readouterr().out
    assert "Tunnel endpoint detected" in out
    for secret in ("url-secret", "header-secret", "cookie-secret", "nginx-secret"):
        assert secret not in out


def test_profiles_do_not_log_env_values(client, token_review, capsys) -> None:
    internal = importlib.import_module("portal.routers.internal")
    _reviewed_as(token_review, "system:serviceaccount:jupyterhub:hub")
    profile = {"kubespawner_override": {"env": [{"name": "API_KEY", "value": "env-secret"}]}}
    project = {"spec": {"profiles": [profile]}}
    with mock.patch.object(internal.k8s_api, "get_namespaced_custom_object", return_value=project):
        response = client.get(
            "/internal/projects/p1/profiles", headers={"Authorization": "Bearer hub-token"}
        )
    assert response.json()["profiles"][0]["kubespawner_override"]["env"] == {
        "API_KEY": "env-secret"
    }
    assert "env-secret" not in capsys.readouterr().out


def test_vdi_connect_does_not_log_the_guacamole_token(client, fastapi_app, capsys) -> None:
    require_user = importlib.import_module("portal.core.dependencies").require_user
    fastapi_app.dependency_overrides[require_user] = lambda: {"preferred_username": "alice"}
    vdi = importlib.import_module("portal.routers.vdi")
    with (
        mock.patch.object(vdi, "_build_connections_for_user", return_value={"p1-desktop": {}}),
        mock.patch.object(vdi, "_get_guac_auth_token", mock.AsyncMock(return_value="guac-secret")),
        mock.patch.object(vdi, "_user_has_project_access", return_value=True),
    ):
        response = client.get("/api/vdi/connect/alice/p1")
    assert response.headers["location"].endswith("?token=guac-secret")
    assert "guac-secret" not in capsys.readouterr().out


def test_validate_rejects_a_malformed_token(client) -> None:
    response = client.get(
        "/auth/validate",
        headers={"X-Original-URI": "/guacamole/", "Authorization": "Bearer not-a-jwt"},
    )
    assert response.status_code == 401


GATEWAY_IP = "192.0.2.10"
CILIUM_INTERNAL_IP = "192.0.2.100"
NODE_IP = "198.51.100.20"
VDI_POD_IP = "203.0.113.74"


@pytest.fixture
def ciliumnodes(main_module):
    vdi = importlib.import_module("portal.core.vdi")
    addresses = [
        {"ip": NODE_IP, "type": "InternalIP"},
        {"ip": CILIUM_INTERNAL_IP, "type": "CiliumInternalIP"},
    ]
    nodes = {
        "items": [
            {"spec": {"ingress": {"ipv4": GATEWAY_IP}}},
            {"spec": {"addresses": addresses}},
            {"spec": {}},
        ]
    }
    with (
        mock.patch.object(vdi, "_gateway_cache", (0.0, frozenset())),
        mock.patch.object(vdi.k8s_api, "list_cluster_custom_object", return_value=nodes) as lookup,
    ):
        yield lookup


def _client_ip(peer, headers):
    from starlette.requests import Request

    vdi = importlib.import_module("portal.core.vdi")
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return vdi._get_client_ip(Request({"type": "http", "client": (peer, 1234), "headers": raw}))


def test_client_ip_through_the_gateway_is_the_last_forwarded_entry(ciliumnodes) -> None:
    # Envoy keeps what the client sent and appends the address it received the request from.
    headers = {"X-Forwarded-For": f"203.0.113.99, {VDI_POD_IP}", "X-Real-IP": "203.0.113.99"}
    assert _client_ip(GATEWAY_IP, headers) == VDI_POD_IP
    ciliumnodes.assert_called_once_with("cilium.io", "v2", "ciliumnodes", _request_timeout=5)


def test_client_ip_through_an_external_envoy_gateway(ciliumnodes) -> None:
    # Cilium's external Envoy (k3s) connects from the node's CiliumInternalIP.
    headers = {"X-Forwarded-For": f"203.0.113.99, {VDI_POD_IP}"}
    assert _client_ip(CILIUM_INTERNAL_IP, headers) == VDI_POD_IP


def test_client_ip_does_not_trust_the_node_ip(ciliumnodes) -> None:
    assert _client_ip(NODE_IP, {"X-Forwarded-For": VDI_POD_IP}) == NODE_IP


def test_client_ip_ignores_forwarded_headers_from_other_peers(ciliumnodes) -> None:
    headers = {"X-Forwarded-For": VDI_POD_IP, "X-Real-IP": VDI_POD_IP}
    assert _client_ip("203.0.113.45", headers) == "203.0.113.45"


def test_client_ip_falls_back_to_the_peer_without_ciliumnodes(ciliumnodes) -> None:
    ciliumnodes.side_effect = RuntimeError("forbidden")
    assert _client_ip(GATEWAY_IP, {"X-Forwarded-For": VDI_POD_IP}) == GATEWAY_IP


def test_client_ip_stops_trusting_the_gateway_when_the_lookup_fails(ciliumnodes) -> None:
    vdi = importlib.import_module("portal.core.vdi")
    headers = {"X-Forwarded-For": VDI_POD_IP}
    assert _client_ip(GATEWAY_IP, headers) == VDI_POD_IP

    # The cache expires and the next lookup fails: the old addresses aren't kept.
    vdi._gateway_cache = (0.0, vdi._gateway_cache[1])
    ciliumnodes.side_effect = RuntimeError("forbidden")
    assert _client_ip(GATEWAY_IP, headers) == GATEWAY_IP

    # A failed lookup is retried before the normal cache time is up.
    expires_at, ips = vdi._gateway_cache
    assert ips == frozenset()
    assert expires_at - time.time() <= vdi._GATEWAY_RETRY_AFTER


def test_access_log_drops_query_strings(main_module) -> None:
    import logging

    logger = logging.getLogger("uvicorn.access")
    # The arguments uvicorn's HTTP protocols log a request with.
    args = ("203.0.113.74:5000", "GET", "/auth/sso?token=url-secret&project=p1", "1.1", 302)
    record = logger.makeRecord(
        logger.name, logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d', args, None
    )
    assert all(f.filter(record) for f in logger.filters)
    assert record.getMessage() == '203.0.113.74:5000 - "GET /auth/sso HTTP/1.1" 302'
