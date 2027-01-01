# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Discover interrupted task manifests and offer explicit, nonblocking recovery."""

from __future__ import annotations

import logging
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout

from transbridge.ui.workers import ApiWorker

from .task_widget_style import configure_task_button, configure_task_host

INTERRUPTED_STATES = frozenset({"preparing", "running", "applying", "pending_confirmation", "interrupted"})
RECOVERABLE_STATES = INTERRUPTED_STATES | {"partial", "failed", "cancelled", "error", "completed"}
logger = logging.getLogger(__name__)


def matches_version(record, identity):
    return identity is not None and (str(record.get("project_id")), str(record.get("variant_id"))) == tuple(
        str(value) for value in identity
    )


def recovery_summary(record):
    total = record.get(
        "scope_count",
        sum(len(source.get("translate_keys", ())) + len(source.get("polish_keys", ())) for source in record["sources"]),
    )
    completed = record.get("saved_count")
    progress = f"原任务范围 {total} 条"
    if completed is not None:
        progress += f" · 已保存候选 {completed} 条（继续时重新校验）"
    else:
        progress += " · 已保存进度将在继续时核验"
    if record.get("legacy"):
        progress += " · 旧任务，按当前配置接续并重新校对"
    return progress


def read_recovery_records(directory, *, project_id=None, variant_id=None, states=None, task_store=None):
    if task_store is not None:
        return task_store.recovery().list_summaries(project_id=project_id, variant_id=variant_id, states=states)
    from transbridge.application.translation.legacy_task_recovery import discover_legacy_records
    from transbridge.application.translation.task_recovery import TaskRecoveryStore

    store = TaskRecoveryStore(directory / "ai-task-recovery")
    saved_records = store.list_summaries()
    known = {record["task_id"] for record in saved_records}
    claimed_origins = {record.get("origin_task_id") for record in saved_records}
    records = saved_records + tuple(
        record
        for record in discover_legacy_records(
            directory,
            known=known | claimed_origins,
            summaries=True,
            project_id=project_id,
            variant_id=variant_id,
            states=states,
        )
        if record["task_id"] not in known and record["task_id"] not in claimed_origins
    )
    return tuple(
        record
        for record in records
        if (
            (project_id is None or str(record.get("project_id")) == str(project_id))
            and (variant_id is None or str(record.get("variant_id")) == str(variant_id))
            and (states is None or record.get("state") in states)
        )
    )


def load_selected_recovery(directory, summary, *, task_store=None):
    from transbridge.application.translation.legacy_task_recovery import discover_legacy_records
    from transbridge.application.translation.task_recovery import TaskRecoveryStore
    from transbridge.application.translation.task_result_recovery import load_recovery_results

    if task_store is not None:
        store = task_store.recovery()
        record = store.load(summary["task_id"])
        record["results"] = load_recovery_results(store, record)
        return record
    if summary.get("legacy"):
        records = discover_legacy_records(directory, task_id=summary["task_id"])
        if not records:
            raise ValueError("旧任务缺少可验证的输入或检查点，原记录已保留。")
        return records[0]
    store = TaskRecoveryStore(directory / "ai-task-recovery")
    record = store.load(summary["task_id"])
    record["results"] = load_recovery_results(store, record)
    return record


class TaskRecoveryPrompt(QDialog):
    deferred = pyqtSignal()

    def __init__(self, registry, record):
        super().__init__()
        self.setWindowTitle("发现未完成的 AI 任务")
        configure_task_host(self)
        layout = QVBoxLayout(self)
        label = QLabel(
            f"时间：{record.get('created_at', '')[:19].replace('T', ' ')}\n"
            f"处理内容：{'、'.join(source['label'] for source in record['sources'])}\n"
            f"{recovery_summary(record)}\n\n"
            + (
                "旧任务没有完整配置快照。继续任务会先打开配置界面，使用当前配置核验候选译文并重新校对；"
                "确认开始后才会调用 AI。"
                if record.get("legacy")
                else "继续任务会按原配置接续处理，并重新核验已保存进度；"
                "重新开始会打开 AI 翻译配置界面，不复用原任务进度。"
            )
        )
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        layout.addWidget(label)
        buttons = QHBoxLayout()
        self.continue_button = QPushButton("继续任务")
        self.restart_button = QPushButton("重新开始")
        self.later_button = QPushButton("稍后处理")
        for button in (self.continue_button, self.restart_button, self.later_button):
            configure_task_button(button, primary=button is self.continue_button)
        for button, restart in ((self.continue_button, False), (self.restart_button, True)):
            button.clicked.connect(lambda _checked=False, restart=restart: self._choose(registry, record, restart))
            buttons.addWidget(button)
        self.later_button.clicked.connect(self._defer)
        buttons.addWidget(self.later_button)
        layout.addLayout(buttons)
        self.resize(500, self.sizeHint().height())

    def _defer(self):
        self.deferred.emit()
        self.reject()

    def _choose(self, registry, record, restart):
        if registry.request_recovery(record, restart=restart):
            self.accept()
        else:
            self.reject()


