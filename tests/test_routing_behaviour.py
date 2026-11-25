"""Characterisation: how requests are routed and answered, end to end.

Each request goes through the real app: middleware, router matching (404,
405, trailing-slash redirect), dependencies, the custom exception handler and
the templates. Only requests that need no Keycloak or Kubernetes call are
used. The expected responses in tests/snapshots/responses.json were recorded
from the original single-file main.py (UPDATE_SNAPSHOTS=1 regenerates them).
"""

import hashlib
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

SNAPSHOT = Path(__file__).resolve().parent / "snapshots" / "responses.json"
UPDATE = os.environ.get("UPDATE_SNAPSHOTS") == "1"

REQUESTS = [
    ("GET", "/health", {}),
    ("GET", "/health/", {}),                      # trailing-slash redirect
    ("DELETE", "/health", {}),                    # 405
    ("GET", "/no-such-route", {}),                # 404
    ("POST", "/login", {}),                       # 405, OPTIONS+GET exist
    ("OPTIONS", "/login", {}),                    # 204
    ("GET", "/", {}),                             # login page, no session
    ("GET", "/logged-out", {}),
    ("GET", "/static/favicon.png", {}),
    ("GET", "/projects", {}),                     # require_user -> 401 error page
    ("GET", "/projects/p1/apps", {}),
    ("GET", "/launch/p1/jupyter", {}),
    ("GET", "/api/projects", {}),
    ("GET", "/api/projects/p1/apps", {}),
    ("GET", "/vdi", {}),
    ("GET", "/vdi/status/alice/p1", {}),
    ("GET", "/api/vdi/status/alice/p1", {}),
    ("GET", "/api/vdi/connect/alice/p1", {}),
    ("POST", "/shutdown-vdi", {}),
    ("GET", "/internal/projects", {}),            # verify_internal_token -> 401
    ("GET", "/internal/projects/p1/profiles", {"headers": {"Authorization": "Basic x"}}),
    ("GET", "/auth/sso", {}),                     # 422, missing query params
    ("GET", "/auth/sso?token=t&project=Bad_Project", {}),  # 400 invalid project
    ("GET", "/auth/validate?orig=/hub/static/app.css", {}),  # static allowlist -> 200
    ("GET", "/auth/validate?orig=/guacamole/api/languages", {}),
    ("POST", "/api/cleanup-session", {}),         # no X-Auth-User
    ("GET", "/api/refresh-token?current_token=bad&project=p1&user=u", {}),
    ("GET", "/api/refresh-token", {}),            # 422
    ("POST", "/api/vdi/refresh-token", {}),       # 422
    ("GET", "/api/context", {}),                  # verify_token -> 401 error page
    ("GET", "/vdi/logout", {}),                   # no session -> redirect to login
]

KEPT_HEADERS = ("content-type", "location", "allow")


def _record(response) -> dict:
    headers = {k: response.headers[k] for k in KEPT_HEADERS if k in response.headers}
    cookies = sorted(
        v.split("=", 1)[0] for k, v in response.headers.multi_items() if k == "set-cookie"
    )
    content_type = response.headers.get("content-type", "")
    if content_type.startswith("application/json"):
        body = response.json()
    elif content_type.startswith("text/"):
        body = response.text
    else:
        body = "sha256:" + hashlib.sha256(response.content).hexdigest()
    return {"status": response.status_code, "headers": headers, "set_cookie": cookies, "body": body}


@pytest.fixture(scope="module")
def recorded(fastapi_app):
    client = TestClient(fastapi_app, follow_redirects=False)
    return {
        f"{method} {url}": _record(client.request(method, url, **kwargs))
        for method, url, kwargs in REQUESTS
    }


def test_responses_unchanged(recorded) -> None:
    if UPDATE:
        SNAPSHOT.write_text(json.dumps(recorded, indent=2, sort_keys=True) + "\n")
    expected = json.loads(SNAPSHOT.read_text())
    assert recorded == expected
