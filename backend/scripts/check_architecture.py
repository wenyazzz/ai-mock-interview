"""Check module ownership and dependency direction without importing application code."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
SQL_CALLS = {"select", "update", "insert", "delete", "text"}
DATA_CALLS = {"execute", "scalar", "scalars", "get", "add", "add_all", "delete", "refresh"}
OLD_PACKAGES = {"services", "models", "engine", "llm", "speech", "schemas", "api"}


def inspect(root: Path) -> list[str]:
    problems: list[str] = []
    graph: dict[str, set[str]] = {}
    model_owner: dict[str, str] = {}
    files = list(root.rglob("*.py"))
    for path in files:
        relative = path.relative_to(root)
        if len(relative.parts) >= 3 and relative.parts[0] == "modules" and path.name == "models.py":
            for node in ast.parse(path.read_text()).body:
                if isinstance(node, ast.ClassDef):
                    model_owner[node.name] = relative.parts[1]
    for legacy in OLD_PACKAGES:
        if (root / legacy).exists():
            problems.append(f"app/{legacy}: obsolete package remains")
    for path in files:
        relative = path.relative_to(root)
        owner = (
            relative.parts[1]
            if len(relative.parts) >= 3 and relative.parts[0] == "modules"
            else None
        )
        public_base = relative.parts[0] in {"core", "integrations"}
        is_router = path.name.endswith("router.py") or path.name == "transport.py"
        is_repository = path.name.endswith("repository.py")
        service_layer = (
            owner is not None
            and not is_router
            and not is_repository
            and path.name not in {"models.py", "schemas.py", "speech_schemas.py"}
        )
        tree = ast.parse(path.read_text())
        if owner:
            graph.setdefault(owner, set())
        for node in ast.walk(tree):
            source = f"{relative}:{getattr(node, 'lineno', 1)}"
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                imports = (
                    [alias.name for alias in node.names]
                    if isinstance(node, ast.Import)
                    else [node.module or ""]
                )
                for name in imports:
                    parts = name.split(".")
                    if name.startswith("app.") and len(parts) > 1 and parts[1] in OLD_PACKAGES:
                        problems.append(f"{source}: imports obsolete {name}")
                    if public_base and name.startswith(
                        ("app.modules", "app.model_registry", "app.bootstrap", "app.main")
                    ):
                        problems.append(f"{source}: public infrastructure imports business {name}")
                    if name.startswith("app.modules.") and len(parts) >= 3:
                        target = parts[2]
                        if owner and target != owner:
                            graph[owner].add(target)
                            allowed = len(parts) >= 4 and parts[3] == "service"
                            allowed |= (
                                len(parts) == 3
                                and isinstance(node, ast.ImportFrom)
                                and all(alias.name == "service" for alias in node.names)
                            )
                            allowed |= is_repository and len(parts) >= 4 and parts[3] == "models"
                            if not allowed:
                                problems.append(
                                    f"{source}: cross-module import bypasses service: {name}"
                                )
                    if service_layer and name.startswith(("fastapi", "starlette")):
                        problems.append(f"{source}: business layer imports HTTP framework")
                    if is_router and name.endswith("repository"):
                        problems.append(f"{source}: router bypasses service")
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Name) and node.func.id in SQL_CALLS:
                if owner and not is_repository and path.name != "models.py":
                    problems.append(f"{source}: SQL expression outside repository")
                if (
                    is_repository
                    and node.func.id in {"update", "insert", "delete"}
                    and node.args
                    and isinstance(node.args[0], ast.Name)
                ):
                    target = model_owner.get(node.args[0].id)
                    if target and target != owner:
                        problems.append(
                            f"{source}: repository writes another module's {node.args[0].id}"
                        )
            if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                if (
                    owner
                    and not is_repository
                    and node.func.value.id == "db"
                    and node.func.attr in DATA_CALLS
                ):
                    problems.append(f"{source}: database access outside repository")
                if (
                    owner
                    and node.func.value.id in {"os", "environ"}
                    and node.func.attr in {"getenv", "get"}
                ):
                    problems.append(f"{source}: configuration bypasses core.config")
            if (
                owner
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Attribute)
                and isinstance(node.func.value.value, ast.Name)
                and node.func.value.value.id == "os"
                and node.func.value.attr == "environ"
            ):
                problems.append(f"{source}: configuration bypasses core.config")
    visited: set[str] = set()
    active: list[str] = []

    def visit(module: str) -> None:
        if module in active:
            problems.append(
                "dependency cycle: " + " -> ".join(active[active.index(module) :] + [module])
            )
            return
        if module in visited:
            return
        active.append(module)
        for dependency in sorted(graph.get(module, set())):
            visit(dependency)
        active.pop()
        visited.add(module)

    for module in sorted(graph):
        visit(module)
    return problems


if __name__ == "__main__":
    findings = inspect(APP)
    if findings:
        print("\n".join(findings))
        sys.exit(1)
    print(
        "Architecture checks passed: module boundaries, acyclic dependencies, SQL/HTTP layers, configuration and public infrastructure."
    )
