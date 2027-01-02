"""The agent picker only launches supported clients. The workspace stays reusable."""

from uuid import uuid4

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon, QPalette
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QLineEdit, QPlainTextEdit, QToolButton, QWidget
import pytest

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from transbridge.ui.coordinators import agent_setup, agent_workspace, codex_launch
from transbridge.ui.shell.agent_connection_dialog import AgentConnectionDialog
from transbridge.ui.shell.tool_windows import ToolWindows


@pytest.fixture
def desktop(tmp_path, layout_app, monkeypatch):
    monkeypatch.setattr(agent_workspace, "documents_directory", lambda: tmp_path / "Jane's 文档")
    monkeypatch.setattr(agent_workspace, "location_directory", lambda: tmp_path / "settings")
    parent = QWidget()
    tools = ToolWindows(parent)
    launches = []
    monkeypatch.setattr(tools, "open_codex", lambda: launches.append("Codex"))
    try:
        yield parent, tools, launches
    finally:
        tools.dispose()
        parent.deleteLater()
        settle_layout(layout_app)


def _open(desktop):
    parent, tools, _ = desktop
    tools.connect_agent()
    tools.connect_agent()
    (dialog,) = [item for item in parent.findChildren(AgentConnectionDialog) if item.isVisible()]
    assert not dialog.isModal()
    return dialog


def test_agent_grid_with_themed_icons_and_no_copy_or_setup_controls(desktop, layout_app):
    dialog = _open(desktop)
    settle_layout(layout_app)
    assert not dialog.findChildren(QPlainTextEdit) and not dialog.findChildren(QLineEdit)
    grid = dialog.layout()
    expected = (
        ("Codex", "Claude Code", "Antigravity", "DeepSeek Harness"),
        ("OpenCode", "WorkBuddy", "Kimi Code", "GitHub Copilot"),
        ("Cursor", "TRAE", "Qwen Code", "Qoder"),
        ("MiMo Code", "MiniMax Code"),
    )
    assert grid.columnCount() == 4 and grid.rowCount() == 4 and grid.count() == 14
    buttons = []
    for row, names in enumerate(expected):
        cells = [grid.itemAtPosition(row, column).widget() for column in range(len(names))]
        assert tuple(b.text() for b in cells) == names
        buttons.extend(cells)
    assert len({b.width() for b in buttons}) == 1
    assert buttons[0].isEnabled() and buttons[0].focusPolicy() & Qt.FocusPolicy.TabFocus
    assert buttons[-2].x() == buttons[0].x() and buttons[-2].y() > buttons[0].y()
    logos = []
    for b in buttons:
        assert b.accessibleName() == b.text()
        assert b.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextUnderIcon
        assert b.fontMetrics().horizontalAdvance(b.text()) < b.width()
        assert not b.icon().isNull()
        mode = QIcon.Mode.Normal if b.isEnabled() else QIcon.Mode.Disabled
        image = b.icon().pixmap(b.iconSize(), 1.0, mode).toImage()
        logo = image.copy(21, 6, 42, 42)
        assert any(logo.pixelColor(x, y).alpha() for x in range(42) for y in range(42))
        assert logo not in logos, b.text()
        logos.append(logo)
    for b in buttons[1:]:
        assert not b.isEnabled() and "暂未支持" in b.accessibleDescription()
        lock = b.icon().pixmap(b.iconSize(), 1.0, QIcon.Mode.Disabled).toImage()
        assert lock.pixelColor(72, 53).alpha() > 0
        QTest.mouseClick(b, Qt.MouseButton.LeftButton)
        b.click()
    assert dialog.isVisible() and not desktop[2]
    assert agent_workspace.initialized_workspace() is None
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert not dialog.isVisible() and not desktop[2]


@pytest.mark.parametrize("key", [None, Qt.Key.Key_Return, Qt.Key.Key_Space])
def test_launch_codex_once_and_dismiss_the_picker(desktop, key, layout_app):
    dialog = _open(desktop)
    button = next(b for b in dialog.findChildren(QToolButton) if b.isEnabled())
    button.setFocus()
    settle_layout(layout_app)
    if key is None:
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    else:
        QTest.keyClick(button, key)
    assert not dialog.isVisible()
    assert desktop[2] == ["Codex"]
    _open(desktop).reject()
    assert desktop[2] == ["Codex"]


def test_picker_repaints_on_palette_change(desktop, layout_app):
    dialog = _open(desktop)
    settle_layout(layout_app)
    button = dialog.findChild(QToolButton)
    original = button.icon().cacheKey()
    palette = dialog.palette()
    palette.setColor(QPalette.ColorRole.Link, Qt.GlobalColor.green)
    dialog.setPalette(palette)
    settle_layout(layout_app)
    assert button.icon().cacheKey() != original


@pytest.mark.parametrize("ending", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_codex_and_shared_setup_upgrade_exact_default_only_and_reuse_references(desktop, ending):
    original = codex_launch.prepare_launch("project a", uuid4().hex, "Project A")
    path = original.directory / "AGENTS.md"
    current = path.read_text(encoding="utf-8").replace("\n", ending)
    assert "click **Open in Codex**" in current
    old = current.replace(
        "ask the user to click **Open in Codex** in TB once.",
        "ask the user to choose **View > Connect External Agent** or **Open in Codex** in TB.",
    )
    knowledge = original.directory / agent_workspace.project_knowledge_path("project a")
    (knowledge / "note.md").write_bytes(b"personal")
    path.write_bytes(old.encode())
    workspace = agent_setup.prepare_workspace("project a")
    assert workspace.directory == original.directory and workspace.knowledge == knowledge
    assert (knowledge / "note.md").read_bytes() == b"personal"
    assert path.read_bytes() == current.encode()
    path.write_bytes(old.encode() + b"personal")
    assert agent_setup.prepare_workspace().directory == original.directory
    assert path.read_bytes() == old.encode() + b"personal"
