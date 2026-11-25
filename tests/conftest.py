"""Shared fixtures: import the app without a cluster, Keycloak or real secrets."""

import importlib
import os
import sys
from pathlib import Path
from unittest import mock

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

# Module that defines the FastAPI ``app`` object.
APP_MODULE = "app.main"

DUMMY_ENV = {
    "JSON_SECRET_KEY": "00112233445566778899aabbccddeeff",
    "KEYCLOAK_CLIENT_ID": "portal-test",
    "KEYCLOAK_CLIENT_SECRET": "portal-test-secret",
    "KEYCLOAK_INTERNAL_URL": "http://keycloak.test",
    "KEYCLOAK_EXTERNAL_URL": "https://keycloak.test",
    "KARECTL_EXTERNAL_DOMAIN": "karectl.test",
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
    with mock.patch.dict(os.environ, DUMMY_ENV), \
            mock.patch("kubernetes.config.load_incluster_config"), \
            mock.patch("kubernetes.config.load_kube_config"):
        # The app mounts "static" and "templates" relative to the working dir.
        cwd = os.getcwd()
        os.chdir(REPO_ROOT)
        sys.path.insert(0, str(REPO_ROOT))
        try:
            yield importlib.import_module(APP_MODULE)
        finally:
            sys.path.remove(str(REPO_ROOT))
            os.chdir(cwd)


@pytest.fixture(scope="session")
def fastapi_app(main_module):
    return main_module.app


@pytest.fixture(scope="session")
def oauth(main_module):
    """The shared Authlib OAuth registry, as registered when the app was imported."""
    return importlib.import_module("app.clients.oauth").oauth


@pytest.fixture
def dummy_kubeconfig(tmp_path) -> Path:
    path = tmp_path / "kubeconfig"
    path.write_text(DUMMY_KUBECONFIG)
    return path


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
