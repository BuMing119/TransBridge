# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Match the viewed conversation to the installed workbench before execution."""

from dataclasses import replace
import logging

from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtWidgets import QMessageBox

from .session_scope_notice import SessionScopeNotice

logger = logging.getLogger(__name__)


class SessionWorkspace(QObject):
    def __init__(self, panel, context, *, sessions, navigation, theme, request_activity):
        super().__init__(panel)
        self.panel = panel
        self.sessions = sessions
        self._navigation = navigation
        self._request_activity = request_activity
        self.context = context
        self.switching = False
        self.suspended = False
        self._resume_session_id = None
        self._subscriptions = []
        self.banner = SessionScopeNotice(theme=theme)
        for name in ("project_installed", "project_changed", "variant_changed", "project_editability_changed"):
            signal = getattr(context, name, None)
            if signal is not None:
                self._subscriptions.append(signal.connect(self.changed))

    def close(self):
        for subscription in self._subscriptions:
            QObject.disconnect(subscription)
        self._subscriptions.clear()

    def identity(self):
        identity = getattr(self.context, "active_version_identity", None)
        return (None, None) if identity is None else tuple(identity)

    def current_context(self):
        context = self.sessions.runtime_context
        if context is None:
            return None
        project_id, variant_id = self.identity()
        return replace(context, project_id=project_id, variant_id=variant_id, session_id=None)

    def bound_context(self, values=None):
        values = self.sessions.values if values is None else values
        context = self.sessions.runtime_context
        if context is None:
            return None
        return replace(
            context,
            project_id=values.get("project_id"),
            variant_id=values.get("variant_id"),
            session_id=values.get("session_id"),
        )

    def matches(self, values=None):
        return not self.workbench_issue() and self._same_scope(values)

    def _same_scope(self, values=None):
        values = self.sessions.values if values is None else values
        return (values.get("project_id"), values.get("variant_id")) == self.identity()

    def workbench_issue(self):
        if getattr(self.context, "project_opening", False):
            return "正在加载工程与版本，请等待加载完成后重试。"
        diverged = getattr(self.context, "authoritative_projection_diverged", False)
        if getattr(self.context, "project_view_failed", False) or (diverged() if callable(diverged) else diverged):
            return "工作台尚未完整加载工程，请重新打开工程后重试。"
        return ""

    def ready(self):
        sessions = self.sessions
        return (
            not self.sessions.closed
            and not self.switching
            and not sessions.loading
            and not sessions.preview
            and bool(sessions.values.get("session_id"))
            and self.matches()
        )

    def labels(self, values):
        directory_labels = getattr(self.sessions, "directory_labels", None)
        if directory_labels is not None:
            return directory_labels(values)
        lookup = self._navigation.get("session_project_labels")
        if lookup is not None:
            return lookup(values.get("project_id"), values.get("variant_id"))
        return {
            "project_name": values.get("project_id") or "未归属对话",
            "variant_name": values.get("variant_id") or "未绑定版本",
            "available": bool(values.get("project_id") and values.get("variant_id")),
        }

    def ensure(self, action, resume):
        panel, sessions = self.panel, self.sessions
        if sessions.closed or self.switching or sessions.loading:
            return False
        if self.ready():
            self.resume_execution()
            return True
        if self.matches():
            generation, target = sessions.generation, self.bound_context()

            def continued():
                if self.ready() and generation == sessions.generation and target == self.bound_context():
                    resume()

            if sessions.activate_view():
                QTimer.singleShot(0, continued)
            return False
        if issue := self.workbench_issue():
            QMessageBox.warning(panel, "工作台尚未就绪", issue)
            return False
        target = self.bound_context()
        labels = self.labels(sessions.values)
        if target is None or not target.project_id or not target.variant_id or not labels.get("available", True):
            QMessageBox.warning(
                panel,
                "当前对话仅供浏览",
                labels.get("reason") or "此对话没有完整的工程与版本绑定。请在目标工程中新建对话。",
            )
            return False
        switch = self._navigation.get("switch_project")
        if switch is None:
            QMessageBox.warning(panel, "无法切换工程", "当前窗口没有工程切换服务，请打开对应工程与版本后重试。")
            return False
        generation = sessions.generation
        if not self.confirm_switch(action, labels):
            return False
        if generation != sessions.generation or sessions.closed:
            return False
        self.switching = True
        self.refresh_banner()
        completed = False

        def finished(success):
            nonlocal completed
            if completed:
                return
            completed = True
            self.switching = False
            if sessions.closed:
                return
            self.refresh_banner()
            if generation != sessions.generation or target != self.bound_context():
                return
            if success and self.matches() and sessions.activate_view():
                resume()

        try:
            switch(target, finished)
        except Exception:
            logger.exception("Could not switch to the conversation's workspace")
            finished(False)
            if not sessions.closed:
                QMessageBox.warning(panel, "切换工程失败", "切换服务发生错误，内容尚未发送。请检查工程状态后重试。")
        return False

    def confirm_switch(self, action, labels):
        dialog = QMessageBox(self.panel)
        same_project = self.sessions.values.get("project_id") == self.identity()[0]
        target = "版本" if same_project else "工程与版本"
        dialog.setWindowTitle(f"切换到对话所属{target}")
        dialog.setText(
            f"此对话属于「{labels['project_name']} / {labels['variant_name']}」。\n"
            f"需要先切换到该{target}，才能{action}。是否切换？"
        )
        accept = dialog.addButton(f"切换并{action}", QMessageBox.ButtonRole.AcceptRole)
        cancel = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.exec()
        return dialog.clickedButton() is accept

    def changed(self, *_):
        if self.sessions.closed:
            return
        self.sessions.refresh()
        binding = self._request_activity()
        if binding is None or binding.closed:
            return
        same_scope = self._same_scope()
        session_id = self.sessions.values.get("session_id")
        if not same_scope:
            self._resume_session_id = None
        if not same_scope or self.workbench_issue():
            if binding.active:
                self.suspended = True
                self._resume_session_id = session_id if same_scope else None
                binding.set_active(False)
        elif session_id and self._resume_session_id == session_id and self.panel.isVisible():
            self.resume_execution()

    def set_panel_visible(self, visible):
        binding = self._request_activity()
        if self.sessions.closed or binding is None or binding.closed:
            return
        self.suspended = visible and self.sessions.commands is not None and not self.ready()
        self._resume_session_id = (
            self.sessions.values.get("session_id") if self.suspended and self._same_scope() else None
        )
        active = visible and not self.suspended
        if active != binding.active:
            binding.set_active(active)

    def resume_execution(self):
        if not self.suspended or not self.ready():
            return
        self.suspended = False
        self._resume_session_id = None
        binding = self._request_activity()
        if binding is not None and not binding.closed:
            binding.set_active(True)

    def refresh_banner(self):
        sessions = self.sessions
        if self.switching:
            self.banner.show_notice(
                "正在切换", "工程与版本加载完成后，将继续本次操作。", icon="clock-hour-3", kind="switching"
            )
        elif sessions.loading:
            self.banner.show_notice("正在读取", "正在加载对话历史…", icon="clock-hour-3", kind="loading")
        elif sessions.values and (issue := self.workbench_issue()):
            opening = getattr(self.context, "project_opening", False)
            self.banner.show_notice(
                "工程加载中" if opening else "工程尚未就绪",
                issue,
                state="info" if opening else "warning",
                icon="clock-hour-3" if opening else "alert-triangle",
                kind="workbench-pending",
            )
        elif sessions.values and not self.matches():
            labels = self.labels(sessions.values)
            if labels.get("available"):
                same_project = sessions.values.get("project_id") == self.identity()[0]
                target = "版本" if same_project else "工程"
                self.banner.show_notice(
                    f"其他{target} · 仅浏览",
                    f"对话属于「{labels['project_name']} / {labels['variant_name']}」。"
                    f"发送或继续操作时，需确认切换{target}。",
                    kind="other-variant" if same_project else "other-project",
                )
            else:
                self.banner.show_notice(
                    "仅供浏览",
                    labels.get("reason") or "此对话未绑定可用的工程与版本。请在目标工程中新建对话。",
                    state="muted",
                    kind="unavailable",
                )
        else:
            # A detached preview can already match the workbench. Displaying it
            # does not activate or resume it; the explicit execution guard does.
            self.banner.clear()

    def apply_theme(self, theme):
        self.banner.apply_theme(theme)
