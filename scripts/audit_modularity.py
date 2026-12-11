"""Report production size candidates and check runtime dependencies on desktop UI."""

from __future__ import annotations

import argparse
import ast
from dataclasses import replace
from importlib.util import resolve_name
from pathlib import Path

if __package__:
    from . import audit_ui_modularity as ui
else:
    import audit_ui_modularity as ui


PRODUCTION = ui.REPO_ROOT / "src" / "transbridge"
DOMAIN_PACKAGES = {
    "ai_translator",
    "application",
    "config",
    "converter",
    "fileops",
    "fomod",
    "migrator",
    "paratranz",
    "parser",
    "persistence",
    "quality",
    "translation_memory",
    "writer",
}
STATIC_CATALOGS = {"parser/eet_number_unicode.py", "ui/shell/context_help_topics.py"}


def _import_targets(node: ast.Import | ast.ImportFrom, package: str):
    if isinstance(node, ast.Import):
        yield from (alias.name for alias in node.names)
    else:
        module = node.module or ""
        if node.level:
            module = resolve_name("." * node.level + module, package)
        yield module
        yield from (f"{module}.{alias.name}" for alias in node.names)


def audit_production(root: Path) -> list[ui.Finding]:
    findings = []
    ui_files = []
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root)
        rel = relative.as_posix()
        if relative.parts[0] == "ui":
            ui_files.append(path)
            continue
        source = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source, filename=rel)
        except SyntaxError as exc:
            findings.append(ui.Finding("syntax", rel, exc.lineno or 1, str(exc)))
            continue
        if rel not in STATIC_CATALOGS:
            findings.extend(ui.size_findings(tree, source, rel))
        domain = relative.parts[0] in DOMAIN_PACKAGES or rel == "smart_assistant/tools/tool_proofreader.py"
        if not domain and relative.parts[0] != "smart_assistant":
            continue
        package = ".".join(("transbridge", *relative.parts[:-1]))
        for node in ui.runtime_imports(tree):
            targets = _import_targets(node, package)
            target = next(
                (
                    name
                    for name in targets
                    if name == "transbridge.ui"
                    or name.startswith("transbridge.ui.")
                    or (domain and name.split(".")[0] == "PyQt6")
                    or name.startswith(("PyQt6.QtWidgets", "PyQt6.QtGui"))
                ),
                None,
            )
            if target:
                findings.append(ui.Finding("ui-dependency", rel, node.lineno, f"runtime import of {target}"))
    for finding in ui.audit_paths(ui_files, root=root / "ui"):
        rel = "ui/" + finding.path
        if rel not in STATIC_CATALOGS or finding.rule not in ui.SIZE_RULES:
            findings.append(replace(finding, path=rel))
    return sorted(findings, key=lambda item: (item.path, item.line, item.rule, item.message))


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    findings = audit_production(PRODUCTION)
    for finding in findings:
        print(f"{finding.path}:{finding.line}: {finding.rule}: {finding.message}")
    raise SystemExit(any(finding.rule not in ui.SIZE_RULES for finding in findings))
