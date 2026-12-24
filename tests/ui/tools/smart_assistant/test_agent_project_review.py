# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Interactive grant selection and lifetime checks, using a local project boundary."""

from threading import Event, current_thread, main_thread
from time import monotonic
from types import SimpleNamespace

from PyQt6 import sip
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
import pytest

from transbridge.application.contracts.context import RequestContext
from transbridge.ui.tools.smart_assistant.agent_project_review import AgentProjectReview

_SOURCE = RequestContext("local", project_id="origin", variant_id="zh", session_id="a")
_TARGET = RequestContext("local", project_id="destination", variant_id="en", session_id="b")


def _until(predicate):
    deadline = monotonic() + 4
    while not predicate() and monotonic() < deadline:
        QTest.qWait(8)
    assert predicate()


class _Projects:
    def __init__(self):
        self.listeners = []
        self.requests = []
        self.reads = []
        self.tokens = {}
        self.deny = None
        self.blocked = Event()
        self.blocked.set()
        self.current = True
        self.changed_version = False
        self.agent_runtime = SimpleNamespace(projects=self)

    def subscribe(self, callback):
        assert current_thread() is not main_thread()
        self.listeners.append(callback)
        return lambda: self.listeners.remove(callback)

    def result_candidates(self, target, request_id):
        assert current_thread() is not main_thread()
        assert (target, request_id) == (_TARGET, "to")
        return tuple(
            dict(context=_SOURCE, request_id="from", run_id="audit", version=3, index=i, goal="Check terms")
            for i in range(2)
        )

    def authorize_result(self, source, request_id, *, run_id, version, index, target, target_request_id):
        assert current_thread() is not main_thread()
        assert (source, request_id, run_id, version) == (_SOURCE, "from", "audit", 3)
        assert (target, target_request_id) == (_TARGET, "to")
        self.requests.append(index)
        assert self.blocked.wait(4)
        if self.deny == index:
            raise PermissionError("restricted detail")
        token = f"token-{index}"
        self.tokens[token] = index
        return token

    def summary_material(self, context, request_id, tokens):
        assert current_thread() is not main_thread()
        assert (context, request_id) == (_TARGET, "to")
        self.reads.append(tokens)
        return tuple(
            dict(
                project_id="origin",
                variant_id="zh",
                run_id="audit",
                version=4 if self.changed_version else 3,
                index=self.tokens[token],
                material_only=True,
                finding={"reason": f"<body>{self.tokens[token]}", "suggestion": "draft"},
            )
            for token in tokens
        )

    def revoke_result(self, context, token):
        assert current_thread() is not main_thread()
        assert context == _SOURCE
        del self.tokens[token]


@pytest.fixture
def review(own_window):
    service = _Projects()
    page = own_window(AgentProjectReview(service, _TARGET, "to", current=lambda: service.current))
    page.show()
    _until(lambda: page.model.rowCount() == 2)
    yield page, service
    service.blocked.set()
    if not sip.isdeleted(page):
        page.close()
    _until(lambda: not service.tokens and not service.listeners)


def _check(page, index):
    page.table.setCurrentIndex(page.model.index(index, 0))
    QTest.keyClick(page.table, Qt.Key.Key_Space)
    assert index in page.model.checked


def _share(page):
    _check(page, 1)
    page.confirm.click()
    _until(lambda: "<body>1" in page.detail.toPlainText())


def test_confirmation_limits_access_to_checked_source_and_destination(review):
    page, service = review
    assert "destination" in page.target.text() and "en" in page.target.text() and "to" in page.target.text()
    assert page.detail.isReadOnly()
    assert not page.confirm.isEnabled() and not page.model.checked
    _check(page, 1)
    preview = page.detail.toPlainText()
    assert all(part in preview for part in ("origin", "zh", "from", "audit", "版本 3", "第 2 项"))
    assert not service.requests and not service.reads and "<body>" not in preview
    page.confirm.click()
    _until(lambda: "<body>1" in page.detail.toPlainText())
    assert service.requests == [1] and service.reads == [["token-1"]]
    assert "<body>0" not in page.detail.toPlainText() and "draft" in page.detail.toPlainText()
    assert not page.confirm.isEnabled()
    page.refresh.click()
    assert not page.detail.toPlainText()
    _until(lambda: page.table.isEnabled())
    assert not service.tokens and not page.model.checked


def test_partial_authorization_rolls_back_without_reading_or_disclosing_errors(review):
    page, service = review
    service.deny = 1
    _check(page, 0)
    _check(page, 1)
    page.confirm.click()
    _until(lambda: "无法核验" in page.notice.text())
    assert service.requests == [0, 1]
    assert not service.tokens and not service.reads
    assert not page.detail.toPlainText() and "restricted detail" not in page.notice.text()


def test_version_recheck_removes_stale_summary_and_grants(review):
    page, service = review
    _share(page)
    service.changed_version = True
    _until(lambda: "无法核验" in page.notice.text())
    assert len(service.reads) == 2 and not service.tokens and not page.detail.toPlainText()


@pytest.mark.parametrize("event", ["source", "projects", "target", "hide", "close"])
def test_scope_and_visibility_changes_revoke_and_reset(review, event):
    page, service = review
    _share(page)
    if event == "source":
        service.listeners[1](_SOURCE.session_id)
    elif event == "projects":
        service.listeners[0]()
    elif event == "target":
        service.current = False
    elif event == "hide":
        page.hide()
    else:
        page.close()
    _until(lambda: not service.tokens and "<body>" not in page.detail.toPlainText())
    assert not page.model.checked and not page.confirm.isEnabled()
    if event == "hide":
        page.show()
        _until(lambda: page.table.isEnabled())
        assert not page.model.checked and service.requests == [1]


@pytest.mark.parametrize("destroy", [True, False])
def test_destroy_or_cancel_during_authorization_stops_batch_and_revokes_late_token(review, destroy):
    page, service = review
    service.blocked.clear()
    _check(page, 0)
    _check(page, 1)
    page.confirm.click()
    _until(lambda: service.requests == [0])
    if destroy:
        sip.delete(page)
    else:
        page.refresh.click()
    service.blocked.set()
    _until(lambda: not service.listeners if destroy else page.table.isEnabled())
    assert not service.tokens and service.requests == [0] and not service.reads
