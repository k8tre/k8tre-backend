"""Shared objects must be single instances across the portal package.

Modules import shared names with ``from portal.x import name``. That is only
safe while nothing rebinds those names, so check that every such name in
every portal module is the very object its defining module holds (e.g.
active_user_sessions, the OAuth registry, the Kubernetes API clients).
"""

import ast
import importlib
import inspect
import pkgutil


def _top_level_definitions(module) -> set:
    names = set()
    for node in ast.parse(inspect.getsource(module)).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def test_imported_names_are_the_defining_modules_objects(main_module) -> None:
    package = importlib.import_module("portal")
    modules = {"portal": package}
    for info in pkgutil.walk_packages(package.__path__, prefix="portal."):
        modules[info.name] = importlib.import_module(info.name)

    defined_in = {}
    for mod_name, mod in modules.items():
        for name in _top_level_definitions(mod):
            defined_in.setdefault(name, []).append(mod_name)
    # Each router module has its own ``router``; any other name defined in two
    # modules would be a duplicated (no longer shared) object.
    duplicated = {n: m for n, m in defined_in.items() if len(m) > 1 and n != "router"}
    assert duplicated == {}
    owners = {name: mods[0] for name, mods in defined_in.items() if len(mods) == 1}

    checked = []
    for mod_name, mod in modules.items():
        for attr, value in vars(mod).items():
            owner = owners.get(attr)
            # Skip submodule attributes of packages (portal.clients.oauth the module).
            if owner and owner != mod_name and not inspect.ismodule(value):
                assert value is getattr(modules[owner], attr), f"{mod_name}.{attr}"
                checked.append(f"{mod_name}.{attr}")
    assert checked
