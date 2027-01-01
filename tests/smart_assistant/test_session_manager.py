"""SessionManager 单元测试 — 覆盖 CRUD、持久化、异常处理。

FR13 Story 01: SessionManager 后端 + ConversationManager 序列化。
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile

import pytest

from transbridge.persistence.v2 import SESSION_SCHEMA_VERSION, SessionId
from transbridge.smart_assistant.conversation_manager import ConversationManager
from transbridge.smart_assistant.session_manager import SessionManager


class TestSessionManagerCRUD:
    """基本 CRUD 操作测试。"""

    @pytest.fixture
    def tmp_dir(self):
        with tempfile.TemporaryDirectory() as d:
            yield d

    @pytest.fixture
    def mgr(self, tmp_dir):
        return SessionManager(tmp_dir)

    def test_create_session_returns_id(self, mgr):
        sid = mgr.create_session("测试会话")
        assert len(sid) == 12
        assert mgr.count() == 1

    def test_create_session_auto_name(self, mgr):
        mgr.create_session()
        sessions = mgr.list_sessions()
        assert len(sessions) == 1
        assert sessions[0]["name"] == "新对话"

    def test_create_session_persists_file(self, mgr, tmp_dir):
        sid = mgr.create_session("持久化测试")
        path = Path(tmp_dir) / "standalone-assistant" / "sessions" / f"{SessionId(sid).encoded}.json"
        assert path.exists()
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["schema_version"] == SESSION_SCHEMA_VERSION
        assert data["data"]["name"] == "持久化测试"
        assert data["data"]["messages"] == data["data"]["history"] == []

    def test_list_sessions_sorted_by_active(self, mgr):
        import time

        sid1 = mgr.create_session("旧会话")
        time.sleep(0.01)  # 确保时间戳不同
        sid2 = mgr.create_session("新会话")
        sessions = mgr.list_sessions()
        # 最新的在前
        assert sessions[0]["session_id"] == sid2
        assert sessions[1]["session_id"] == sid1

    def test_get_session_returns_full_data(self, mgr):
        sid = mgr.create_session("完整测试", "TestProject")
        mgr.save_session(
            sid,
            [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "hello"},
            ],
        )
        data = mgr.get_session(sid)
        assert data is not None
        assert data["name"] == "完整测试"
        assert data["project_name"] == "TestProject"
        assert len(data["messages"]) == 2
        assert data["recovery"] == "complete"
        assert data["backend_history"] == data["messages"]
        assert data["project_id"] is None

    def test_get_session_does_not_change_last_active(self, mgr):
        sid = mgr.create_session("活跃测试")
        old_meta = mgr.list_sessions()[0]
        old_active = old_meta["last_active_at"]
        mgr.get_session(sid)
        new_meta = mgr.list_sessions()[0]
        assert new_meta["last_active_at"] == old_active

    def test_get_session_nonexistent(self, mgr):
        assert mgr.get_session("nonexistent") is None

    def test_delete_session_removes_from_cache(self, mgr):
        sid = mgr.create_session("待删除")
        assert mgr.count() == 1
        assert mgr.delete_session(sid) is True
        assert mgr.count() == 0

    def test_delete_session_removes_file(self, mgr, tmp_dir):
        sid = mgr.create_session("文件删除测试")
        path = Path(tmp_dir) / "standalone-assistant" / "sessions" / f"{SessionId(sid).encoded}.json"
        assert path.exists()
        mgr.delete_session(sid)
        assert not path.exists()

    def test_delete_session_nonexistent(self, mgr):
        assert mgr.delete_session("nonexistent") is False

    def test_save_session_updates_message_count(self, mgr):
        sid = mgr.create_session("计数测试")
        mgr.save_session(sid, [{"role": "user", "content": "msg"}] * 5)
        meta = mgr.list_sessions()[0]
        assert meta["message_count"] == 5

    def test_save_session_nonexistent(self, mgr):
        assert mgr.save_session("nonexistent", []) is False

    def test_get_last_active_returns_most_recent(self, mgr):
        import time

        mgr.create_session("旧")
        time.sleep(0.01)
        sid2 = mgr.create_session("新")
        assert mgr.get_last_active() == sid2

    def test_get_last_active_empty(self, mgr):
        assert mgr.get_last_active() is None


class TestSessionManagerPersistence:
    """持久化与恢复测试。"""

    @pytest.fixture
    def tmp_dir(self):
        with tempfile.TemporaryDirectory() as d:
            yield d

    def test_scan_restores_sessions(self, tmp_dir):
        # 第一次创建
        mgr1 = SessionManager(tmp_dir)
        sid = mgr1.create_session("恢复测试", "MyProject")
        mgr1.save_session(sid, [{"role": "user", "content": "persist me"}])

        # 第二次创建，验证扫描恢复
        mgr2 = SessionManager(tmp_dir)
        assert mgr2.count() == 1
        sessions = mgr2.list_sessions()
        assert sessions[0]["name"] == "恢复测试"
        assert sessions[0]["project_name"] == "MyProject"
        assert sessions[0]["message_count"] == 1

    def test_scan_lazy_loads_messages(self, tmp_dir):
        mgr1 = SessionManager(tmp_dir)
        sid = mgr1.create_session("懒加载测试")
        mgr1.save_session(sid, [{"role": "user", "content": "lazy"}])

        mgr2 = SessionManager(tmp_dir)
        # 元数据已加载，但消息列表不在缓存中
        meta = mgr2.list_sessions()[0]
        assert "messages" not in meta
        # 调用 get_session 时才加载完整数据
        data = mgr2.get_session(sid)
        assert len(data["messages"]) == 1

    def test_unpublished_message_files_are_ignored_and_preserved(self, tmp_dir):
        sessions = Path(tmp_dir) / "sessions"
        sessions.mkdir()
        original = b'{"session_id":"previous","messages":[{"role":"user","content":"private"}]}'
        previous = sessions / "previous.json"
        previous.write_bytes(original)
        manager = SessionManager(tmp_dir)
        assert manager.count() == 0
        assert manager.get_session("previous") is None
        assert not manager.delete_session("previous")
        assert not manager.save_session("previous", [])
        assert not manager.rename_session("previous", "changed")
        assert previous.read_bytes() == original

    def test_damaged_record_does_not_hide_healthy_sessions(self, tmp_dir):
        manager = SessionManager(tmp_dir)
        damaged = manager.create_session("Damaged")
        good = manager.create_session("Good")
        path = Path(tmp_dir) / "standalone-assistant" / "sessions" / f"{SessionId(damaged).encoded}.json"
        path.write_bytes(b"{broken")
        assert [row["session_id"] for row in SessionManager(tmp_dir).list_sessions()] == [good]
        assert path.read_bytes() == b"{broken"


class TestConversationManagerSerialization:
    """ConversationManager to_dict / from_dict 测试。"""

    def test_to_dict_returns_messages(self):
        conv = ConversationManager()
        conv.add_system("system prompt")
        conv.add_user("hello")
        conv.add_assistant("hi there")
        result = conv.to_dict()
        assert "messages" in result
        assert len(result["messages"]) == 3

    def test_to_dict_preserves_roles(self):
        conv = ConversationManager()
        conv.add_user("u")
        conv.add_assistant("a")
        result = conv.to_dict()
        roles = [m["role"] for m in result["messages"]]
        assert roles == ["user", "assistant"]

    def test_from_dict_replaces_messages(self):
        conv = ConversationManager()
        conv.add_user("old")
        conv.from_dict({
            "messages": [
                {"role": "system", "content": "new sys"},
                {"role": "user", "content": "new user"},
            ]
        })
        msgs = conv.get_history()
        assert len(msgs) == 2
        assert msgs[0]["content"] == "new sys"
        assert msgs[1]["content"] == "new user"

    def test_from_dict_empty(self):
        conv = ConversationManager()
        conv.add_user("old")
        conv.from_dict({})
        assert len(conv.get_history()) == 0

    def test_from_dict_preserves_message_order(self):
        conv = ConversationManager()
        conv.from_dict({
            "messages": [
                {"role": "user", "content": "turn1"},
                {"role": "assistant", "content": "resp1"},
                {"role": "user", "content": "turn2"},
                {"role": "assistant", "content": "resp2"},
            ]
        })
        assert [message["content"] for message in conv.get_history()] == ["turn1", "resp1", "turn2", "resp2"]

    def test_roundtrip(self):
        conv1 = ConversationManager()
        conv1.add_system("sys")
        conv1.add_user("你好")
        conv1.add_assistant("你好！")
        conv1.add_user("帮我翻译")
        conv1.add_assistant("好的")

        data = conv1.to_dict()
        conv2 = ConversationManager()
        conv2.from_dict(data)

        assert conv2.get_history() == conv1.get_history()
