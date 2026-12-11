"""Report UI size review candidates and flag structural dependency violations."""

from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
UI_ROOT = REPO_ROOT / "src" / "transbridge" / "ui"
SIZE_RULES = {"module-size", "review-module-size", "class-methods", "review-class-methods"}


@dataclass(frozen=True, slots=True)
class Finding:
    rule: str
    path: str
    line: int
    message: str


@dataclass(frozen=True, slots=True)
class Exemption:
    path: str
    rules: frozenset[str]
    owner: str
    reason: str
    expires_when: str


EXEMPTIONS = (
    Exemption(
        "workbench/step1.py",
        frozenset({"review-module-size"}),
        "FR25-S04 Source/Parse owner",
        "compatibility facade still composes the existing source form while parsing lives in ParsePresenter",
        "FR24 shared form components replace the remaining widget construction",
    ),
    Exemption(
        "workbench/step2.py",
        frozenset({"review-module-size", "review-class-methods"}),
        "FR25-S04 table owner",
        "incremental table compatibility facade retains public filters, edit, locate and render-generation orchestration",
        "a projection-backed table model replaces the QTableWidget compatibility facade",
    ),
    Exemption(
        "workbench/cards/download_card.py",
        frozenset({"review-module-size"}),
        "FR25-S04 operation-card owner",
        "download card keeps legacy batch/download validation while execution is delegated through the card presenter",
        "download validation moves to the application command adapter",
    ),
    Exemption(
        "workbench/cards/upload_views.py",
        frozenset({"review-module-size"}),
        "FR25-S04 operation-card owner",
        "two compatibility upload dialogs share one cohesive form module and contain no execution ownership",
        "FR24 shared form components split the two dialog layouts",
    ),
    Exemption(
        "context.py",
        frozenset({"class-methods", "review-module-size", "review-class-methods"}),
        "ADR-018 compatibility owner",
        "public projection/legacy facade; new presenters use narrow feature ports",
        "all legacy AppContext consumers pass the ADR-018 retirement gate",
    ),
)


def _root_name(node: ast.AST) -> str | None:
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _relative(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _feature(module: str) -> str:
    parts = module.split(".")
    try:
        index = parts.index("ui")
    except ValueError:
        return ""
    tail = parts[index + 1 :]
    if not tail:
        return ""
    if tail[0] == "tools" and len(tail) > 1:
        return f"tools/{tail[1]}"
    return tail[0]


def _module_for_path(path: Path, root: Path) -> str:
    rel = path.resolve().relative_to(root.resolve()).with_suffix("")
    parts = rel.parts[:-1] if path.name == "__init__.py" else rel.parts
    return ".".join(("transbridge", "ui", *parts))


def size_findings(tree: ast.Module, source: str, rel: str) -> list[Finding]:
    findings: list[Finding] = []
    line_count = len(source.splitlines())
    if line_count > 700:
        findings.append(Finding("module-size", rel, 1, f"{line_count} physical lines; review module responsibilities"))
    elif line_count > 500:
        findings.append(Finding("review-module-size", rel, 1, f"{line_count} physical lines exceeds review target 500"))

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            method_count = sum(isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) for child in node.body)
            if method_count > 40:
                findings.append(
                    Finding(
                        "class-methods",
                        rel,
                        node.lineno,
                        f"class {node.name} has {method_count} methods; review class responsibilities",
                    )
                )
            elif method_count > 30:
                findings.append(
                    Finding(
                        "review-class-methods",
                        rel,
                        node.lineno,
                        f"class {node.name} has {method_count} methods; review target is 30",
                    )
                )

    return findings


def audit_file(path: Path, *, root: Path = UI_ROOT) -> list[Finding]:
    rel = _relative(path, root)
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as error:
        return [Finding("syntax", rel, error.lineno or 1, str(error))]

    findings = size_findings(tree, source, rel)

    current_feature = _feature(_module_for_path(path, root))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in {
            "_find_main_window",
            "_find_panel",
        }:
            findings.append(Finding("parent-lookup", rel, node.lineno, f"implicit UI lookup {node.name} is forbidden"))
        if isinstance(node, ast.While) and any(
            isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute) and child.func.attr == "parent"
            for child in ast.walk(node)
        ):
            findings.append(Finding("parent-lookup", rel, node.lineno, "walking QObject parents is forbidden"))
        if isinstance(node, ast.Attribute) and node.attr.startswith("_") and not node.attr.startswith("__"):
            owner = node.value
            if isinstance(owner, ast.Attribute) and _root_name(owner) == "self":
                if owner.attr.startswith("_"):
                    findings.append(
                        Finding(
                            "private-component-access",
                            rel,
                            node.lineno,
                            f"accesses collaborator private member {node.attr}",
                        )
                    )
                elif owner.attr in {"host", "preview", "view", "window", "panel", "table"}:
                    findings.append(
                        Finding(
                            "private-host-access", rel, node.lineno, f"accesses {owner.attr} private member {node.attr}"
                        )
                    )
            if (
                isinstance(owner, ast.Call)
                and isinstance(owner.func, ast.Attribute)
                and owner.func.attr == "parent"
                and isinstance(owner.func.value, ast.Name)
                and owner.func.value.id == "self"
            ):
                findings.append(
                    Finding("private-host-access", rel, node.lineno, f"accesses parent private member {node.attr}")
                )
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("transbridge.ui"):
            imported_feature = _feature(node.module)
            if imported_feature and imported_feature != current_feature:
                for alias in node.names:
                    if alias.name.startswith("_"):
                        findings.append(
                            Finding(
                                "private-cross-feature-import",
                                rel,
                                node.lineno,
                                f"imports private symbol {alias.name} from {node.module}",
                            )
                        )
        if isinstance(node, (ast.Import, ast.ImportFrom)) and (path.stem.endswith("_view") or path.stem == "view"):
            modules = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for module in modules:
                if module.startswith(("transbridge.infra", "transbridge.persistence")):
                    findings.append(
                        Finding("view-infra-import", rel, node.lineno, f"View imports infrastructure module {module}")
                    )
    for node in tree.body:
        value = node.value if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
        if isinstance(value, ast.Call):
            name = (
                value.func.attr
                if isinstance(value.func, ast.Attribute)
                else (value.func.id if isinstance(value.func, ast.Name) else "")
            )
            if name == "QTimer" or name.endswith(("Widget", "Window", "Dialog", "Application")):
                findings.append(
                    Finding(
                        "module-ui-singleton",
                        rel,
                        node.lineno,
                        f"module-level mutable UI object {name} requires an explicit composition owner",
                    )
                )
    return findings


