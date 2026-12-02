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


ASSETS_SCRIPT = f"""
import json
from fastapi.testclient import TestClient
from {APP_MODULE} import app
c = TestClient(app)
print(json.dumps({{
    p: [r.status_code, r.headers["content-type"], len(r.content)]
    for p in ("/", "/static/css/bootstrap.min.css")
    for r in [c.get(p)]
}}))
"""


def _run(env_overrides: dict, script: str, cwd=REPO_ROOT) -> subprocess.CompletedProcess:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", "/tmp"),
        **DUMMY_ENV,
        **env_overrides,
    }
    env = {k: v for k, v in env.items() if v is not None}
    return subprocess.run(
        [sys.executable, "-c", script],
        cwd=cwd,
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
    "missing",
    [
        "JSON_SECRET_KEY",
        "SESSION_SECRET",
        "AUTH_SIG_SECRET",
        "KEYCLOAK_CLIENT_ID",
        "KEYCLOAK_CLIENT_SECRET",
    ],
)
def test_import_fails_without_required_env(dummy_kubeconfig, missing) -> None:
    result = _run({"KUBECONFIG": str(dummy_kubeconfig), missing: None}, f"import {APP_MODULE}")
    assert result.returncode != 0
    assert f"KeyError: '{missing}'" in result.stderr


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("SESSION_SECRET", ""),
        ("SESSION_SECRET", "dev-secret-key"),
        ("AUTH_SIG_SECRET", ""),
        ("AUTH_SIG_SECRET", "change-me"),
    ],
)
def test_import_fails_with_empty_or_default_secret(dummy_kubeconfig, name, value) -> None:
    result = _run({"KUBECONFIG": str(dummy_kubeconfig), name: value}, f"import {APP_MODULE}")
    assert result.returncode != 0
    assert f"RuntimeError: {name} is empty or a known default value" in result.stderr


def test_import_fails_without_kube_config(tmp_path) -> None:
    result = _run({"KUBECONFIG": str(tmp_path / "does-not-exist")}, f"import {APP_MODULE}")
    assert result.returncode != 0
    assert "ConfigException" in result.stderr


def test_assets_do_not_depend_on_the_working_directory(dummy_kubeconfig, tmp_path) -> None:
    # tmp_path has no templates/ or static/: the app must find its own.
    result = _run({"KUBECONFIG": str(dummy_kubeconfig)}, ASSETS_SCRIPT, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout.strip().splitlines()[-1])
    css = REPO_ROOT / "src" / "portal" / "static" / "css" / "bootstrap.min.css"
    assert out["/"][:2] == [200, "text/html; charset=utf-8"]
    assert out["/"][2] > 0
    assert out["/static/css/bootstrap.min.css"] == [
        200,
        "text/css; charset=utf-8",
        css.stat().st_size,
    ]


SESSION_COOKIE_SCRIPT = f"""
from fastapi.testclient import TestClient
from {APP_MODULE} import app
print(TestClient(app, follow_redirects=False).get("/login").headers["set-cookie"])
"""


@pytest.mark.parametrize(("value", "secure"), [(None, True), ("true", True), ("false", False)])
def test_session_https_only(dummy_kubeconfig, value, secure) -> None:
    env = {"KUBECONFIG": str(dummy_kubeconfig), "SESSION_HTTPS_ONLY": value}
    result = _run(env, SESSION_COOKIE_SCRIPT)
    assert result.returncode == 0, result.stderr
    assert ("; secure" in result.stdout.lower()) is secure
