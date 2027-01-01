"""Offline discussion and mail pagination through the existing Qt workers."""

from types import SimpleNamespace

from PyQt6.QtTest import QSignalSpy
from PyQt6.QtWidgets import QWidget
import pytest

from tests.ui.responsive_layout_support import themed_layout_app as themed_layout_app
from tests.ui.test_paratranz_secondary_state import views as views
from transbridge.application.ports.paratranz import ExternalServiceCategory, ExternalServiceError
from transbridge.ui.paratranz import issues_tab, mails_dialog
from transbridge.ui.workers import ApiWorker, get_http_error_bus


def test_discussion_uses_page_count_and_resets_when_status_changes(views, monkeypatch):  # noqa: F811 - imported fixture
    context, make, _notices = views
    view = make("issues")
    calls = []

    def list_issues(project_id, *, status, page, page_size):
        calls.append((project_id, status, page, page_size))
        return {"page": page, "pageCount": 2, "results": [{"id": page, "title": f"Page {page}"}]}

    monkeypatch.setattr(
        issues_tab, "ParatranzIssuesAPI", lambda **kwargs: SimpleNamespace(list_issues=list_issues, close=lambda: None)
    )
    context.select({"id": 5})
    first = view._workers[-1]
    first.result.emit(first.callback())
    assert view._next_btn.isEnabled()
    assert not view._previous_btn.isEnabled()

    view._next_btn.click()
    second = view._workers[-1]
    second.result.emit(second.callback())
    assert view._list.item(0).text() == "Page 2"
    assert view._previous_btn.isEnabled()
    assert not view._next_btn.isEnabled()

    view.load_issues()
    stale = view._workers[-1]
    stale_payload = stale.callback()
    view._tab_bar.setCurrentIndex(1)
    closed = view._workers[-1]
    closed.result.emit(closed.callback())
    stale.result.emit(stale_payload)

    assert view._list.item(0).text() == "Page 1"
    assert calls == [(5, 0, 1, 50), (5, 0, 2, 50), (5, 0, 2, 50), (5, 1, 1, 50)]


def test_inbox_loads_additional_contacts_without_resetting_active_draft(views, monkeypatch):  # noqa: F811
    _context, make, notices = views
    calls = []

    def list_mails(*, page, page_size):
        calls.append((page, page_size))
        entries = {
            1: [{"uid": 10, "user": {"nickname": "Alice"}, "createdAt": "2", "unreadCount": 1}],
            2: [{"uid": 20, "user": {"nickname": "Bob"}, "createdAt": "1", "unreadCount": 0, "status": 0}],
        }
        return {"page": page, "pageCount": 2, "results": entries[page]}

    monkeypatch.setattr(
        mails_dialog, "ParatranzMailsAPI", lambda **kwargs: SimpleNamespace(list_mails=list_mails, close=lambda: None)
    )
    view = make("mails")
    first = view._workers[-1]
    first.result.emit(first.callback())
    assert view._more_mails_btn.isEnabled()
    assert view._conv_list.item(0).text().startswith("[未读] Alice")
    view._conv_list.setCurrentRow(0)
    view._send_input.setPlainText("Unsent draft")
    view._more_mails_btn.click()
    view._workers[-1].error.emit("offline")
    assert notices and view._more_mails_btn.isEnabled()
    assert view._conv_list.count() == 1

    view._more_mails_btn.click()
    second = view._workers[-1]
    second.result.emit(second.callback())

    assert view._workers[-1] is second
    assert view._conv_list.count() == 2
    assert view._conv_list.item(1).text().startswith("Bob")
    assert view._current_uid == 10
    assert view._send_input.toPlainText() == "Unsent draft"
    assert not view._more_mails_btn.isEnabled()
    assert calls == [(1, 100), (2, 100)]


def _message(message_id):
    return {"id": message_id, "from": 10, "content": f"Message {message_id}", "createdAt": f"{message_id:02}"}


