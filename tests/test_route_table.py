"""Characterisation tests: the app's routes, OpenAPI schema and wiring must not change.

The snapshots in tests/snapshots/ were generated from the original single-file
main.py. Regenerate them only for a deliberate change to the API surface:

    UPDATE_SNAPSHOTS=1 python -m pytest tests/test_route_table.py
"""

import importlib
import json
import os
from pathlib import Path

import pytest
from fastapi.routing import APIRoute, iter_route_contexts
from starlette.routing import Mount

SNAPSHOT_DIR = Path(__file__).resolve().parent / "snapshots"
UPDATE = os.environ.get("UPDATE_SNAPSHOTS") == "1"

REDACTED_KWARGS = {"secret_key"}

# Worked out here, not taken from the app, so the test checks the app's paths.
PACKAGE_DIR = Path(importlib.import_module("portal").__file__).resolve().parent


def _name(obj) -> str:
    """Unwrap FastAPI's DefaultPlaceholder and return a class/function name."""
    obj = getattr(obj, "value", obj)
    return getattr(obj, "__name__", repr(obj))


def _flat_routes(app):
    """Effective routes, looking through included routers.

    FastAPI (0.140 and later) keeps an included APIRouter as one lazy entry in app.routes;
    iter_route_contexts (what the OpenAPI generator uses) yields the
    effective route for each path operation, flat routes included.
    """
    return list(iter_route_contexts(app.routes))


def route_table(app) -> list:
    """Every route as a dict, sorted so the comparison ignores registration order."""
    entries = []
    for ctx in _flat_routes(app):
        route = ctx.original_route
        if isinstance(route, Mount):
            entries.append(
                {
                    "kind": "Mount",
                    "path": ctx.path,
                    "name": ctx.name,
                    "endpoint": type(route.app).__name__,
                }
            )
            continue
        entry = {
            "kind": type(route).__name__,
            "path": ctx.path,
            "methods": sorted(ctx.methods or []),
            "name": ctx.name,
            "endpoint": ctx.endpoint.__name__,
        }
        if isinstance(route, APIRoute):
            entry.update(
                {
                    "response_class": _name(ctx.response_class),
                    "status_code": ctx.status_code,
                    "include_in_schema": ctx.include_in_schema,
                    # dependencies=[Depends(...)] on the decorator
                    "dependencies": [_name(d.dependency) for d in ctx.dependencies],
                    # parameter-level Depends(...), e.g. user=Depends(require_user)
                    "param_dependencies": [_name(d.call) for d in ctx.dependant.dependencies],
                }
            )
        entries.append(entry)
    return sorted(entries, key=lambda e: (e["path"], e.get("methods", []), e["kind"]))


def _mount_directory(mount_app) -> str:
    """The directory a mount serves, relative to the portal package.

    The app passes an absolute, package-relative path; the snapshot holds the
    same "static" it held when the app used a working-directory-relative one.
    """
    directory = getattr(mount_app, "directory", None)
    if directory is None:
        return str(None)
    return Path(directory).relative_to(PACKAGE_DIR).as_posix()


def app_wiring(app) -> dict:
    """Middleware (order matters), mounts and exception handlers."""
    middleware = []
    for m in app.user_middleware:
        kwargs = {k: ("<redacted>" if k in REDACTED_KWARGS else v) for k, v in m.kwargs.items()}
        middleware.append({"cls": m.cls.__name__, "args": list(m.args), "kwargs": kwargs})
    mounts = [
        {
            "path": r.path,
            "name": r.name,
            "app": type(r.app).__name__,
            "directory": _mount_directory(r.app),
        }
        for r in app.routes
        if isinstance(r, Mount)
    ]
    handlers = {_name(exc): _name(handler) for exc, handler in app.exception_handlers.items()}
    return {"middleware": middleware, "mounts": mounts, "exception_handlers": handlers}


def _check_snapshot(name: str, actual) -> None:
    path = SNAPSHOT_DIR / name
    if UPDATE or not path.exists():
        if not UPDATE:
            pytest.fail(f"missing snapshot {path}; run with UPDATE_SNAPSHOTS=1 to create it")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(actual, indent=2, sort_keys=True) + "\n")
    expected = json.loads(path.read_text())
    assert actual == expected


def test_route_table_unchanged(fastapi_app) -> None:
    _check_snapshot("routes.json", route_table(fastapi_app))


def test_openapi_schema_unchanged(fastapi_app) -> None:
    # json round-trip normalises tuples etc.; dict comparison ignores path order.
    schema = json.loads(json.dumps(fastapi_app.openapi()))
    _check_snapshot("openapi.json", schema)


def test_app_wiring_unchanged(fastapi_app) -> None:
    # List equality: middleware order must match exactly.
    _check_snapshot("app_wiring.json", app_wiring(fastapi_app))
    # The snapshot records mount directories relative to the package, so check
    # the real ones too: absolute (not working-directory-relative) and present.
    for r in fastapi_app.routes:
        if isinstance(r, Mount) and getattr(r.app, "directory", None) is not None:
            directory = Path(r.app.directory)
            assert directory.is_absolute(), directory
            assert directory.is_dir(), directory


def _segments_overlap(a: str, b: str) -> bool:
    """True if some request path could match both path templates.

    All path parameters here use the default ``str`` convertor, which matches
    exactly one non-empty segment, so two templates overlap when they have the
    same number of segments and every segment pair is equal or a parameter.
    """
    sa, sb = a.strip("/").split("/"), b.strip("/").split("/")
    if len(sa) != len(sb):
        return False

    def is_param(seg: str) -> bool:
        return seg.startswith("{") and seg.endswith("}")

    return all(x == y or is_param(x) or is_param(y) for x, y in zip(sa, sb))


def test_no_two_routes_match_the_same_request(fastapi_app) -> None:
    """Keeps registration order irrelevant to routing."""
    contexts = _flat_routes(fastapi_app)
    routes = [c for c in contexts if not isinstance(c.original_route, Mount)]
    mounts = [c for c in contexts if isinstance(c.original_route, Mount)]
    assert len(routes) == 33 and len(mounts) == 1

    for route in routes:
        assert ":" not in route.path, f"non-default path convertor in {route.path}"

    overlaps = []
    for i, a in enumerate(routes):
        for b in routes[i + 1 :]:
            if set(a.methods or ()) & set(b.methods or ()) and _segments_overlap(a.path, b.path):
                overlaps.append((a.path, b.path))
    assert overlaps == []

    shadowed = [
        (m.path, r.path)
        for m in mounts
        for r in routes
        if r.path == m.path or r.path.startswith(m.path.rstrip("/") + "/")
    ]
    assert shadowed == []


def test_segments_overlap_helper() -> None:
    assert _segments_overlap("/vdi/{u}/{p}", "/vdi/status/{p}")
    assert _segments_overlap("/a/b", "/a/b")
    assert not _segments_overlap("/vdi", "/vdi/logout")
    assert not _segments_overlap("/api/vdi/status/{u}/{p}", "/api/vdi/connect/{u}/{p}")
