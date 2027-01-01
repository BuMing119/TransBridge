# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Editing helpers for the release form. No online actions are initiated here."""

from collections.abc import Callable
from dataclasses import replace

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QBoxLayout, QMenu, QPlainTextEdit, QVBoxLayout, QWidget

from transbridge.application.nexus.contracts import NexusAccount, NexusError, Selection
from transbridge.application.nexus.drafts import DraftTarget, ReleaseDraft, ReleasePreset
from transbridge.application.nexus.release_plan import ReleaseMetadata, ReleasePlan, ReleaseScope
from transbridge.application.nexus.release_text import (
    MigrationCounts,
    changelog_draft,
    description_diff,
    render_description,
)
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox
from transbridge.ui.foundation.components.review import style_readonly_field
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout

from .batch_editor import BatchEditor
from .presentation import action, note


def _column(parent):
    layout = QVBoxLayout(parent)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    layout.setAlignment(Qt.AlignmentFlag.AlignTop)
    return layout


def _buttons(layout, *buttons):
    row = FilterFlowLayout()
    row.setSpacing(6)
    for button in buttons:
        row.addWidget(button)
    layout.addLayout(row)


def _editor(label, *, readonly=False):
    editor = QPlainTextEdit()
    editor.setTabChangesFocus(True)
    editor.setAccessibleName(label)
    editor.setMinimumHeight(3 * editor.fontMetrics().lineSpacing() + 16)
    editor.setMaximumHeight(5 * editor.fontMetrics().lineSpacing() + 16)
    if readonly:
        style_readonly_field(editor)
    else:
        ComponentStyle.apply_static(editor, ComponentKind.INPUT)
    return editor


def _insert_menu(editor):
    button = action("插入", None, icon="plus", quiet=True)
    button.setAccessibleName("在正文模板中插入字段")
    menu = QMenu(button)
    for label, variable in (
        ("页面名", "$mod"),
        ("作者", "$author"),
        ("文件名", "$name"),
        ("版本号", "$version"),
        ("文件描述", "$description"),
    ):
        menu.addAction(f"{label}    {variable}").triggered.connect(
            lambda _, value=variable: editor.insertPlainText(value)
        )
    button.setMenu(menu)
    return button


