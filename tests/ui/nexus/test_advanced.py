# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""User-driven draft, preview and batch actions without any publisher or live account."""

from dataclasses import replace
from zipfile import ZipFile

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QPushButton, QTabWidget
import pytest

from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusAccount, NexusError, Selection
from transbridge.application.nexus.journal import ReleaseIntent, ReleaseRecord, ReleaseStep
from transbridge.application.nexus.release_plan import ReleaseMetadata, ReleasePlan, inspect_archive
from transbridge.persistence.nexus.drafts import DraftStore
from transbridge.ui.nexus.advanced import AdvancedOptions


class Editor:
    def __init__(self, path):
        with ZipFile(path, "w") as archive:
            archive.writestr("Chinese.esp", b"sample")
        self.plan = ReleasePlan(
            NexusAccount(1, "Alice"),
            Selection(ModPage(2, "mod", "汉化", description="旧内容", can_publish=True)),
            inspect_archive(path),
            ReleaseMetadata("Chinese", "1.0", description="测试描述"),
        )
        self.queue = []
        self.reselected = []
        self.batch = []
        self.records = ()

    def list_records(self, account_id, *, project_id):
        assert account_id == self.plan.account.account_id and project_id == self.plan.scope.project_id
        return self.records

    def submit(self, title, work, done, failed):
        self.queue.append((work, done, failed))

    def finish(self):
        work, done, failed = self.queue.pop(0)
        try:
            value = work(lambda: False, lambda *_: None)
        except NexusError as exc:
            failed(str(exc))
        else:
            done(value)
        QApplication.processEvents()

    def address(self):
        return self.plan.account, self.plan.selection, self.plan.scope

    def apply(self, metadata):
        self.plan = replace(self.plan, metadata=metadata)


@pytest.fixture
def options(own_window, tmp_path):
    editor = Editor(tmp_path / "Chinese.zip")
    panel = own_window(
        AdvancedOptions(
            None,
            jobs=editor,
            current=lambda: editor.plan,
            address=editor.address,
            fields=lambda: editor.plan.metadata,
            apply=editor.apply,
            store=lambda: DraftStore(tmp_path / "drafts.sqlite3"),
            journal=lambda: editor,
            select_archive=lambda *args: editor.reselected.append(args),
            scheme_name=lambda _: "作者译名",
        )
    )
    panel.batch_requested.connect(editor.batch.append)
    panel.resize(360, 500)
    panel.show()
    QApplication.processEvents()
    return panel, editor


def _press(panel, label):
    button = next(button for button in panel.findChildren(QPushButton) if button.text() == label)
    assert button.isVisible() and button.isEnabled()
    button.setFocus()
    QTest.keyClick(button, Qt.Key.Key_Space)
    QApplication.processEvents()


def _choose_tool(panel, label):
    combo = panel._tool
    combo.setFocus()
    QTest.keyClick(combo, Qt.Key.Key_Home)
    for _ in range(combo.findText(label)):
        QTest.keyClick(combo, Qt.Key.Key_Down)
    QApplication.processEvents()
    assert combo.currentText() == label


def _choose_preset(panel, label):
    next(action for action in panel._preset.menu().actions() if action.text() == label).trigger()
    QApplication.processEvents()


def test_only_selected_tool_is_visible_and_narrow_width_remains_usable(options):
    panel, _ = options
    assert not panel.findChildren(QTabWidget)
    for width in (740, 330, 290):
        panel.resize(width, 420)
        for tool in ("发布草稿", "更新日志", "页面模板", "多文件发布"):
            _choose_tool(panel, tool)
            assert panel.width() == width
            assert sum(page.isVisible() for page in panel._pages) == 1
            assert not panel._diff.isVisible() and not panel._log.isVisible()
            assert not panel._batch._items.isVisible()
            for button in panel.findChildren(QPushButton):
                if button.isVisible():
                    assert button.mapTo(panel, button.rect().topRight()).x() < width