def test_conversation_retries_same_cursor_and_preserves_messages(views, monkeypatch):  # noqa: F811
    _context, make, _notices = views
    calls = []

    def get_conversation(uid, *, before, limit):
        calls.append((uid, before, limit))
        if before is None:
            return [_message(message_id) for message_id in range(52, 2, -1)]
        return [_message(3), _message(2), _message(1)]

    monkeypatch.setattr(
        mails_dialog,
        "ParatranzMailsAPI",
        lambda **kwargs: SimpleNamespace(get_conversation=get_conversation, close=lambda: None),
    )
    view = make("mails")
    view._workers[-1].result.emit([{"uid": 10}])
    view._conv_list.setCurrentRow(0)
    latest = view._workers[-1]
    latest.result.emit(latest.callback())
    assert view._more_messages_btn.isEnabled()
    view._more_messages_btn.click()
    view._workers[-1].error.emit("offline")
    assert view._retry_btn.isVisible()
    assert view._msg_layout.count() == 51

    view._retry_btn.click()
    older = view._workers[-1]
    older.result.emit(older.callback())

    assert view._msg_layout.count() == 53
    first = view._msg_layout.itemAt(0).widget().layout().itemAt(0).widget()
    assert first.text().startswith("Message 1\n")
    assert not view._more_messages_btn.isEnabled()
    assert calls == [(10, None, 50), (10, 3, 50)]

    view._load_conversation(10)
    view._workers[-1].result.emit([_message(message_id) for message_id in range(53, 3, -1)])
    assert view._msg_layout.count() == 54
    assert not view._more_messages_btn.isEnabled()


def test_conversation_ignores_an_older_page_after_switching_recipient(views):  # noqa: F811
    _context, make, _notices = views
    view = make("mails")
    view._workers[-1].result.emit([{"uid": 10, "createdAt": "2"}, {"uid": 20, "createdAt": "1"}])
    view._conv_list.setCurrentRow(0)
    view._workers[-1].result.emit([_message(message_id) for message_id in range(3, 53)])
    view._more_messages_btn.click()
    stale = view._workers[-1]

    view._conv_list.setCurrentRow(1)
    view._workers[-1].result.emit([])
    stale.result.emit([_message(1)])

    assert view._current_uid == 20
    assert view._msg_layout.count() == 1
    assert not view._more_messages_btn.isEnabled()


@pytest.mark.parametrize("kind", ["mails", "issues"])
def test_disconnect_after_post_never_replays_or_infers_success_from_body(views, monkeypatch, caplog, kind):  # noqa: F811
    context, make, notices = views
    posts = []
    reads = []
    body = "private body 76351"

    def post(*args):
        posts.append(args)
        raise ExternalServiceError(ExternalServiceCategory.TIMEOUT, f"server echoed {body}") from RuntimeError(body)

    def read(*args, **kwargs):
        reads.append(args)
        if len(reads) == 1:
            raise ExternalServiceError(ExternalServiceCategory.TRANSPORT, body)
        if len(reads) == 2:
            return {"id": 999, "invalid": body}
        return [{"from": 1, "content": body}] if kind == "mails" else {"activities": [{"content": body}]}

    view = make(kind)
    if kind == "mails":
        view._workers[-1].result.emit([{"uid": 12}])
        view._conv_list.setCurrentRow(0)
        editor, send = view._send_input, view._send_btn
        api = SimpleNamespace(send_mail=post, get_conversation=read, close=lambda: None)
        monkeypatch.setattr(mails_dialog, "ParatranzMailsAPI", lambda **kwargs: api)
        monkeypatch.setattr(mails_dialog, "ApiWorker", ApiWorker)
    else:
        context.select({"id": 5})
        view._workers[-1].result.emit([{"id": 12}])
        view._list.setCurrentRow(0)
        editor, send = view._reply_input, view._reply_btn
        api = SimpleNamespace(reply_issue=post, get_issue=read, close=lambda: None)
        monkeypatch.setattr(issues_tab, "ParatranzIssuesAPI", lambda **kwargs: api)
        monkeypatch.setattr(issues_tab, "ApiWorker", ApiWorker)
    monkeypatch.setattr(ApiWorker, "start", ApiWorker.run)
    editor.setPlainText(body)
    send.click()
    send.click()
    assert len(posts) == 1 and not notices
    assert "还不能确认" in view._review.status.text()
    assert not send.isEnabled()
    view._review.check.click()
    assert editor.toPlainText() == body and view._review.isVisible()
    view._review.check.click()
    assert editor.toPlainText() == body and view._review.isVisible()
    status = view._conversation_status.text() if kind == "mails" else view._replies_view.toPlainText()
    assert "未能读取" in status and body not in status
    view._review.check.click()
    assert len(reads) == 3 and len(posts) == 1 and not send.isEnabled()
    assert editor.toPlainText() == body and view._review.isVisible()
    if kind == "mails":
        assert body not in caplog.text
    view._review.checked.click()
    assert send.isEnabled() and len(posts) == 1