def runtime_imports(tree: ast.Module):
    """Include lazy imports, skipping branches guarded by typing.TYPE_CHECKING."""
    pending = list(tree.body)
    while pending:
        node = pending.pop()
        if isinstance(node, ast.If):
            test = node.test
            if (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
                isinstance(test, ast.Attribute)
                and isinstance(test.value, ast.Name)
                and test.value.id == "typing"
                and test.attr == "TYPE_CHECKING"
            ):
                pending.extend(node.orelse)
                continue
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node
        else:
            pending.extend(ast.iter_child_nodes(node))


def _imported_ui_modules(path: Path, *, root: Path) -> set[str]:
    module = _module_for_path(path, root)
    package = module if path.name == "__init__.py" else module.rsplit(".", 1)[0]
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imported: set[str] = set()
    for node in runtime_imports(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names if alias.name.startswith("transbridge.ui"))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")
                if node.level > 1:
                    base = base[: -(node.level - 1)]
                target = ".".join([*base, *(node.module or "").split(".")]).rstrip(".")
            else:
                target = node.module or ""
            if target.startswith("transbridge.ui"):
                # Importing from the current package inside its __init__ does
                # not create an edge from the package back to itself.
                if target != module or path.name != "__init__.py":
                    imported.add(target)
                imported.update(f"{target}.{alias.name}" for alias in node.names)
    return imported


def _cycle_findings(paths: list[Path], *, root: Path) -> list[Finding]:
    modules = {_module_for_path(path, root): path for path in paths}
    graph = {
        module: {target for target in _imported_ui_modules(path, root=root) if target in modules}
        for module, path in modules.items()
    }
    # Kosaraju: one finding per internal edge of a strongly connected component.
    # This also exposes a new edge between two modules already in a cycle.
    visited = set()
    finishing = []
    for module in graph:
        stack = [(module, False)]
        while stack:
            current, finished = stack.pop()
            if finished:
                finishing.append(current)
            elif current not in visited:
                visited.add(current)
                stack.append((current, True))
                stack.extend((target, False) for target in graph[current])

    reverse = {module: set() for module in graph}
    for module, targets in graph.items():
        for target in targets:
            reverse[target].add(module)
    assigned = set()
    findings = []
    for module in reversed(finishing):
        if module in assigned:
            continue
        component = {module}
        pending = [module]
        while pending:
            for source in reverse[pending.pop()] - assigned - component:
                component.add(source)
                pending.append(source)
        assigned.update(component)
        for source in component:
            for target in graph[source] & component:
                findings.append(Finding("import-cycle", _relative(modules[source], root), 1, f"{source} -> {target}"))
    return findings


def _is_exempt(finding: Finding) -> bool:
    return any(item.path == finding.path and finding.rule in item.rules for item in EXEMPTIONS)


def audit_paths(paths: list[Path], *, root: Path = UI_ROOT, include_exempt: bool = False) -> list[Finding]:
    findings = []
    parsed = []
    for path in sorted(set(paths)):
        local = audit_file(path, root=root)
        findings.extend(local)
        if not any(finding.rule == "syntax" for finding in local):
            parsed.append(path)
    findings.extend(_cycle_findings(parsed, root=root))
    findings.sort(key=lambda finding: (finding.path, finding.line, finding.rule, finding.message))
    if include_exempt:
        return findings
    return [finding for finding in findings if not _is_exempt(finding)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", type=Path, help="Python files/directories; defaults to the UI tree")
    parser.add_argument("--include-exempt", action="store_true", help="also report registered baseline exemptions")
    args = parser.parse_args(argv)
    selected = args.paths or [UI_ROOT]
    files: list[Path] = []
    for selected_path in selected:
        resolved = selected_path if selected_path.is_absolute() else REPO_ROOT / selected_path
        files.extend(resolved.rglob("*.py") if resolved.is_dir() else [resolved])
    findings = audit_paths(files, root=UI_ROOT, include_exempt=args.include_exempt)
    for finding in findings:
        print(f"{finding.path}:{finding.line}: {finding.rule}: {finding.message}")
    return int(any(finding.rule not in SIZE_RULES for finding in findings))


if __name__ == "__main__":
    sys.exit(main())
