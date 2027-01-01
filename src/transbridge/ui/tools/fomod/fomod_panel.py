# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""FOMOD file selection and translation task orchestration."""

from __future__ import annotations

from dataclasses import replace
import hashlib
import json
from pathlib import Path

from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.fomod.coverage import summary_text
from transbridge.application.fomod.review import ReviewOptions
from transbridge.config.language_profiles import discover_language_profiles
from transbridge.ui.foundation.accessibility import configure_accessible_widget, update_accessible_state
from transbridge.ui.foundation.components import (
    ComponentKind,
    ComponentStyle,
    SemanticState,
    configure_dialog,
)

from .form_view import build_archive_form
from .pipeline_worker import PipelineWorker as _PipelineWorker
from .workspace import FomodWorkspace, action


class FomodPanel(QDialog):
    def __init__(self, ctx=None, parent=None, *, operation_plan_facade=None):
        super().__init__(parent)
        configure_dialog(self)
        self._ctx = ctx
        self._worker = None
        self._operation_plan_facade = operation_plan_facade
        self._suggested_output = ""
        self._plan_dialog = None
        self._execution_status = "idle"
        self._report = None
        self._history = ()
        self.setWindowTitle("FOMOD 翻译")
        configure_accessible_widget(self, name="FOMOD 翻译", description="选择 MOD，翻译并另存为汉化包")
        self.resize(904, 606)
        self._build_ui()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.workspace = FomodWorkspace(self)
        self.workspace.review_accepted.connect(self._resume)
        self.workspace.choose_output.connect(self._pick_out)
        outer.addWidget(self.workspace)
        layout = QVBoxLayout(self.workspace.inputs)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self._form_scroll = build_archive_form(self, discover_language_profiles())
        layout.addWidget(self._form_scroll, 1)

        self._result_group = QWidget(self)
        results = QVBoxLayout(self._result_group)
        results.setContentsMargins(0, 0, 0, 0)
        self._result_title = QLabel(self._result_group)
        results.addWidget(self._result_title)
        self._result_text = QTextEdit()
        self._result_text.setReadOnly(True)
        self._result_text.setMinimumHeight(64)
        self._result_text.setMaximumHeight(120)
        configure_accessible_widget(self._result_text, name="FOMOD 翻译结果", state_text="尚无结果")
        ComponentStyle.apply_static(self._result_text, ComponentKind.NOTIFICATION)
        results.addWidget(self._result_text)
        self._result_group.hide()
        layout.addWidget(self._result_group)
        self._progress = QProgressBar()
        self._progress.setRange(0, 0)
        self._progress.hide()
        configure_accessible_widget(self._progress, name="FOMOD 翻译进度", state_text="尚未开始")
        ComponentStyle.apply_static(self._progress, ComponentKind.PROGRESS)
        layout.addWidget(self._progress)
        self._ready_hint = QLabel()
        self._ready_hint.setWordWrap(True)
        self._ready_hint.setAccessibleName("下一步操作")
        layout.addWidget(self._ready_hint)
        actions = QHBoxLayout()
        self._analyze_btn = action("预览", lambda: self._run(analyze=True))
        self._analyze_btn.setToolTip("查看可翻译的内容，不调用 AI，也不生成文件")
        self._review_btn = action("检查翻译", lambda: self._review(""))
        self._close_btn = action("关闭", self.close)
        self._run_btn = action("开始翻译", lambda: self._run(), primary=True)
        actions.addWidget(self._analyze_btn)
        actions.addWidget(self._review_btn)
        actions.addStretch(1)
        actions.addWidget(self._close_btn)
        actions.addWidget(self._run_btn)
        layout.addLayout(actions)
        self._advanced_toggle.toggled.connect(self._advanced_body.setVisible)
        self._new_edit.textChanged.connect(self._refresh_suggested_output)
        self._fmt_combo.currentIndexChanged.connect(self._refresh_suggested_output)
        for signal in (
            self._new_edit.textChanged,
            self._old_edit.textChanged,
            self._original_edit.textChanged,
            self._lang_combo.currentIndexChanged,
        ):
            signal.connect(self._clear_history)
        for signal in (
            self._original_edit.textChanged,
            self._new_edit.textChanged,
            self._old_edit.textChanged,
            self._out_edit.textChanged,
            self._keep_ext_edit.textChanged,
            self._strip_ext_edit.textChanged,
            self._preset_combo.currentIndexChanged,
            self._fmt_combo.currentIndexChanged,
            self._lang_combo.currentIndexChanged,
            self._ai_check.toggled,
        ):
            signal.connect(self._inputs_changed)
        self._inputs_changed()

    def _inputs_changed(self):
        if self.sender() not in (self._out_edit, self._fmt_combo, self._ai_check):
            self._report = None
            self.workspace.discard_editor()
        self._update_toggle.show_sources(
            bool(self._old_edit.text().strip()), bool(self._original_edit.text().strip()), len(self._history)
        )
        if self._execution_status not in {"idle", "waiting", "running"} and self._plan_dialog is None:
            self._result_group.hide()
            self._execution_status = "idle"
        custom_types = set().union(
            *(
                {item.strip().lower().lstrip(".") for item in editor.text().split(",") if item.strip()}
                for editor in (self._keep_ext_edit, self._strip_ext_edit)
            )
        )
        summary = self._preset_combo.currentText()
        if custom_types:
            summary += f"  ·  自定义 {len(custom_types)} 种文件"
        self._filter_summary.setText(summary)
        self._update_action_state()

    def _update_action_state(self):
        busy = self._plan_dialog is not None or self._execution_status in {"waiting", "running"}
        has_source = bool(self._new_edit.text().strip())
        ready = has_source and bool(self._out_edit.text().strip())
        self._form_body.setEnabled(not busy)
        self._run_btn.setEnabled(ready and not busy)
        self._analyze_btn.setEnabled(has_source and not busy)
        self._review_btn.setVisible(self._report is not None)
        self._review_btn.setEnabled(not busy)
        hint = "请选择保存位置" if has_source and not ready and not busy else ""
        self._ready_hint.setText(hint)
        self._ready_hint.setVisible(bool(hint))
        self._run_btn.setToolTip(hint or "另存为汉化包，原文件保持不变")

    def prefill_new_archive(self, path: str) -> None:
        """Populate a reviewed safe-drop path without starting the pipeline."""

        self._new_edit.setText(path)
        self._refresh_suggested_output()

    def _pick_new(self):
        p, _ = QFileDialog.getOpenFileName(self, "选择要翻译的 MOD", "", "压缩包 (*.7z *.zip *.rar)")
        if p:
            self._new_edit.setText(p)
            self._refresh_suggested_output()

    def _pick_old(self):
        p, _ = QFileDialog.getOpenFileName(self, "选择以前的汉化包", "", "压缩包 (*.7z *.zip *.rar)")
        if p:
            self._old_edit.setText(p)

    def _pick_original(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择以前的原版 MOD", "", "压缩包 (*.7z *.zip *.rar)")
        if path:
            self._original_edit.setText(path)

    def _clear_history(self):
        self._history = ()
        self._history_btn.setText("从翻译记录中选择…")

    def _choose_history(self):
        from .history_picker import choose_history

        if self._history:
            self._clear_history()
        else:
            rows = choose_history(self._ctx, self, self._lang_combo.currentData())
            if not rows:
                return
            self._history = rows
            self._history_btn.setText(f"移除以前的翻译（{len(rows)} 条）")
        self._inputs_changed()

    def _pick_out(self):
        p, _ = QFileDialog.getSaveFileName(
            self, "汉化包另存为", self._out_edit.text(), f"压缩包 (*.{self._fmt_combo.currentData()})"
        )
        if p:
            self._suggested_output = ""
            self._out_edit.setText(p)
            if self.workspace.editor is not None:
                self.workspace.editor.set_can_continue(True)

    def _refresh_suggested_output(self) -> None:
        """Suggest a safe sibling artifact so the common path needs no second picker."""

        current = self._out_edit.text().strip()
        if current and current != self._suggested_output:
            return
        source_text = self._new_edit.text().strip()
        if not source_text:
            self._suggested_output = ""
            self._out_edit.clear()
            return
        source = Path(source_text)
        if not source.name or source.name in {".", ".."}:
            self._suggested_output = ""
            self._out_edit.clear()
            return
        output_format = str(self._fmt_combo.currentData() or "zip")
        self._suggested_output = str(source.with_name(f"{source.stem}-translated.{output_format}"))
        self._out_edit.setText(self._suggested_output)

    def _collect_rules(self):
        """从 GUI 收集 FilterRules：预设套 + 自定义扩展名。"""
        from transbridge.fileops import FilterRules

        rules = FilterRules.from_preset(self._preset_combo.currentData())
        # 自定义保留
        keep_txt = self._keep_ext_edit.text().strip()
        if keep_txt:
            for ext in keep_txt.split(","):
                ext = ext.strip().lower()
                if ext and not ext.startswith("."):
                    ext = "." + ext
                if ext:
                    rules.keep_exts.add(ext)
                    rules.strip_exts.discard(ext)
        # 自定义剔除
        strip_txt = self._strip_ext_edit.text().strip()
        if strip_txt:
            for ext in strip_txt.split(","):
                ext = ext.strip().lower()
                if ext and not ext.startswith("."):
                    ext = "." + ext
                if ext:
                    rules.strip_exts.add(ext)
                    rules.keep_exts.discard(ext)
        return rules

    def _review(self, source=""):
        if self._report is None:
            return
        if self.width() < 1040 or self.height() < 690:
            available = self.screen().availableGeometry()
            self.resize(
                max(self.width(), min(1080, available.width() - 48)),
                max(self.height(), min(720, available.height() - 72)),
            )
        self.workspace.open_editor(
            self._report,
            context=self._ctx,
            source=source,
            has_output=bool(self._out_edit.text().strip()),
            ai=self._ai_check.isChecked(),
        )

    def _resume(self, editor):
        report = self._report
        if self._plan_dialog is not None:
            self._plan_dialog.reject()
        self.workspace.show_inputs()
        if editor.save_personal:
            self._save_personal(report)
            return
        options = report.resume(editor.decisions, retry_failed=editor.retry_failed)
        if report.status == "analysis" and self._review_check.isChecked():
            options = replace(options, review_before_publish=True)
        self._run(options=options)

    def _save_personal(self, report):
        from transbridge.fomod.personal_dictionary import save_personal
        from transbridge.ui.workers import ApiWorker

        self._show_plan_status("running", "正在存入个人词典…")
        self._worker = ApiWorker(
            save_personal,
            report,
            getattr(self._ctx, "dictionary_base_dir", None),
            getattr(self._ctx, "text_encoding_defaults", None),
            self._lang_combo.currentData(),
            route_http_errors=False,
            report_api_status=False,
        )
        self._worker.result.connect(self._saved)
        self._worker.error.connect(self._on_failed)
        self._worker.start()

    def _saved(self, message):
        self._show_plan_status("completed", message)

    def _run(self, *, analyze=False, options=None):
        if self._plan_dialog is not None:
            self._plan_dialog.raise_()
            return
        new = self._new_edit.text().strip()
        out = self._out_edit.text().strip()
        old = self._old_edit.text().strip() or None
        original = self._original_edit.text().strip() or None
        if not new or (not analyze and not out):
            QMessageBox.warning(self, "提示", "请选择 MOD 和保存位置")
            return
        fmt = self._fmt_combo.currentData()
        lang = self._lang_combo.currentData()
        ai = self._ai_check.isChecked() and not analyze
        rules = self._collect_rules()
        options = options or ReviewOptions(
            scope=rules.scope,
            analyze_only=analyze,
            review_before_publish=self._review_check.isChecked(),
            history=self._history,
        )
        if options.retry_failed:
            ai = True
        facade = self._operation_plan_facade or getattr(self._ctx, "operation_plan_facade", None)
        if facade is not None and hasattr(facade, "begin_fomod"):
            from transbridge.application.fomod import FomodTaskDraft

            config_payload = {
                "target_locale": lang,
                "ai_enabled": ai,
                "preset": self._preset_combo.currentData(),
                "keep": sorted(rules.keep_exts),
                "strip": sorted(rules.strip_exts),
            }
            config_hash = hashlib.sha256(
                json.dumps(config_payload, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            self._show_plan_status("waiting", "正在检查文件…")
            try:
                dialog = facade.begin_fomod(
                    self._ctx,
                    draft=FomodTaskDraft(
                        new,
                        out,
                        lang,
                        config_hash,
                        output_format=fmt,
                        old_archive=old,
                        old_original_archive=original,
                        options=options,
                        ai_enabled=ai,
                    ),
                    rules=rules,
                    parent=self.workspace.pages,
                )
            except (RuntimeError, TypeError, ValueError) as exc:
                self._on_failed(str(exc))
                return
            self._plan_dialog = dialog
            dialog.execution_status_changed.connect(self._show_plan_status)
            dialog.finished.connect(self._plan_closed)
            if hasattr(dialog, "report_available"):
                dialog.report_available.connect(self._display_report)
            if hasattr(dialog, "set_archive_name"):
                dialog.set_archive_name(Path(new).name)
            if hasattr(dialog, "start_if_safe"):
                dialog.start_if_safe()
            return
        self._show_plan_status("running", "正在读取安装包…" if analyze else "正在翻译…")
        base_dir = getattr(self._ctx, "dictionary_base_dir", None)
        game = getattr(self._ctx, "game_profile", None) or "skyrimse"
        source_locale = None
        defaults_repo = getattr(self._ctx, "text_encoding_defaults", None)
        if defaults_repo is not None:
            try:
                source_locale = defaults_repo.load().source_language
            except (OSError, RuntimeError, ValueError):
                source_locale = None
        self._worker = _PipelineWorker(
            new,
            old,
            out,
            fmt,
            lang,
            ai,
            rules,
            dictionary_base_dir=base_dir,
            old_original_archive=original,
            options=options,
            game=game,
            source_locale=source_locale,
        )
        self._worker.done.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _show_plan_status(self, status, text):
        self._execution_status = status
        self._result_title.setText({"failed": "未能完成", "cancelled": "已取消"}.get(status, ""))
        self._result_title.setVisible(bool(self._result_title.text()))
        self._result_group.show()
        self._progress.setVisible(status == "running")
        self._result_text.setPlainText(text)
        self._result_text.setProperty("tbStatusId", status)
        update_accessible_state(self._result_text, text)
        semantic = {
            "completed": SemanticState.SUCCESS,
            "failed": SemanticState.ERROR,
            "partial": SemanticState.WARNING,
            "cancelled": SemanticState.WARNING,
        }.get(status, SemanticState.INFO)
        ComponentStyle.apply_state(self._result_text, semantic)
        self._update_action_state()

    def _display_report(self, report, output):
        self._report = report
        if output:
            self._out_edit.setText(output)
        self.workspace.show_report(
            report,
            archive_name=Path(self._new_edit.text()).name,
            output=output,
            plan=self._plan_dialog,
            review=self._review,
        )
        self._update_action_state()
        if report.status in {"analysis", "review"}:
            self._review("" if report.rows else "files")

    def _plan_closed(self, result):
        self._plan_dialog = None
        self.workspace.show_inputs()
        if self._execution_status == "waiting":
            self._execution_status = "not-run"
            self._result_text.setProperty("tbStatusId", "not-run")
            self._result_text.setPlainText("已取消")
        self._result_group.hide()
        self._update_action_state()

    def reject(self):
        if self.workspace.back():
            return
        if self._plan_dialog is not None:
            self._plan_dialog.reject()
            return
        super().reject()

    def done(self, result):
        if self._worker is not None and self._worker.isRunning():
            return
        if self._plan_dialog is None or self._plan_dialog.close():
            super().done(result)

    def closeEvent(self, event):  # noqa: N802 - Qt override
        if self._worker is not None and self._worker.isRunning():
            event.ignore()
        elif self._plan_dialog is not None and not self._plan_dialog.close():
            event.ignore()
        else:
            super().closeEvent(event)

    def _on_done(self, result):
        d = result.to_dict() if hasattr(result, "to_dict") else result
        if report := getattr(result, "review", None):
            text = summary_text(report)
            if result.archive_path:
                text += f"\n输出位置  {result.archive_path}"
            self._show_plan_status("completed", text)
            self._result_group.hide()
            self._display_report(report, result.archive_path or "")
            return
        self._show_plan_status("completed", f"翻译完成\n{d.get('archive_path', '')}")

    def _on_failed(self, msg):
        self._show_plan_status("failed", str(msg))
