"""M7: directory warnings are display-only and do not interrupt autosave."""

from PyQt6.QtWidgets import QLabel, QMessageBox
import pytest

from tests.ui.tools.smart_assistant import test_v2_chat_recovery as fixtures
from transbridge.persistence.v2 import ReadOnlyWriteRefused
from transbridge.persistence.v2.session_catalog import SessionCatalogRepository

chat_environment = fixtures.chat_environment


def test_autosave_shows_one_directory_warning_without_resending_or_persisting_it(chat_environment, monkeypatch):
    panel = chat_environment.panel()
    fixtures._until(lambda: panel.chat.session_ready and panel._workspace.ready())
    ref = chat_environment.lifecycle.active.aggregate.ref
    panel.chat._conversation.add_user("检查译名")
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: pytest.fail("A committed save must not show failure"))

    def busy(_self, _entry):
        raise ReadOnlyWriteRefused("SESSION_CATALOG_BUSY", "contended")

    with monkeypatch.context() as patch:
        patch.setattr(SessionCatalogRepository, "upsert", busy)
        assert panel._persist_authoritative_chat()
        assert panel._persist_authoritative_chat()
        directory = panel._sessions.directory
        fixtures._until(lambda: directory.rows and directory.rows[0]["message_count"] == 1)
        assert directory.rows[0]["name"] == "检查译名"
        notices = [label.text() for label in panel.chat.findChildren(QLabel) if "无需重发" in label.text()]
        assert len(notices) == 1 and "已保存" in notices[0]
    assert panel._persist_authoritative_chat()
    record = chat_environment.repository.read_snapshot(ref).envelope.data
    assert record["messages"] == record["history"] == [{"role": "user", "content": "检查译名"}]
