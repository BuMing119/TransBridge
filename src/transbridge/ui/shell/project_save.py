# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Own coalesced current-project saves and Qt completion."""

import logging

from PyQt6.QtCore import QObject, QTimer

from transbridge.application.projects.save_result import translations_were_saved
from transbridge.ui.project_feedback import INCOMPLETE_SAVE_NOTICE, project_failure

from .saved_dictionary import SavedDictionarySource, SavedDictionaryWriter

_logger = logging.getLogger(__name__)


class ProjectSaveCoordinator(QObject):
    def __init__(self, host, *, save, on_save_result=None):
        super().__init__(host if isinstance(host, QObject) else None)
        self._host = host
        self._save = save
        self._callbacks = []
        self._on_save_result = on_save_result
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._try_start)
        self._waiting = False
        self._closed = False
        self._automatic = True
        self._target = None
        self._worker_factory = None
        self._dictionary_sources = {}
        self._dictionary_writer = SavedDictionaryWriter(self)
        self._dictionary_writer.changed.connect(self._refresh_dictionary)
        if isinstance(host, QObject):
            host.destroyed.connect(self.close)

    def _identity(self):
        return self._host.context.active_version_identity

    def _refresh_dictionary(self):
        if not self._closed:
            self._host.tool_windows.refresh_open_dictionary()

    def request(self, *, automatic, on_finished, worker_factory, include_dictionary=False, dictionary_source_key=None):
        host, context = self._host, self._host.context
        if self._closed:
            if on_finished is not None:
                QTimer.singleShot(0, lambda: on_finished(False))
            return True
        if getattr(context, "project_view_failed", False):
            safe = getattr(host, "close_pending", False) and not context.dirty
            if not automatic and not getattr(host, "close_pending", False):
                host.show_message("工作台未能加载，请重新打开工程后再保存。")
            if on_finished is not None:
                QTimer.singleShot(0, lambda: on_finished(safe))
            return True
        if host.foreground_worker is not None and host.foreground_worker.isRunning():
            if not automatic:
                host.show_message("另一项后台操作仍在进行，请稍候。")
            return False
        if host.project_open_worker is not None or getattr(context, "project_opening", False):
            if not automatic:
                host.show_message("项目仍在打开，请稍候。")
            return False
        if self._waiting and self._identity() != self._target:
            self._finish(False, context, self._automatic, cancelled=True)
        if include_dictionary:
            try:
                source = SavedDictionarySource.capture(context, source_key=dictionary_source_key)
                if source is not None:
                    self._dictionary_sources[(source.identity, dictionary_source_key or context.active_key)] = source
            except Exception:
                _logger.exception("无法准备当前来源的词典条目")
        if on_finished is not None:
            self._callbacks.append(on_finished)
        if host.save_worker is not None:
            return True
        if self._waiting:
            if not automatic and self._automatic:
                self._automatic = False
                self._show_saving(False)
            return True
        self._waiting, self._automatic = True, automatic
        self._target, self._worker_factory = self._identity(), worker_factory
        self._show_saving(automatic)
        self._try_start()
        return True

    def _show_saving(self, automatic):
        workbench = self._host.workbench
        if not automatic:
            workbench.show_step2_progress(0, "正在保存项目…")
            workbench.setEnabled(False)
        saving = getattr(workbench.project_bar, "set_save_saving", None)
        if saving is not None:
            saving()

    def _try_start(self):
        if not self._waiting or self._closed:
            return
        host, context = self._host, self._host.context
        if self._identity() != self._target:
            self._finish(False, context, self._automatic, cancelled=True)
            return
        if (
            self._dictionary_writer.busy
            or host.project_open_worker is not None
            or getattr(context, "project_opening", False)
            or (host.foreground_worker is not None and host.foreground_worker.isRunning())
        ):
            self._timer.start(25)
            return
        self._waiting = False
        self._launch(self._save, context, self._automatic)

    def _launch(self, operation, context, automatic):
        host, worker, succeeded, incomplete = self._host, None, False, None
        receipt = None

        def saved(result):
            nonlocal succeeded, incomplete, receipt
            if hasattr(result, "is_success") and not result.is_success:
                if translations_were_saved(result):
                    succeeded = True
                    incomplete = INCOMPLETE_SAVE_NOTICE
                    return
                self._error(project_failure(result, "工程未能完整保存，请重试保存。"), diagnostic=True)
                return
            succeeded = True
            receipt = getattr(result, "value", None)

        def finished():
            if host.save_worker is worker:
                host.save_worker = None
            if receipt:
                self._dictionary_writer.submit(self._dictionary_sources.values(), receipt)
            self._finish(succeeded, context, automatic, incomplete=incomplete)

        try:
            worker = self._worker_factory(operation, route_http_errors=False)
            host.save_worker = worker
            worker.result.connect(saved)
            worker.error.connect(self._error)
            worker.finished.connect(finished)
            worker.start()
        except Exception as exc:
            _logger.exception("Cannot start project save worker")
            self._error(str(exc))
            finished()
            if worker is not None:
                worker.deleteLater()
            return
        host.workers.append(worker)

    def _error(self, message, *, diagnostic=False):
        if self._closed or self._identity() != self._target:
            return
        display = message if diagnostic else "工程未能完整保存，请重试保存。"
        failed = getattr(self._host.workbench.project_bar, "set_save_failed", None)
        if failed is not None:
            failed(display)
        if not self._host.close_pending:
            self._host.show_message(display, error=True)

    def _finish(self, succeeded, context, automatic, *, cancelled=False, incomplete=None):
        self._waiting = False
        self._dictionary_sources.clear()
        if not self._closed:
            self._timer.stop()
        host = self._host
        current = False
        callbacks, self._callbacks = self._callbacks, []
        try:
            if not self._closed:
                cancelled = cancelled or self._identity() != self._target
                dirty = bool(context.dirty)
                current = succeeded and not dirty and not cancelled
                if self._on_save_result is not None and not cancelled:
                    self._on_save_result(succeeded)
                if incomplete is not None and not cancelled:
                    if dirty:
                        host.workbench.project_bar.set_save_completed(dirty=True)
                    else:
                        host.workbench.project_bar.set_save_incomplete(incomplete)
                    host.show_message(incomplete)
                elif succeeded and not cancelled:
                    host.workbench.project_bar.set_save_completed(dirty=dirty)
                if succeeded and incomplete is None and not automatic and not cancelled:
                    if current:
                        host.workbench.project_bar.flash_saved()
                        host.show_message("项目已保存")
                    else:
                        host.show_message("保存完成，但仍有新的更改待保存")
                if not automatic and host.foreground_worker is None:
                    host.workbench.hide_step2_progress()
                if not automatic and not host.close_pending and not cancelled:
                    host.workbench.setEnabled(
                        not getattr(context, "project_opening", False)
                        and not getattr(context, "project_view_failed", False)
                    )
        except Exception:
            _logger.exception("Cannot acknowledge project save; current changes remain unsaved")
            current = False
        finally:
            for callback in callbacks:
                try:
                    callback(current)
                except Exception:
                    _logger.exception("Project save completion callback failed")

    def close(self, *_args):
        self._closed = True
        self._timer.stop()
        if self._waiting:
            self._finish(False, self._host.context, self._automatic, cancelled=True)