class TaskRecoveryDiscovery(QObject):
    def __init__(self, registry):
        super().__init__(registry)
        self.registry = registry
        self.worker = None
        self.dialogs = []
        self._scope = None
        self._seen = set()
        self._deferred = set()
        self._reoffer = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.discover)
        for name in ("project_changed", "variant_changed"):
            signal = getattr(registry.ctx, name, None)
            if signal is not None:
                signal.connect(self.schedule)
        self.schedule()

    def schedule(self, *_):
        if not self.registry.shutting_down and getattr(self.registry.ctx, "task_store", None) is None:
            self.timer.start(0)

    def scope(self):
        directory = self.registry.directory_provider()
        identity = getattr(self.registry.ctx, "active_version_identity", None)
        return (Path(directory), tuple(identity)) if directory and identity else None

    def reoffer_deferred(self, on_clear):
        """Recheck postponed tasks before opening a new AI configuration window."""
        scope = self.scope()
        if self.registry.shutting_down or scope is None:
            return False
        if not any(saved_scope == scope for saved_scope, _ in self._deferred):
            return False
        for dialog in self.dialogs:
            if getattr(dialog, "recovery_scope", None) == scope and dialog.isVisible():
                dialog.raise_()
                dialog.activateWindow()
                return True
        self._reoffer = (scope, on_clear)
        self._scope = None
        self.schedule()
        return True

    def discover(self):
        if self.registry.shutting_down or self.worker is not None:
            return
        if getattr(self.registry.ctx, "project_opening", False):
            self.timer.start(100)
            return
        scope = self.scope()
        if scope == self._scope:
            return
        self._scope = scope
        reoffer, self._reoffer = self._reoffer, None
        for dialog in self.dialogs:
            dialog.close()
        if scope is None:
            return
        directory, identity = scope

        def read():
            return read_recovery_records(
                directory,
                project_id=identity[0],
                variant_id=identity[1],
                states=INTERRUPTED_STATES,
                task_store=getattr(self.registry.ctx, "task_store", None),
            )

        def loaded(records):
            if self.registry.shutting_down or self.scope() != scope:
                return
            self.registry.recovery_error = ""
            shown = False
            eligible = set()
            for record in records:
                key = (directory, record["task_id"])
                deferred_key = (scope, record["task_id"])
                if (
                    self.registry.is_recovery_active(record["task_id"])
                    or not record.get("supported", True)
                    or record.get("state") not in INTERRUPTED_STATES
                    or not matches_version(record, identity)
                ):
                    continue
                eligible.add(deferred_key)
                if key in self._seen and not (reoffer and deferred_key in self._deferred):
                    continue
                self._seen.add(key)
                dialog = TaskRecoveryPrompt(self.registry, record)
                dialog.recovery_scope = scope
                dialog.deferred.connect(lambda key=deferred_key: self._deferred.add(key))
                dialog.accepted.connect(lambda key=deferred_key: self._deferred.discard(key))
                self.dialogs.append(dialog)
                dialog.show()
                shown = True
            self._deferred.difference_update({key for key in self._deferred if key[0] == scope and key not in eligible})
            if reoffer and reoffer[0] == scope and not shown:
                reoffer[1]()

        worker = ApiWorker(read, route_http_errors=False)
        self.worker = worker
        worker.result.connect(loaded)
        worker.error.connect(lambda error: self._failed(error) if self.scope() == scope else None)

        def finished():
            self.worker = None
            worker.deleteLater()
            if self.scope() != scope or self._reoffer is not None:
                self._scope = None
                self.schedule()

        worker.finished.connect(finished)
        worker.start()

    def _failed(self, _error):
        self.registry.recovery_error = "无法读取任务恢复信息。原任务和工程内容未被修改。"
        self.registry.changed.emit()
        if not self.registry.shutting_down and not any(view.isVisible() for view in self.registry.history_windows):
            dialog = QMessageBox()
            dialog.setWindowTitle("任务恢复信息读取失败")
            dialog.setTextFormat(Qt.TextFormat.PlainText)
            dialog.setText(self.registry.recovery_error)
            dialog.setInformativeText("请在 AI 任务记录中核对已保存的结果。")
            self.dialogs.append(dialog)
            dialog.show()

    def shutdown(self):
        self.timer.stop()
        self._reoffer = None
        for dialog in self.dialogs:
            dialog.close()
