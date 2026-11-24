"""Regression tests for the Keycloak OAuth client configuration in main.py.

0.3.0-rc.1 broke login: client_kwargs passed httpx.Timeout(30.0), and Authlib
>= 1.9 builds its client on httpx2, which can't use that object, so the token
exchange in /auth/callback raised
"TypeError: unsupported operand type(s) for +: 'float' and 'Timeout'".

The tests don't depend on which HTTP library Authlib uses (httpx or httpx2),
so they keep guarding when Authlib is upgraded.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock
from urllib.parse import parse_qs

import pytest

TOKEN_RESPONSE = {
    "access_token": "access-token",
    "refresh_token": "refresh-token",
    "token_type": "Bearer",
    "expires_in": 300,
}


@pytest.fixture
def mock_keycloak():
    """A fake Keycloak token endpoint on 127.0.0.1, recording the form posts.

    A real local server (not a mock transport) so the request goes through the
    HTTP client's real connection and timeout handling, which is where the
    httpx.Timeout / httpx2 mismatch failed.
    """
    received = []

    class TokenHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            received.append({"path": self.path, "form": parse_qs(body.decode())})
            payload = json.dumps(TOKEN_RESPONSE).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), TokenHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/realms/test/protocol/openid-connect/token", received
    finally:
        server.shutdown()
        server.server_close()


def test_client_kwargs_timeout_is_library_neutral(main_module) -> None:
    """The timeout must be a plain number so both httpx and httpx2 accept it."""
    timeout = main_module.oauth.keycloak.client_kwargs["timeout"]
    assert isinstance(timeout, (int, float)) and not isinstance(timeout, bool)


def test_oauth_client_timeout_resolves_to_floats(main_module) -> None:
    """Whatever HTTP library Authlib uses, the client's timeouts are floats."""
    client = main_module.oauth.keycloak._get_oauth_client()
    for field in ("connect", "read", "write", "pool"):
        assert isinstance(getattr(client.timeout, field), float), field


@pytest.mark.anyio
async def test_token_exchange_against_mocked_keycloak(main_module, mock_keycloak) -> None:
    """The authorization-code exchange used by /auth/callback must not raise.

    Uses main.py's OAuth registration unchanged (client_kwargs included);
    only the token URL points at the fake Keycloak.
    """
    token_url, received = mock_keycloak
    keycloak = main_module.oauth.keycloak

    with mock.patch.object(keycloak, "access_token_url", token_url):
        token = await keycloak.fetch_access_token(
            code="auth-code", redirect_uri="https://portal.karectl.test/auth/callback"
        )

    assert token["access_token"] == "access-token"
    assert len(received) == 1
    form = received[0]["form"]
    assert form["grant_type"] == ["authorization_code"]
    assert form["client_secret"] == ["portal-test-secret"]  # client_secret_post