def test_draft_does_not_replace_changed_form_or_reselect_identical_artifact(options):
    panel, editor = options
    before = editor.plan
    _press(panel, "保存草稿")
    editor.finish()
    _press(panel, "恢复草稿")
    editor.apply(ReleaseMetadata("New", "2"))
    editor.finish()
    assert editor.plan.metadata.name == "New" and "更改" in panel._status.text()
    _press(panel, "恢复草稿")
    editor.finish()
    assert editor.plan == before and not editor.reselected
    _choose_tool(panel, "更新日志")
    _press(panel, "生成日志建议")
    assert not editor.plan.metadata.changelog
    panel._log.setPlainText("核对过的内容")
    _press(panel, "填入更新日志")
    assert editor.plan.metadata.changelog == "核对过的内容"
    panel._log.setPlainText("修订内容")
    _press(panel, "替换更新日志")
    assert editor.plan.metadata.changelog == "修订内容"
    assert not editor.plan.confirmed_digest and not editor.batch


def test_log_suggestion_uses_local_records_and_never_overwrites_new_input(options):
    panel, editor = options
    before = editor.plan
    older = replace(before, archive=replace(before.archive, members=("Old.esp",), sha256="d" * 64))
    editor.records = (
        ReleaseRecord(
            "id",
            "run",
            ReleaseIntent.from_plan(older),
            (ReleaseStep("file", "done", 2),),
            1,
            2,
            file_id="file",
            version_id="old",
        ),
    )
    editor.plan = replace(
        before,
        selection=Selection(
            before.selection.page, ModFile("mod", "file", "Chinese"), (FileVersion("file", "old", "1.0"),)
        ),
    )
    _choose_tool(panel, "更新日志")
    _press(panel, "生成日志建议")
    panel._log.setPlainText("手工输入")
    editor.finish()
    assert panel._log.toPlainText() == "手工输入"
    _press(panel, "生成日志建议")
    editor.finish()
    assert "包内新增 1" in panel._log.toPlainText() and not editor.plan.metadata.changelog
    panel.reset()
    assert not panel._log.toPlainText()


def test_template_requires_current_preview_and_preset_carries_no_authority(options):
    panel, editor = options
    _choose_tool(panel, "页面模板")
    panel._template.insertPlainText("[b]")
    menu = next(button.menu() for button in panel.findChildren(QPushButton) if button.text() == "插入")
    next(item for item in menu.actions() if item.text().endswith("$name")).trigger()
    panel._template.insertPlainText("[/b]")
    _choose_preset(panel, "保存为预设")
    editor.finish()
    panel._template.clear()
    _choose_preset(panel, "使用预设")
    editor.finish()
    assert panel._template.toPlainText() == "[b]$name[/b]"
    _press(panel, "对比正文")
    editor.finish()
    assert "-旧内容" in panel._diff.toPlainText()
    editor.apply(ReleaseMetadata("Changed", "2"))
    _press(panel, "填入页面正文")
    assert editor.plan.metadata.page_description is None
    _press(panel, "对比正文")
    editor.finish()
    _press(panel, "填入页面正文")
    assert editor.plan.metadata.page_description == "[b]Changed[/b]"
    assert not editor.batch


def test_batch_blocks_duplicates_and_needs_explicit_review(options):
    panel, editor = options
    _choose_tool(panel, "多文件发布")
    counts = []
    panel.batch_size_changed.connect(counts.append)
    editor.plan = replace(editor.plan, scope=replace(editor.plan.scope, scheme_id="opaque-id"))
    original = editor.plan
    _press(panel, "加入当前文件")
    assert "作者译名" in panel._batch._details.text()
    assert "opaque-id" not in panel._batch._items.currentItem().text()
    _press(panel, "加入当前文件")
    assert "同一文件" in panel._status.text()
    editor.apply(ReleaseMetadata("Another", "1.0"))
    _press(panel, "加入当前文件")
    assert panel._batch._items.count() == 2 and not editor.batch
    _press(panel, "预览 2 个文件")
    assert editor.batch == [(original, editor.plan)]
    _press(panel, "移除")
    assert panel._batch._items.count() == 1
    panel.reset()
    assert panel._batch._items.count() == 0 and not panel._batch._review.isEnabled()
    assert counts == [1, 2, 1, 0]
