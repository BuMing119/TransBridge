# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Conversation navigation, persistence and read-only previews for the assistant panel."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import logging

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QInputDialog

from transbridge.persistence.v2 import SessionId, SessionRef

from .session_directory import SessionDirectory

logger = logging.getLogger(__name__)


def session_failure_message(codes):
    """Keep local session errors separate from model and connection failures."""
    if "SESSION_DELETE_RESTORE_FAILED" in codes:
        return "未能恢复原会话，请从会话列表重新打开。"
    if "SESSION_DELETE_FAILED" in codes:
        return "请先在会话列表中核对删除结果，并检查本地文件是否可写。"
    if "SESSION_WRITER_BUSY" in codes:
        return "会话文件正在使用中，请稍后再试。"
    if "SESSION_OWNER_MISMATCH" in codes:
        return "当前用户无法访问此会话。"
    if "SESSION_CONTEXT_SCOPE_MISMATCH" in codes:
        return "请先打开此会话所属的工程和翻译版本。"
    if "SESSION_NOT_LISTED" in codes:
        return "此会话已不存在，请选择其他会话。"
    if "SESSION_SAVE_REVISION_CHANGED" in codes or "SESSION_SAVE_ACK_INVALID" in codes:
        return "尚未确认最新内容是否已保存，请保留当前窗口并核对会话。"
    return "请检查本地会话文件是否可访问。"


