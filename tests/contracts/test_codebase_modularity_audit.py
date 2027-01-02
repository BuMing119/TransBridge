from scripts.audit_modularity import audit_production


def test_runtime_ui_imports_in_domain_or_report_consumer_are_reported(tmp_path):
    domain = tmp_path / "application"
    reports = tmp_path / "desktop_actions" / "reports.py"
    domain.mkdir()
    reports.parent.mkdir(parents=True)
    (domain / "report.py").write_text(
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n    from transbridge.ui import Foo\n"
        "def render():\n    from .. import ui\n",
        encoding="utf-8",
    )
    reports.write_text("from PyQt6.QtCore import QObject\n", encoding="utf-8")
    (tmp_path / "entrypoint.py").write_text("from transbridge.ui import app\n", encoding="utf-8")
    assert [(item.path, item.line, item.rule) for item in audit_production(tmp_path)] == [
        ("application/report.py", 5, "ui-dependency"),
        ("desktop_actions/reports.py", 1, "ui-dependency"),
    ]


def test_desktop_commands_and_translation_rules_cannot_import_desktop_views(tmp_path):
    tools = tmp_path / "desktop_actions" / "execution"
    tools.mkdir(parents=True)
    (tools / "open.py").write_text(
        "from PyQt6.QtCore import QThread\n"
        "def capture():\n    from ...ui import context\n"
        "def show():\n    from PyQt6 import QtWidgets\n",
        encoding="utf-8",
    )
    translator = tmp_path / "ai_translator"
    translator.mkdir()
    (translator / "review.py").write_text("from PyQt6.QtCore import QObject\n", encoding="utf-8")
    assert [(item.path, item.line) for item in audit_production(tmp_path)] == [
        ("ai_translator/review.py", 1),
        ("desktop_actions/execution/open.py", 1),
        ("desktop_actions/execution/open.py", 3),
        ("desktop_actions/execution/open.py", 5),
    ]