class AdvancedOptions(QWidget):
    batch_requested = pyqtSignal(object)
    batch_size_changed = pyqtSignal(int)

    def __init__(
        self,
        parent: QWidget,
        *,
        jobs,
        current: Callable[[], ReleasePlan | None],
        address: Callable[[], tuple[NexusAccount, Selection, ReleaseScope] | None],
        apply: Callable[[ReleaseMetadata], None],
        fields: Callable[[], ReleaseMetadata],
        select_archive: Callable[[str, str], None],
        scheme_name: Callable[[str], str] = lambda _: "",
        store=None,
        journal=None,
    ):
        super().__init__(parent)
        if store is None:
            from transbridge.persistence.nexus.drafts import DraftStore

            store = DraftStore
        self._jobs = jobs
        self._store = store
        self._journal = journal
        self._current = current
        self._address = address
        self._apply = apply
        self._fields = fields
        self._select_archive = select_archive
        self._request = 0
        self._migration = None
        self._log_source = None
        self._preview = None
        layout = _column(self)
        self._tools = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self._tools.setSpacing(12)
        self._tool = ElidedComboBox()
        self._tool.addItems(["发布草稿", "更新日志", "页面模板", "多文件发布"])
        self._tool.setAccessibleName("选择发布工具")
        ComponentStyle.apply_static(self._tool, ComponentKind.INPUT)
        self._tool.setMinimumWidth(self._tool.fontMetrics().horizontalAdvance("多文件发布") + 64)
        self._tools.addWidget(self._tool, 0, Qt.AlignmentFlag.AlignTop)
        self._status = note()
        self._batch = BatchEditor(self, current, scheme_name=scheme_name)
        self._batch.message.connect(self._message)
        self._batch.review_requested.connect(self.batch_requested)
        self._batch.size_changed.connect(self.batch_size_changed)
        self._pages = (self._draft_panel(), self._log_panel(), self._template_panel(), self._batch)
        body = QWidget()
        content = _column(body)
        for index, widget in enumerate(self._pages):
            content.addWidget(widget)
            widget.setVisible(index == 0)
        content.addWidget(self._status)
        self._status.hide()
        self._tools.addWidget(body, 1)
        layout.addLayout(self._tools)
        self._tool.currentIndexChanged.connect(self._select_tool)

    def _select_tool(self, index: int) -> None:
        self._message("")
        for position, page in enumerate(self._pages):
            page.setVisible(position == index)
        self.refresh()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self.refresh()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        down = event.size().width() < self._tool.minimumWidth() + 420
        self._tools.setDirection(QBoxLayout.Direction.TopToBottom if down else QBoxLayout.Direction.LeftToRight)

    def _draft_panel(self) -> QWidget:
        panel = QWidget()
        layout = _column(panel)
        self._draft_note = note()
        self._save_button = action("保存草稿", lambda: self._invoke(self._save), icon="book")
        self._restore_button = action("恢复草稿", lambda: self._invoke(self._restore), quiet=True)
        _buttons(layout, self._save_button, self._restore_button)
        layout.addWidget(self._draft_note)
        return panel

    def _log_panel(self) -> QWidget:
        panel = QWidget()
        layout = _column(panel)
        self._generate_button = action("生成日志建议", lambda: self._invoke(self._generate), icon="list-details")
        self._log_note = note()
        self._log = _editor("更新日志建议")
        self._log.hide()
        self._use_log_button = action("填入更新日志", lambda: self._invoke(self._use_log), icon="circle-check")
        self._use_log_button.hide()
        layout.addWidget(self._log_note)
        layout.addWidget(self._log)
        _buttons(layout, self._generate_button, self._use_log_button)
        return panel

    def _template_panel(self) -> QWidget:
        panel = QWidget()
        layout = _column(panel)
        self._template = _editor("BBCode 页面模板")
        self._template.setPlaceholderText("输入页面正文，或插入文件名和版本号。支持 BBCode。")
        self._preset = action("预设", None, icon="book", quiet=True)
        menu = QMenu(self._preset)
        menu.addAction("保存为预设").triggered.connect(lambda: self._invoke(self._save_preset))
        menu.addAction("使用预设").triggered.connect(lambda: self._invoke(self._load_preset))
        self._preset.setMenu(menu)
        layout.addWidget(note("预设会保留正文模板、文件分类和描述。"))
        layout.addWidget(self._template)
        self._preview_button = action("对比正文", lambda: self._invoke(self._show_diff), icon="list-details")
        _buttons(layout, _insert_menu(self._template), self._preset, self._preview_button)
        self._diff = _editor("页面正文改动，减号为原文，加号为新内容", readonly=True)
        self._accept = action("填入页面正文", lambda: self._invoke(self._use_description), icon="circle-check")
        layout.addWidget(self._diff)
        layout.addWidget(self._accept, alignment=Qt.AlignmentFlag.AlignLeft)
        self._template.textChanged.connect(self._invalidate_diff)
        self._invalidate_diff()
        return panel

    def refresh(self) -> None:
        if not self.isVisible():
            return
        address = self._address()
        plan = self._current()
        page = self._tool.currentIndex()
        if page == 0:
            self._save_button.setVisible(plan is not None)
            self._restore_button.setVisible(address is not None)
            self._draft_note.setText(
                "只保存在这台电脑上，不会上传。"
                if plan
                else "选好汉化包后可以保存新草稿。"
                if address
                else "请先选择汉化页面。"
            )
        elif page == 1:
            self._generate_button.setVisible(plan is not None)
            self._log_note.setText(
                "根据汉化包和原文的变化起草，填入前可以修改。" if plan else "请先选择汉化页面和汉化包。"
            )
            self._use_log_button.setText("替换更新日志" if self._fields().changelog else "填入更新日志")
            self._use_log_button.setVisible(bool(plan and self._log_source == plan))
            if self._log_source and self._log_source != plan:
                self._log_note.setText("发布信息已更改，请重新生成日志建议。")
        elif page == 2:
            if self._preview and self._preview[:2] != (address, self._fields()):
                self._invalidate_diff()
        elif page == 3:
            self._batch.refresh()

    def reset(self) -> None:
        self._request += 1
        self._tool.setCurrentIndex(0)
        self.clear_batch()
        self._migration = None
        self._log_source = None
        self._log.clear()
        self._log.hide()
        self._use_log_button.hide()
        self._template.clear()
        self._invalidate_diff()
        self._message("")

    def clear_batch(self) -> None:
        self._batch.clear()

    def set_migration(self, project_id, source_ids, preview) -> None:
        self._migration = MigrationCounts.committed(project_id, source_ids, preview)

    def _invoke(self, action) -> None:
        try:
            self._message("")
            action()
        except NexusError as exc:
            self._message(str(exc))

    def _message(self, text: str) -> None:
        self._status.setText(text)
        self._status.setVisible(bool(text))

    def _run(self, title, action, done) -> None:
        self._request += 1
        request = self._request
        address = self._address()
        fields = self._fields()
        template = self._template.toPlainText()
        self._message(title)

        def finish(result):
            if request != self._request:
                return
            if address != self._address() or fields != self._fields() or template != self._template.toPlainText():
                self._message("发布信息已更改，请重试。")
                return
            self._invoke(lambda: done(result))

        def failed(message):
            if request == self._request:
                self._message(message)

        self._jobs.submit(title, lambda cancelled, progress: action(), finish, failed)

    def _require_plan(self) -> ReleasePlan:
        plan = self._current()
        if not plan:
            raise NexusError("请先选择汉化包和汉化页面。")
        return plan

    def _save(self) -> None:
        plan = self._require_plan()
        target = DraftTarget.capture(plan.account, plan.selection, plan.scope)
        draft = ReleaseDraft.capture(plan)
        self._run(
            "正在保存草稿…",
            lambda: self._store().save(target, draft),
            lambda _: self._message("草稿已保存。"),
        )

    def _restore(self) -> None:
        address = self._address()
        if not address:
            raise NexusError("请先连接账号并选择汉化页面。")
        target = DraftTarget.capture(*address)
        selected = self._current()

        def restore():
            draft = self._store().load(target, without_receipt=selected is None)
            if not draft:
                raise NexusError("此账号在这台电脑上还没有该文件的草稿。")
            if selected and selected.archive.sha256 == draft.archive_sha256:
                draft = replace(draft, archive_path=selected.archive.path)
            draft.check_archive()
            return draft

        def apply(draft):
            if self._current() != selected:
                raise NexusError("汉化包已更换，请重新恢复草稿。")
            self._apply(draft.restore(self._fields()))
            if not selected or selected.archive.sha256 != draft.archive_sha256:
                self._select_archive(draft.archive_path, draft.archive_sha256)
                self._message("此汉化包未关联工程。要记录发布进度，请从工程导出后再发布。")
            else:
                self._message("草稿已恢复，请重新检查页面和归档选项。")

        self._run("正在检查草稿和汉化包…", restore, apply)

    def _save_preset(self) -> None:
        fields = self._fields()
        preset = ReleasePreset(fields.category, fields.description, self._template.toPlainText())
        self._run(
            "正在保存预设…",
            lambda: self._store().save_preset(preset),
            lambda _: self._message("已保存预设。"),
        )

    def _load_preset(self) -> None:
        def apply(preset):
            if not preset:
                raise NexusError("还没有预设。先写好正文模板，再选择“保存为预设”。")
            self._template.setPlainText(preset.template)
            self._apply(preset.apply(self._fields()))
            self._message("已填入分类、描述和正文模板。")

        self._run("正在读取预设…", lambda: self._store().load_preset(), apply)

    def _generate(self) -> None:
        plan = self._require_plan()
        migration = self._migration
        journal = self._journal
        previous = self._log.toPlainText()

        def generate():
            records = journal().list_records(plan.account.account_id, project_id=plan.scope.project_id)
            return changelog_draft(plan, migration, records=records)

        def show(text):
            if self._current() != plan or self._log.toPlainText() != previous:
                raise NexusError("汉化包或日志已更改，请重新生成。")
            self._log_source = plan
            self._log.setPlainText(text)
            self._log.show()
            self._log.setFocus()
            self.refresh()

        if journal is not None and plan.selection.file:
            self._run("正在查看发布记录…", generate, show)
        else:
            show(changelog_draft(plan, migration))

    def _use_log(self) -> None:
        text = self._log.toPlainText()
        if not text.strip() or self._log_source != self._require_plan():
            raise NexusError("请为当前汉化包重新生成日志建议。")
        self._apply(replace(self._fields(), changelog=text))
        self._log_source = self._current()
        self.refresh()
        self._message("更新日志已填入，发布前可以修改。")

    def _invalidate_diff(self) -> None:
        if self._preview:
            self._message("")
        self._preview = None
        self._diff.clear()
        self._diff.hide()
        self._accept.hide()

    def _show_diff(self) -> None:
        self._invalidate_diff()
        address = self._address()
        if not address:
            raise NexusError("请先选择汉化页面。")
        fields = self._fields()
        page = address[1].page
        text = render_description(self._template.toPlainText(), page, fields)

        def show(diff):
            if not diff:
                raise NexusError("正文没有变化。")
            self._preview = (address, fields, text)
            self._diff.setPlainText(diff)
            self._diff.show()
            self._accept.show()
            self._diff.setFocus()
            self._message("“−”为删除的内容，“+”为新增的内容。")

        self._run("正在对比页面正文…", lambda: description_diff(page, text), show)

    def _use_description(self) -> None:
        if not self._preview or self._preview[:2] != (self._address(), self._fields()):
            raise NexusError("请先对比页面正文。")
        self._apply(replace(self._fields(), page_description=self._preview[2]))
        self._invalidate_diff()
        self._message("已勾选修改页面正文。确认发布后网站才会更新。")