@pytest.mark.parametrize("kind", ["mails", "issues"])
def test_late_send_on_previous_account_cannot_clear_draft_or_fetch_as_new_account(views, monkeypatch, kind):  # noqa: F811
    context, make, notices = views
    view = make(kind)
    tokens = []

    def make_api(*, token, config):
        tokens.append((token, config.token))
        return SimpleNamespace(send_mail=lambda *_: {}, reply_issue=lambda *_: {}, close=lambda: None)

    if kind == "mails":
        view._workers[-1].result.emit([{"uid": 12}])
        view._conv_list.setCurrentRow(0)
        editor, send = view._send_input, view._send_btn
        monkeypatch.setattr(mails_dialog, "ParatranzMailsAPI", make_api)
    else:
        context.select({"id": 5})
        view._workers[-1].result.emit([{"id": 12}])
        view._list.setCurrentRow(0)
        editor, send = view._reply_input, view._reply_btn
        monkeypatch.setattr(issues_tab, "ParatranzIssuesAPI", make_api)
    editor.setPlainText("original")
    send.click()
    worker = view._workers[-1]
    context.current_user = {"id": 2}
    context.config.token = "second"
    worker.result.emit(worker.callback())
    assert tokens == [("fixture", "fixture")]
    assert editor.toPlainText() == "original" and not notices and view._workers[-1] is worker
    view.close()
    worker.exception.emit(TimeoutError("late"))
    assert not notices and view._workers[-1] is worker


@pytest.mark.parametrize("kind", ["mails", "issues"])
def test_unconfirmed_draft_visible_only_for_original_account(views, kind):  # noqa: F811
    context, make, notices = views
    view = make(kind)
    if kind == "mails":
        view._workers[-1].result.emit([{"uid": 12}])
        view._conv_list.setCurrentRow(0)
        editor, send = view._send_input, view._send_btn
    else:
        context.select({"id": 5})
        view._workers[-1].result.emit([{"id": 12}])
        view._list.setCurrentRow(0)
        editor, send = view._reply_input, view._reply_btn
    editor.setPlainText("original")
    send.click()
    worker = view._workers[-1]
    context.current_user = {"id": 2}
    context.config.token = "second"
    context.user_changed.emit(context.current_user)
    if kind == "issues":
        view._workers[-1].result.emit([{"id": 12}])
        view._list.setCurrentRow(0)
    worker.exception.emit(TimeoutError("late"))
    assert not notices and not editor.toPlainText() and not view._review.isVisible()
    context.current_user = {"id": 1}
    context.config.token = "renewed"
    context.user_changed.emit(context.current_user)
    if kind == "issues":
        view._workers[-1].result.emit([{"id": 12}])
        view._list.setCurrentRow(0)
    assert editor.toPlainText() == "original" and not send.isEnabled() and view._review.isVisible()


def test_closed_mail_keeps_pending_draft_only_for_same_window_and_account(views):  # noqa: F811
    context, _make, notices = views
    host = QWidget()
    view = mails_dialog.MailsDialog.for_account(context, host)
    view.show()
    view._workers[-1].result.emit([{"uid": 12}])
    view._conv_list.setCurrentRow(0)
    view._send_input.setPlainText("still mine")
    view._send_btn.click()
    worker = view._workers[-1]
    view.reject()
    worker.exception.emit(TimeoutError("late"))
    assert not notices and view._workers[-1] is worker
    context.current_user = {"id": 2}
    other = mails_dialog.MailsDialog.for_account(context, host)
    assert other is not view and not other._send_input.toPlainText()
    context.current_user = {"id": 1}
    restored = mails_dialog.MailsDialog.for_account(context, host)
    restored.show()
    assert restored._send_input.toPlainText() == "still mine"
    assert restored._review.isVisible() and not restored._send_btn.isEnabled()
    restored.reject()
    host.deleteLater()


def test_mail_expired_login_uses_existing_action_and_keeps_draft(views, monkeypatch):  # noqa: F811
    context, make, notices = views
    view = make("mails")
    view._workers[-1].result.emit([{"uid": 12}])
    view._conv_list.setCurrentRow(0)
    calls = []

    def reject(uid, _content):
        calls.append(uid)
        raise ExternalServiceError(ExternalServiceCategory.AUTHENTICATION, "expired", status=401)

    monkeypatch.setattr(mails_dialog, "ApiWorker", ApiWorker)
    monkeypatch.setattr(ApiWorker, "start", ApiWorker.run)
    monkeypatch.setattr(
        mails_dialog, "ParatranzMailsAPI", lambda **kwargs: SimpleNamespace(send_mail=reject, close=lambda: None)
    )
    login = QSignalSpy(get_http_error_bus().relogin_requested)
    view._send_input.setPlainText("unsent")
    view._send_btn.click()
    assert view._login_btn.isVisible() and not notices and not len(login)
    view._login_btn.click()
    assert len(login) == 1 and login[0][0] is context
    assert calls == [12] and view._send_input.toPlainText() == "unsent"
