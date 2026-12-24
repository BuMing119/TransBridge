"""Investigation rows keep stable identity and keyboard access through layout changes."""

from dataclasses import replace

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
import pytest

from transbridge.application.assistant_requests.models import (
    AssistantExecutionRef,
    Delegation,
    ExecutionDispatch,
    RequestItem,
    UserRequest,
)
from transbridge.ui.tools.smart_assistant.agent_progress_view import AgentProgress, AgentProgressView
from transbridge.ui.tools.smart_assistant.request_list_view import RequestListView
from transbridge.ui.tools.smart_assistant.request_progress_view import RequestProgressCard
from transbridge.ui.tools.smart_assistant.request_timeline_view import format_event
from transbridge.ui.tools.smart_assistant.theme_support import SmartAssistantTheme

_APP = QApplication.instance() or QApplication([])


def _row(name):
    return AgentProgress(
        name, f"job-{name}", f"d-{name}", "称呼和语气检查" * 5, "调查中\n授权查询 · 读取原译文", ("pause", "cancel")
    )


@pytest.mark.parametrize("scale", [1, 1.5])
def test_narrow_window_reorders_rows_in_place_retaining_focus_and_stop_target(scale):
    view = AgentProgressView()
    font = view.font()
    font.setPointSizeF(max(9, font.pointSizeF()) * scale)
    view.setFont(font)
    first, second = _row("a"), _row("b")
    calls = []
    view.action.connect(lambda row, action, _page: calls.append((row.run_id, action)))
    view.display((first, second))
    view.resize(295, 430)
    view.show()
    try:
        _APP.processEvents()
        stop = view.rows["b"].buttons["cancel"]
        stop.setFocus()
        _APP.processEvents()
        assert stop.isVisible()
        assert stop.geometry().right() <= stop.parentWidget().width()
        assert view.scroll.horizontalScrollBar().maximum() == 0
        view.resize(650, 540)
        view.display((replace(second, details="正在读取"), first))
        _APP.processEvents()
        assert view.rows["b"].buttons["cancel"] is stop
        assert view.focusWidget() is stop
        QTest.keyClick(stop, Qt.Key.Key_Space)
        assert calls == [("b", "cancel")]
        assert "%" not in view.rows["b"].summary.text()
        view.display(())
        assert not view.rows and "没有" in view.status.text()
    finally:
        view.close()


def test_result_material_is_plain_readonly_paged_and_cleared_on_version_change():
    view = AgentProgressView()
    row = replace(_row("a"), version=1, actions=("read",))
    view.display((row,))
    calls = []
    view.action.connect(lambda *args: calls.append(args))
    view.show()
    try:
        sample = "<b>line</b>\n\n  untranslated"
        view.display_page(row, 0, sample, True)
        assert view.material.isReadOnly() and sample in view.material.toPlainText()
        assert not view.previous.isEnabled()
        view.next.click()
        assert calls == [(row, "read", 1)]
        view.display((replace(row, version=2),))
        assert view.material.isHidden() and not view.material.toPlainText()
    finally:
        view.close()


def test_investigation_entrypoints_use_original_request_after_reordering():
    execution = AssistantExecutionRef("r", 1, ("i",), "a", "d", "t", "s")
    grant = Delegation("batch", 0, "scope", "Read", ("read_entries",))
    dispatch = ExecutionDispatch("d", execution, "job", "run", delegation=grant)
    request = UserRequest("r", "s", "Review", (RequestItem("i", "test"),), dispatches=(dispatch,))
    other = replace(request, request_id="other", dispatches=())
    view = RequestListView()
    events = []
    view.investigations.connect(events.append)
    card = RequestProgressCard(
        request,
        control=None,
        timeline=None,
        undo=lambda: None,
        theme=SmartAssistantTheme(),
        investigations=events.append,
    )
    try:
        view.display((request, other))
        view.display((other, request))
        assert "1 项调查" in view.items.item(1).text()
        assert not view.agent_button.isHidden()
        view.agent_button.click()
        card.investigations.click()
        assert events == ["r", "r"]
        view.items.setCurrentRow(0)
        assert view.agent_button.isHidden()
        assert "已请求停止调查" in format_event({"operation": "agent.cancel"})
    finally:
        view.close()
        card.close()
