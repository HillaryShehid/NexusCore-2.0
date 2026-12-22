"""Print how many unique API paths the backend code defines.

This is a standard-library static reader of the FastAPI routers, used at
frontend build time so the expected route count is never typed by hand.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "app" / "api"
MAIN_FILE = ROOT / "app" / "main.py"
ROUTE_METHODS = {
    "get",
    "post",
    "put",
    "patch",
    "delete",
    "head",
    "options",
    "trace",
    "api_route",
}


def _router_prefix(call: ast.Call) -> str | None:
    function = call.func
    name = (
        function.id
        if isinstance(function, ast.Name)
        else function.attr
        if isinstance(function, ast.Attribute)
        else ""
    )
    if name != "APIRouter":
        return None
    for keyword in call.keywords:
        if (
            keyword.arg == "prefix"
            and isinstance(keyword.value, ast.Constant)
            and isinstance(keyword.value.value, str)
        ):
            return keyword.value.value
    return ""


def _read_module(path: Path) -> dict[str, object]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    routers: dict[str, str] = {}
    routes: list[tuple[str, str]] = []
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Call)
        ):
            prefix = _router_prefix(node.value)
            if prefix is not None:
                routers[node.targets[0].id] = prefix
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and isinstance(decorator.func.value, ast.Name)
                and decorator.func.attr in ROUTE_METHODS
            ):
                continue
            if (
                decorator.args
                and isinstance(decorator.args[0], ast.Constant)
                and isinstance(decorator.args[0].value, str)
            ):
                routes.append((decorator.func.value.id, decorator.args[0].value))
    return {"routers": routers, "routes": routes}


def count_api_paths() -> int:
    modules = {
        f"app.api.{path.stem}": _read_module(path)
        for path in sorted(API_DIR.glob("*.py"))
    }
    main_tree = ast.parse(MAIN_FILE.read_text(encoding="utf-8"))
    imports: dict[str, tuple[str, str]] = {}
    for node in main_tree.body:
        if not (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.startswith("app.api")
        ):
            continue
        for alias in node.names:
            imports[alias.asname or alias.name] = (node.module, alias.name)

    paths: set[str] = set()
    for node in ast.walk(main_tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "include_router"
            and node.args
            and isinstance(node.args[0], ast.Name)
        ):
            continue
        local = node.args[0].id
        if local not in imports:
            continue
        include_prefix = ""
        for keyword in node.keywords:
            if (
                keyword.arg == "prefix"
                and isinstance(keyword.value, ast.Constant)
                and isinstance(keyword.value.value, str)
            ):
                include_prefix = keyword.value.value
        module_name, variable = imports[local]
        module = modules.get(module_name)
        if not module:
            continue
        routers = module["routers"]
        routes = module["routes"]
        if not isinstance(routers, dict) or not isinstance(routes, list):
            continue
        if variable not in routers:
            continue
        router_prefix = routers[variable]
        for router_name, route_path in routes:
            if router_name != variable:
                continue
            full = f"{include_prefix}{router_prefix}{route_path}" or "/"
            paths.add(full)
    return len(paths)


if __name__ == "__main__":
    print(count_api_paths())
