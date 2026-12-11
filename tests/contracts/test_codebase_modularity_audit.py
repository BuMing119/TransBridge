from scripts.audit_modularity import audit_production


def test_runtime_ui_imports_in_domain_or_report_consumer_are_reported(tmp_path):
    domain = tmp_path / "application"
    proofreader = tmp_path / "smart_assistant" / "tools" / "tool_proofreader.py"
    domain.mkdir()
    proofreader.parent.mkdir(parents=True)
    (domain / "report.py").write_text(
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n    from transbridge.ui import Foo\n"
        "def render():\n    from .. import ui\n",
        encoding="utf-8",
    )
    proofreader.write_text("from PyQt6.QtCore import QObject\n", encoding="utf-8")
    (tmp_path / "entrypoint.py").write_text("from transbridge.ui import app\n", encoding="utf-8")
    assert [(item.path, item.line, item.rule) for item in audit_production(tmp_path)] == [
        ("application/report.py", 5, "ui-dependency"),
        ("smart_assistant/tools/tool_proofreader.py", 1, "ui-dependency"),
    ]


def test_assistant_commands_and_translation_rules_cannot_import_desktop_views(tmp_path):
    tools = tmp_path / "smart_assistant" / "tools"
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
        ("smart_assistant/tools/open.py", 3),
        ("smart_assistant/tools/open.py", 5),
    ]
