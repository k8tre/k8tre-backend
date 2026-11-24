"""Shared fixtures: import main.py without a cluster, Keycloak or real secrets."""

import importlib
import os
import sys
from pathlib import Path
from unittest import mock

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

DUMMY_ENV = {
    "JSON_SECRET_KEY": "00112233445566778899aabbccddeeff",
    "KEYCLOAK_CLIENT_ID": "portal-test",
    "KEYCLOAK_CLIENT_SECRET": "portal-test-secret",
    "KEYCLOAK_INTERNAL_URL": "http://keycloak.test",
    "KEYCLOAK_EXTERNAL_URL": "https://keycloak.test",
    "KARECTL_EXTERNAL_DOMAIN": "karectl.test",
}


@pytest.fixture(scope="session")
def main_module():
    """Import main.py with dummy env vars and the kube config loaders stubbed out."""
    with mock.patch.dict(os.environ, DUMMY_ENV), \
            mock.patch("kubernetes.config.load_incluster_config"), \
            mock.patch("kubernetes.config.load_kube_config"):
        # main.py mounts "static" and "templates" relative to the working dir.
        cwd = os.getcwd()
        os.chdir(REPO_ROOT)
        sys.path.insert(0, str(REPO_ROOT))
        try:
            yield importlib.import_module("main")
        finally:
            sys.path.remove(str(REPO_ROOT))
            os.chdir(cwd)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
