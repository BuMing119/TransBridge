"""Request cards and lists retain identity and accessible controls across refreshes."""

from dataclasses import replace
from types import SimpleNamespace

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
from transbridge.ui.tools.smart_assistant.check_progress import saved_checks
from transbridge.ui.tools.smart_assistant.request_list_view import RequestListView
from transbridge.ui.tools.smart_assistant.request_progress_view import RequestProgressPresenter
from transbridge.ui.tools.smart_assistant.theme_support import SmartAssistantTheme

_APP = QApplication.instance() or QApplication([])


def _request():
    def dispatch(name, goal):
        execution = AssistantExecutionRef("r", 1, ("i",), "a", name, "t", "s")
        grant = Delegation("batch", 0, "scope", goal, ("read_entries",))
        return ExecutionDispatch(name, execution, "job-" + name, "run-" + name, delegation=grant)

    checks = (dispatch("first", "术语"), dispatch("second", "人物语气"))
    return UserRequest("r", "s", "Review", (RequestItem("i", "test"),), dispatches=checks)


@pytest.mark.parametrize("scale", [1, 1.5])
def test_narrow_card_reorders_in_place_retaining_focus_stop_and_result_target(scale, own_window):
    view = own_window(RequestListView())
    events = []
    binding = SimpleNamespace(
        view=view,
        control=lambda rid, action: events.append((rid, action)),
        management=SimpleNamespace(show_timeline=None),
        result_review=SimpleNamespace(
            show=lambda rid, *, failures_only, investigation_revision: events.append((rid, investigation_revision))
        ),
    )
    messages = SimpleNamespace(attach=lambda *args: None, detach=lambda card: card.close())
    presenter = RequestProgressPresenter(binding, messages, SmartAssistantTheme())
    view.review.connect(presenter.review_result)
    request = _request()
    other = replace(request, request_id="other", dispatches=())
    try:
        view.display(())
        assert not presenter.cards
        view.display((request, other))
        for item in presenter.cards.values():
            own_window(item)
        card = presenter.cards["r"]
        font = card.font()
        font.setPointSizeF(max(9, font.pointSizeF()) * scale)
        card.setFont(font)
        card.resize(295, 430)
        card.show()
        _APP.processEvents()
        assert card.stop.isVisible() and card.stop.geometry().right() <= card.width()
        assert card.status.text() == "正在检查术语和人物语气"
        assert not card.progress.isVisible() and not card.review.isVisible()
        card.stop.setFocus()
        view.display((other, request))
        _APP.processEvents()
        assert card is presenter.cards["r"] and card.focusWidget() is card.stop
        QTest.keyClick(card.stop, Qt.Key.Key_Space)
        assert events == [("r", "cancel")]
        card.expand.click()
        finished = tuple(
            replace(d, status="completed", delegation=replace(d.delegation, result_ref="secret"))
            for d in request.dispatches
        )
        view.display((other, replace(request, status="completed", dispatches=finished)))
        assert card.details.isHidden() and card.stop.isHidden()
        assert "已结束" in card.status.text() and "secret" not in card.status.text()
        assert not view.result_button.isHidden() and card.review.isVisible()
        view.result_button.click()
        card.review.click()
        assert events[1:] == [("r", 1), ("r", 1)]
        view.items.setCurrentRow(0)
        assert view.result_button.isHidden()
        view.display(())
        assert not presenter.cards
    finally:
        presenter.close()
        view.close()


def test_only_missed_context_names_the_affected_check_without_delivery_counts(own_window):
    request = _request()
    state = {
        "agent_messages": {
            "run-first": {"sources": ["source"], "deliveries": ["source"]},
            "run-second": {"undelivered": {"input-id": "late"}},
        }
    }
    view = own_window(RequestListView())
    try:
        view.check_states = saved_checks((request,), state)
        view.display((request,))
        text = view.items.item(0).text()
        assert "人物语气未使用补充语境" in text
        assert not any(token in text for token in ("已送达", "投递", "input-id", "late", "run-", "未送达"))
    finally:
        view.close()


def test_interrupted_control_names_only_the_affected_check_without_offering_a_retry(own_window):
    request = _request()
    state = {"agent_controls": {"run-first": {"unconfirmed": "cancel"}}}
    view = own_window(RequestListView())
    try:
        view.check_states = saved_checks((request,), state)
        view.display((request,))
        text = view.items.item(0).text()
        assert "尚未确认“术语”的停止操作是否生效，请核对任务中心。" in text
        assert not any(token in text for token in ("重试", "run-first", "cancel", "已停止"))
    finally:
        view.close()
