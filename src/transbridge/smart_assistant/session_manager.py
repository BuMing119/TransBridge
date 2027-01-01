# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Standalone conversation API backed by the same Session lifecycle as the desktop."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
import logging
from pathlib import Path
from uuid import uuid4

from transbridge.application.contracts import RequestContext
from transbridge.application.sessions import GuiSessionCommandFacade, SessionLifecycleService
from transbridge.persistence.session_lifecycle import SessionUnitOfWorkFactory, V2SessionSnapshotRepository
from transbridge.persistence.v2 import OsPersistenceFilesystem, SessionId, SessionRef, SessionRepository
from transbridge.persistence.v2.lifecycle_transactions import SessionLifecycleTransactionStore
from transbridge.persistence.v2.session_catalog import SessionCatalogRepository

logger = logging.getLogger(__name__)


class SessionManager:
    """Standalone panels have no workspace authority or desktop active-session pointer."""

    def __init__(self, data_dir: str | Path = ""):
        root = str((Path(data_dir) / "standalone-assistant").resolve())
        filesystem = OsPersistenceFilesystem()
        repository = SessionRepository(root, filesystem)
        transactions = SessionLifecycleTransactionStore(root, filesystem)
        lifecycle = SessionLifecycleService(
            V2SessionSnapshotRepository(repository), SessionUnitOfWorkFactory(transactions, lambda: uuid4().hex)
        )
        self._commands = GuiSessionCommandFacade(
            lifecycle,
            repository,
            SessionCatalogRepository(root, filesystem),
            id_factory=lambda: uuid4().hex[:12],
            timestamp_factory=lambda: datetime.now().isoformat(),
        )
        self._context = RequestContext("standalone")

    @staticmethod
    def _succeeded(result):
        if not result.is_success:
            logger.warning("Standalone conversation operation failed: %s", [d.code for d in result.diagnostics])
        return result.is_success

    def create_session(self, name: str = "", project_name: str = "") -> str:
        result = self._commands.create_and_activate(name or "新对话", self._context)
        if not self._succeeded(result):
            raise RuntimeError("未能创建对话，请检查本地会话目录。")
        sid = result.value["session_id"]
        # The standalone API supplies only a label. It cannot grant a Project binding.
        if project_name:
            saved = self._commands.lifecycle.transact(
                SessionRef(SessionId(sid)),
                self._context,
                lambda snapshot: replace(
                    snapshot, assistant_state={**snapshot.assistant_data(), "project_name": project_name}
                ),
            )
            if not self._succeeded(saved):
                raise RuntimeError("已创建对话，但未能保存工程显示名称。")
        return sid

    def delete_session(self, session_id: str) -> bool:
        return self._succeeded(self._commands.delete(SessionRef(SessionId(session_id)), self._context))

    def list_sessions(self) -> list[dict]:
        sessions = []
        for row in self._commands.list_sessions():
            if row["available"]:
                data = self.get_session(row["session_id"])
                if data is not None:
                    sessions.append({**row, "project_name": data["project_name"]})
        return sessions

    def get_session(self, session_id: str) -> dict | None:
        result = self._commands.read_conversation(SessionRef(SessionId(session_id)), self._context)
        if not self._succeeded(result):
            return None
        values = result.value
        return {**values, "project_name": values["assistant_state"].get("project_name", "")}

    def save_session(self, session_id: str, messages: list[dict]) -> bool:
        ref = SessionRef(SessionId(session_id))
        active = self._commands.lifecycle.active
        if active is None or active.aggregate.ref != ref:
            if not self._succeeded(self._commands.switch(ref, self._context)):
                return False
        return self._succeeded(self._commands.save_conversation(ref, messages, messages, self._context))

    def rename_session(self, session_id: str, new_name: str) -> bool:
        return self._succeeded(self._commands.rename(SessionRef(SessionId(session_id)), new_name, self._context))

    def get_last_active(self) -> str | None:
        sessions = self.list_sessions()
        return sessions[0]["session_id"] if sessions else None

    def count(self) -> int:
        return len(self.list_sessions())
