"""Shared fixtures: import the app without a cluster, Keycloak or real secrets."""

import base64
import importlib
import json
import os
from pathlib import Path
from unittest import mock

import itsdangerous
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

# Module that defines the FastAPI ``app`` object.
APP_MODULE = "portal.main"

DUMMY_ENV = {
    "JSON_SECRET_KEY": "00112233445566778899aabbccddeeff",
    "KEYCLOAK_CLIENT_ID": "portal-test",
    "KEYCLOAK_CLIENT_SECRET": "portal-test-secret",
    "KEYCLOAK_INTERNAL_URL": "http://keycloak.test",
    "KEYCLOAK_EXTERNAL_URL": "https://keycloak.test",
    "K8TRE_EXTERNAL_DOMAIN": "k8tre.test",
    "SESSION_SECRET": "portal-test-session-secret",
    "AUTH_SIG_SECRET": "portal-test-auth-sig-secret",
}

DUMMY_KUBECONFIG = """\
apiVersion: v1
kind: Config
clusters:
  - name: dummy
    cluster:
      server: https://127.0.0.1:6443
users:
  - name: dummy
    user:
      token: dummy-token
contexts:
  - name: dummy
    context:
      cluster: dummy
      user: dummy
current-context: dummy
"""


@pytest.fixture(scope="session")
def main_module():
    """Import the app module with dummy env vars and the kube config loaders stubbed out."""
    with (
        mock.patch.dict(os.environ, DUMMY_ENV),
        mock.patch("kubernetes.config.load_incluster_config"),
        mock.patch("kubernetes.config.load_kube_config"),
    ):
        # portal is installed into the venv by uv sync (editable), and finds
        # its templates and static files from its own location.
        yield importlib.import_module(APP_MODULE)


@pytest.fixture(scope="session")
def fastapi_app(main_module):
    return main_module.app


@pytest.fixture(scope="session")
def oauth(main_module):
    """The shared Authlib OAuth registry, as registered when the app was imported."""
    return importlib.import_module("portal.clients.oauth").oauth


@pytest.fixture
def dummy_kubeconfig(tmp_path) -> Path:
    path = tmp_path / "kubeconfig"
    path.write_text(DUMMY_KUBECONFIG)
    return path


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def session_cookie(**session) -> dict:
    """A Cookie header carrying a signed portal session."""
    data = base64.b64encode(json.dumps(session).encode())
    signed = itsdangerous.TimestampSigner(DUMMY_ENV["SESSION_SECRET"]).sign(data).decode()
    return {"Cookie": f"k8tre-session={signed}"}
