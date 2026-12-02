# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Coordinate durable completion and user notifications after result publication."""

from PyQt6.QtCore import QObject, QTimer


class TaskCompletion(QObject):
    def __init__(self, run):
        super().__init__(run)
        self.run = run
        self.pending = None
        self._last_notice = None
        self.save_error = ""
        self._timer = QTimer(self)
        self._timer.setInterval(25)
        self._timer.timeout.connect(self._deliver)

    def reset(self):
        self._timer.stop()
        self.pending = None
        self._last_notice = None
        self.save_error = ""

    def applied(self, selected, *, prepared=False, target_inactive=False):
        run = self.run
        run.applying = False
        if selected:
            if not prepared:
                run.entries.mark_applied(selected)
            run.logged.emit(f"已应用 {len(selected)} 条结果")
            run.translation_completed.emit()
        run.runtime_binding.synchronize()
        if run.cancelled or run.shutting_down:
            run._finish_cancelled()
            return
        failed = bool(run.entries.failed_keys)
        if failed and not target_inactive:
            run.state, run.status = "partial", "处理结束 · 有失败条目"
        else:
            run.session.finish()
            pending = sum(row.merge_status == "pending" for row in run.entries.entries.values())
            run.state = "partial" if failed else "completed"
            run.status = f"处理结束 · {pending} 条待合入" if pending else "处理结束"
            run.activity.finish(cancelled=False)
            run.runtime_binding.synchronize()
            if run.worker is None:
                run._close_client()
        if target_inactive:
            run.status = "处理结束 · 成果已保留，等待原项目版本"
        if run.session.can_save and not target_inactive:
            run.save_status = "成果已应用，等待项目保存"
        run._record()
        run.changed.emit()
        self.notify()

    def save(self):
        run = self.run
        if run.shutting_down or run.session.is_busy or not run.session.can_save:
            return
        self.reset()
        run.save_status = "正在保存项目"
        run.changed.emit()

        def saved(_):
            run.save_status = "项目已保存"
            if not run.cancelled:
                pending = run.entries.index.summary.unapplied
                run.status = (
                    f"项目已保存 · {pending} 条结果待合入"
                    if pending
                    else "已完成 · 项目已保存"
                    if run.session.completed
                    else "成功结果已保存 · 可重试失败条目"
                )
            run._record()
            run.changed.emit()
            self.notify()

        def failed(error):
            run.save_status = f"项目保存失败：{error}"
            run._record()
            run.changed.emit()
            self.notify(error=str(error))

        try:
            options = dict(on_success=saved, on_error=failed)
            options["background_validate"] = run.result_flow._validate_background
            run.session.save_translation(**options)
        except Exception as exc:
            failed(str(exc))

    def retry_record(self):
        self._last_notice = None
        self.run.records.retry()
        self.notify(error=self.save_error)

    def notify(self, *, error="", refresh_only=False):
        self.save_error = error
        self.pending = (self.run._attempt, error, refresh_only and self.pending is None)
        self._timer.start()

    def _deliver(self):
        run = self.run
        if run.shutting_down:
            self.reset()
            run.changed.emit()
            return
        if run.session.is_busy or run.running or run.records.busy or run.recovery.busy:
            return
        self._timer.stop()
        pending, self.pending = self.pending, None
        run.changed.emit()
        if pending is None or pending[0] != run._attempt or run.shutting_down:
            return
        notice = self.current_notice()
        signature = (run._attempt, notice)
        if signature != self._last_notice:
            self._last_notice = signature
            run.completion_notice.emit(dict(notice, refresh_only=pending[2]))

    def current_notice(self):
        run = self.run
        summary = run.entries.index.summary
        lines = []
        error = self.save_error
        if run.state in {"error", "failed"}:
            title = "任务未启动" if run.state == "error" else "应用结果失败"
            lines.append(run.status)
        elif run.cancelled:
            title = "任务已取消"
        elif error:
            title = "项目已保存，请检查任务成果" if run.session.project_saved else "项目保存失败"
            lines.append(error)
        elif summary.failed or summary.unapplied:
            title = "任务处理结束"
        else:
            title = "AI 任务已完成"
        if summary.applied:
            saved = "，项目已保存" if run.session.project_saved else "，项目尚未保存"
            lines.append(f"已应用 {summary.applied:,} 条{saved}。")
        if summary.failed:
            lines.append(f"失败 {summary.failed:,} 条。")
        if summary.unapplied:
            lines.append(f"待合入 {summary.unapplied:,} 条。")
        if summary.review:
            lines.append(f"有疑问 {summary.review:,} 条。")
        if summary.rejected:
            lines.append(f"未采纳 {summary.rejected:,} 条。")
        if run.records.error:
            lines.append("任务记录保存失败。")
        return {
            "title": title,
            "text": "\n".join(lines) or "没有应用新结果。",
            "error": bool(error or run.records.error or run.state in {"error", "failed"}),
        }
