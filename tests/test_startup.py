"""Smoke tests for start-up behaviour.

The subprocess tests import the app in a fresh interpreter with a real
(dummy) kubeconfig and the real config loaders, so they cover import-time
behaviour: required env vars and the in-cluster -> kubeconfig fallback.
"""

import json
import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from conftest import APP_MODULE, DUMMY_ENV, REPO_ROOT

HEALTH_SCRIPT = f"""
import json
from fastapi.testclient import TestClient
from {APP_MODULE} import app
r = TestClient(app).get("/health")
print(json.dumps({{"status": r.status_code, "body": r.json()}}))
"""

EXPECTED_HEALTH = {"status": "healthy", "service": "karectl-portal"}


def _run(env_overrides: dict, script: str) -> subprocess.CompletedProcess:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", "/tmp"),
        **DUMMY_ENV,
        **env_overrides,
    }
    env = {k: v for k, v in env.items() if v is not None}
    return subprocess.run(
        [sys.executable, "-c", script],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_health_in_process(fastapi_app) -> None:
    response = TestClient(fastapi_app).get("/health")
    assert response.status_code == 200
    assert response.json() == EXPECTED_HEALTH


def test_app_imports_with_dummy_kubeconfig(dummy_kubeconfig) -> None:
    result = _run({"KUBECONFIG": str(dummy_kubeconfig)}, HEALTH_SCRIPT)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout.strip().splitlines()[-1])
    assert out == {"status": 200, "body": EXPECTED_HEALTH}


@pytest.mark.parametrize(
    "missing", ["JSON_SECRET_KEY", "KEYCLOAK_CLIENT_ID", "KEYCLOAK_CLIENT_SECRET"]
)
def test_import_fails_without_required_env(dummy_kubeconfig, missing) -> None:
    result = _run({"KUBECONFIG": str(dummy_kubeconfig), missing: None}, f"import {APP_MODULE}")
    assert result.returncode != 0
    assert f"KeyError: '{missing}'" in result.stderr


def test_import_fails_without_kube_config(tmp_path) -> None:
    result = _run({"KUBECONFIG": str(tmp_path / "does-not-exist")}, f"import {APP_MODULE}")
    assert result.returncode != 0
    assert "ConfigException" in result.stderr