class PanelSessions(QObject):
    delivered = pyqtSignal(object)

    def __init__(self, parent, *, commands, manager, runtime_context, navigation, project_name, show_result):
        super().__init__(parent)
        self.commands = commands
        self.manager = manager
        self.runtime_context = runtime_context
        self._navigation = navigation
        self._project_name = project_name
        self._show_result = show_result
        self.active_id = None
        self._saving_id = None
        self.closed = False
        self.values = {}
        self.preview = False
        self.loading = False
        self.generation = 0
        self._accept_projection = False
        self._drafts = {}
        self._restore_generation = None
        self._has_displayed_session = False
        self.directory = SessionDirectory(self)
        self.directory.updated.connect(self._install_directory)
        self.directory.failed.connect(self._directory_failed)
        self._reader = ThreadPoolExecutor(max_workers=1, thread_name_prefix="session-preview")
        self.delivered.connect(lambda callback: callback())

    def bind_views(self, *, workspace, chat, session_list, show_name):
        self.workspace = workspace
        self.chat = chat
        self._session_list = session_list
        self._show_name = show_name

    def restore(self):
        if self.closed:
            return
        if self.active_id is None:
            self._restore_generation = self.generation
            self.refresh()

    def create(self, name):
        if self.commands is None:
            self.switch(self.manager.create_session(name=name, project_name=self._project_name()))
            return
        if not self.persist():
            return
        context = self.workspace.current_context()
        if context is None:
            logger.error("V2 Session creation requires RuntimeContext")
            return
        self._remember_draft()
        self.generation += 1
        self.loading = False
        self._accept_projection = True
        try:
            result = self.commands.create_and_activate(name, context)
        finally:
            self._accept_projection = False
        self._show_result(result, "创建会话失败")

    def switch(self, session_id):
        if self.active_id == session_id and not self.loading:
            return
        if self.commands is None:
            if self.active_id:
                self.chat.save_current_session(self.active_id)
        elif not self.persist():
            return
        self._remember_draft()
        self.generation += 1
        generation = self.generation
        self.loading = True
        self.workspace.refresh_banner()
        if self.commands is None:
            future = self._reader.submit(self.manager.get_session, session_id)
        else:
            future = self._reader.submit(
                self.commands.read_conversation, SessionRef(SessionId(session_id)), self.runtime_context
            )

        def display():
            if self.closed or generation != self.generation:
                return
            self.loading = False
            try:
                result = future.result()
            except Exception:
                logger.exception("Could not read conversation preview %s", session_id)
                self.chat.add_system_message("读取对话失败，请检查本地会话文件后重试。")
                self.workspace.refresh_banner()
                return
            if self.commands is None:
                if result is None:
                    self.chat.add_system_message("读取对话失败，请检查本地会话文件后重试。")
                    self.workspace.refresh_banner()
                else:
                    self._display(result, preview=False)
                return
            if self._show_result(result, "读取会话失败"):
                # Directory metadata is display-only. Scope comes from this
                # owned record and activation performs its own fresh validation.
                if self.workspace.matches(result.value):
                    self._activate(result.value)
                else:
                    self._display(result.value, preview=True)
            else:
                self.workspace.refresh_banner()

        def ready(_):
            if not self.closed:
                try:
                    self.delivered.emit(display)
                except RuntimeError:
                    logger.debug("Conversation preview finished after its panel was destroyed")

        future.add_done_callback(ready)

    def activate_view(self):
        if not self.workspace.matches() or not self.values.get("session_id"):
            return False
        if not self.preview:
            self.workspace.resume_execution()
            return True
        self._remember_draft()
        return self._activate(self.values)

    def _activate(self, values):
        self._accept_projection = True
        try:
            result = self.commands.switch(
                SessionRef(SessionId(values["session_id"])), self.workspace.bound_context(values)
            )
        finally:
            self._accept_projection = False
        return self._show_result(result, "切换会话失败")

    def _remember_draft(self):
        read_draft = getattr(self.chat, "composer_draft", None)
        if self.active_id and read_draft is not None:
            draft = read_draft()
            if draft is not None:
                self._drafts[self.active_id] = draft

    def _display(self, values, *, preview, refresh=False):
        first_display = not self._has_displayed_session
        self._has_displayed_session = True
        self._remember_draft()
        self.values = dict(values)
        self.preview = preview
        self.active_id = str(values["session_id"])
        navigation = getattr(self.chat, "history_navigation", None)
        # Initial discovery can finish after the user starts typing. Bind that
        # unowned draft without replacing its document or resetting search.
        keep_inputs = first_display or refresh
        updating = navigation.replacing_records() if keep_inputs and navigation is not None else nullcontext()
        with updating:
            self.chat.load_session({**values, "_preview": preview})
        if not preview:
            self.workspace.resume_execution()
        if not keep_inputs and hasattr(self.chat, "set_input"):
            self.chat.set_input(self._drafts.get(self.active_id, ""))
        self.refresh()

    def projection(self, snapshot):
        if self.closed:
            return
        if snapshot is None:
            if not self.preview or self._accept_projection:
                self.values = {}
                self.active_id = None
                self.chat.load_session({"messages": []})
            self.refresh()
            return
        values = snapshot.to_dict()["values"]
        session_id = str(values.get("session_id", ""))
        if not self._accept_projection:
            if self.preview or self.loading:
                return
            if self.active_id != session_id:
                self.generation += 1
        same_session = self.active_id == session_id and not self.preview
        if same_session:
            self.values = dict(values)
            self.refresh()
            if self._saving_id == session_id:
                return
            if getattr(self.chat, "session_ready", True):
                backend, controller = self.chat.recovery_snapshot()
                if backend == values.get("backend_history", values.get("messages", [])) and (
                    controller.to_dict() == values.get("controller")
                ):
                    return
        self._display(
            values,
            preview=not self.workspace.matches(values),
            refresh=same_session and not self._accept_projection,
        )

    def persist(self):
        session_id = self.active_id
        if self.preview or self.loading or session_id is None or self.runtime_context is None:
            return True
        if not getattr(self.chat, "session_ready", True):
            return True
        backend, controller = self.chat.recovery_snapshot()
        values = self.values
        visible = list(backend)
        if getattr(self.commands, "assistant_requests", None) is None:
            previous = values.get("backend_history", [])
            if backend[: len(previous)] == previous:
                visible = [*values.get("messages", []), *backend[len(previous) :]]
        self._saving_id = session_id
        try:
            result = self.commands.save_conversation(
                SessionRef(SessionId(session_id)),
                visible,
                list(backend),
                self.workspace.bound_context(),
                backend_summary=values.get("backend_summary") if backend else None,
                controller=controller,
                jobs=self.chat.lifecycle_jobs(),
            )
        finally:
            self._saving_id = None
        saved = self._show_result(result, "保存会话失败")
        if saved:
            self.refresh()
        return saved

    def delete(self, session_id):
        if self.commands is None:
            if not self.manager.delete_session(session_id):
                self.chat.add_system_message("删除会话失败，请检查本地会话文件后重试。")
                return
            self._drafts.pop(session_id, None)
            if self.active_id == session_id:
                self.active_id = None
                self.values = {}
                self.restore()
            else:
                self.refresh()
            return
        selected = self.active_id == session_id
        if selected and not self.persist():
            return
        result = self.commands.delete(SessionRef(SessionId(session_id)), self.runtime_context)
        if not self._show_result(result, "删除会话失败"):
            self.refresh()
            return
        self._drafts.pop(session_id, None)
        if selected:
            self.active_id = None
            self.values = {}
            self.preview = False
            self.restore()
        self.refresh()

    def rename(self, session_id, current_name):
        name, ok = QInputDialog.getText(self.parent(), "重命名会话", "新名称:", text=current_name)
        if not ok or not name.strip():
            return
        if self.commands is None:
            self.manager.rename_session(session_id, name.strip())
        else:
            if not self.persist():
                return
            result = self.commands.rename(SessionRef(SessionId(session_id)), name.strip(), self.runtime_context)
            if not self._show_result(result, "重命名会话失败"):
                return
        self.refresh()

    def refresh(self):
        if self.closed:
            return
        source = self.commands or self.manager
        self._session_list.set_workbench(*self.workspace.identity())
        self._session_list.set_active(self.active_id)
        self.directory.refresh(source, self._navigation.get("session_project_labels"))
        self.workspace.refresh_banner()

    def directory_labels(self, values):
        return self.directory.labels(values, lookup_available="session_project_labels" in self._navigation)

    def _install_directory(self, sessions):
        if self.closed:
            return
        self._session_list.set_workbench(*self.workspace.identity())
        self._session_list.set_sessions(sessions)
        current = self.active_id
        self._session_list.set_active(current)
        self._show_name(next((row.get("name", "新对话") for row in sessions if row["session_id"] == current), "新对话"))
        self.workspace.refresh_banner()
        restoring = self._restore_generation
        if restoring is None or restoring != self.generation or current is not None:
            self._restore_generation = None
            return
        if self.commands is None:
            self._restore_generation = None
            if sessions:
                self.switch(sessions[0]["session_id"])
            else:
                self.create("")
            return
        if self.workspace.workbench_issue():
            return
        matching = next((row for row in sessions if row.get("available", True) and self.workspace.matches(row)), None)
        if matching is not None:
            self._restore_generation = None
            self.switch(matching["session_id"])
        else:
            self._restore_generation = None
            self.create("")

    def _directory_failed(self, error):
        if self.closed:
            return
        logger.error(
            "Could not refresh the assistant session directory", exc_info=(type(error), error, error.__traceback__)
        )
        # SessionDirectory only delivers the latest read once, including failures.
        self.chat.add_system_message("无法更新会话列表，请检查本地会话或工程文件。")
        self.workspace.refresh_banner()

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.generation += 1
        self.directory.close()
        self._reader.shutdown(wait=False, cancel_futures=True)
