# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""The only approval for a Nexus upload must make its exact effects readable."""

from dataclasses import replace

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QSignalSpy, QTest
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialogButtonBox,
    QLabel,
    QListView,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
)
import pytest

from tests.ui.responsive_layout_support import settle_layout
from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusAccount, NexusError, Selection
from transbridge.application.nexus.fomod import FomodCoverage, FomodSummary
from transbridge.application.nexus.journal import ReleaseIntent, ReleaseRecord, ReleaseStep
from transbridge.application.nexus.release_plan import (
    ReleaseArchive,
    ReleaseMetadata,
    ReleasePlan,
    ReleaseScope,
    preflight,
)
from transbridge.ui.nexus.release_inputs import ReleaseInputs
from transbridge.ui.nexus.release_review import ReleaseReview, check_messages, prepare_review, review_text

_PAGE = ModPage(40, "mod", "<b>小村庄</b>", version="2.0", description="旧正文", summary="旧简介", can_publish=True)
_FILE = ModFile("mod", "file-23", "Old Name")
_VERSION = FileVersion("file-23", "ver-802", "2.0.4")
_PLAN = ReleasePlan(
    NexusAccount(12, "<i>Alice</i>"),
    Selection(_PAGE, _FILE, (_VERSION,), _VERSION, (_FILE,)),
    ReleaseArchive("D:/打包/小村庄.zip", 2048, "f" * 64, ("Strings/a.strings", "Village.esp")),
    ReleaseMetadata(
        "New Name",
        "2.1.0",
        archive_previous=True,
        sync_version=True,
        changelog="<img src='local.png'>",
        summary="新简介",
        page_description="[b]新正文[/b]",
    ),
)


def _show(own_window, content, **kwargs):
    dialog = own_window(ReleaseReview(None, content, **kwargs))
    dialog.show()
    settle_layout(QApplication.instance())
    return dialog


def _text(dialog):
    return "\n".join(label.text() for label in dialog.findChildren(QLabel) if label.isVisible())


def test_update_summary_uses_plain_text_and_defers_file_list_until_expanded(own_window):
    scope = ReleaseScope(
        project_id="project-01",
        translation_version="variant-03",
        scheme_id="scheme-02",
        source_ids=("source-12",),
        untranslated=5,
        review=3,
    )
    preview = prepare_review(
        replace(_PLAN, scope=scope),
        project_name="村庄汉化",
        variant_name="校订版",
        scheme_name="官方译名",
        source_names=("村庄.esp",),
    )
    dialog = _show(own_window, (preview,))
    dialog.resize(330, 520)
    settle_layout(QApplication.instance())
    text = _text(dialog)
    for expected in (
        "更新已有文件",
        "Old Name",
        "New Name",
        "2.0.4 → 2.1.0",
        "归档旧版本",
        "2.0 → 2.1.0",
        "村庄汉化",
        "校订版 · 官方译名",
        "村庄.esp",
        "未翻译 5 条，待复核 3 条",
        "适用于哪个版本的原版 Mod",
        "再分发许可",
        "旧简介",
        "新简介",
        "旧正文",
        "[b]新正文[/b]",
    ):
        assert expected in text
    for value in (_PAGE.name, _PLAN.account.name, _PLAN.metadata.changelog):
        label = next(label for label in dialog.findChildren(QLabel) if value in label.text())
        assert label.textFormat() == Qt.TextFormat.PlainText
        assert not label.openExternalLinks()
    assert "project-01" not in text and "file-23" not in text
    assert not dialog.findChildren(QListView)
    scroll = dialog.findChild(QScrollArea)
    assert scroll.verticalScrollBar().maximum() > 0
    toggle = next(button for button in dialog.findChildren(QPushButton) if button.isCheckable())
    toggle.click()
    settle_layout(QApplication.instance())
    listing = dialog.findChild(QListView)
    assert listing.model().stringList() == list(_PLAN.archive.members)
    assert listing.editTriggers() == QAbstractItemView.EditTrigger.NoEditTriggers
    assert "project-01" in _text(dialog) and "file-23" in _text(dialog)
    assert scroll.horizontalScrollBar().maximum() == 0
    toggle.click()
    assert not listing.isVisible()


def test_short_editor_warnings_preserve_duplicate_and_incomplete_counts():
    assert check_messages(preflight(_PLAN)) == "请确认适用版本和发布许可 · 翻译进度未知"
    changed = replace(
        _PLAN,
        metadata=replace(_PLAN.metadata, version=_VERSION.version),
        scope=ReleaseScope(untranslated=5, review=3),
    )
    brief = check_messages(preflight(changed))
    assert "版本号重复" in brief and "未翻译 5 条，待复核 3 条" in brief


def test_batch_separates_new_files_and_updates_with_one_safe_default(own_window):
    new = replace(_PLAN, selection=Selection(_PAGE), metadata=ReleaseMetadata("Other", "3.0"))
    dialog = _show(own_window, (prepare_review(new), prepare_review(_PLAN)))
    text = _text(dialog)
    for expected in ("1 / 2", "2 / 2", "添加新文件", "更新已有文件", "2.0（不变）", "翻译进度未知"):
        assert expected in text
    assert text.count("再分发许可") == 1
    box = dialog.findChild(QDialogButtonBox)
    assert box.button(QDialogButtonBox.StandardButton.Cancel).isDefault()
    assert not box.button(QDialogButtonBox.StandardButton.Ok).isDefault()
    accepted, rejected = QSignalSpy(dialog.accepted), QSignalSpy(dialog.rejected)
    QTest.keyClick(dialog, Qt.Key.Key_Return)
    assert len(accepted) == 0 and len(rejected) == 1


def test_reconnected_approval_shows_only_unsaved_text_and_no_upload(own_window):
    intent = ReleaseIntent.from_plan(_PLAN)
    steps = tuple(ReleaseStep(step, "failed" if step == "page" else "done", 0) for step in intent.steps)
    dialog = _show(own_window, ReleaseRecord("id", "run", intent, steps, 0, 0), supplement=True)
    text = _text(dialog)
    for expected in ("文件已发布", "不会再次上传", "旧正文", "[b]新正文[/b]", "旧简介", "新简介"):
        assert expected in text
    assert "追加更新日志" not in text and "小村庄.zip" not in text and "再分发许可" not in text
    button = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
    assert button.text() == "保存修改"
    accepted = QSignalSpy(dialog.accepted)
    button.click()
    assert len(accepted) == 1


def test_large_changes_scroll_as_literal_read_only_text(own_window):
    text = "<b>新内容</b>\n" * 500
    plan = replace(_PLAN, metadata=replace(_PLAN.metadata, changelog=text))
    dialog = _show(own_window, (prepare_review(plan),))
    field = dialog.findChild(QPlainTextEdit)
    assert field.isReadOnly() and field.toPlainText() == text
    assert field.tabChangesFocus()


def test_blocking_checks_hide_sensitive_values_and_defer_warnings():
    plan = replace(_PLAN, metadata=replace(_PLAN.metadata, description="api_key=never-display"))
    with pytest.raises(NexusError, match="密钥") as error:
        prepare_review(plan)
    assert "never-display" not in str(error.value)
    assert "再分发许可" not in str(error.value)


_EMPTY = FomodCoverage(0, 0, 0, 0, 0)
_REVIEWED = FomodSummary(
    "all",
    FomodCoverage(1_200, 1_189, 7, 4, 2),
    FomodCoverage(30, 29, 0, 1, 0),
    notices=("请先安装原版 Mod。",),
    partial=True,
)


def _reviewed(summary):
    return replace(_PLAN, archive=replace(_PLAN.archive, fomod=summary))


def test_fomod_review_shows_each_count_once_and_preserves_notices_at_narrow_width(own_window):
    plan = _reviewed(_REVIEWED)
    preview = prepare_review(plan)
    rows = dict(preview.summary)
    assert rows["汉化范围"] == "FOMOD · 插件和安装界面"
    assert rows["插件"] == "已翻译 1,189 / 1,200 条 · 保留原文 7 条 · 未译 4 条（含失败 2 条）"
    assert rows["安装界面"] == "已翻译 29 / 30 条 · 未译 1 条"
    assert "请核对安装包" in check_messages(preflight(plan))
    dialog = _show(own_window, (preview,))
    dialog.resize(330, 520)
    settle_layout(QApplication.instance())
    for text in (_text(dialog), review_text(plan)):
        assert text.count("请先安装原版 Mod。") == text.count("未完成") == 1
        assert text.count("失败") == 1
        assert "翻译进度未知" not in text and "关联工程" not in text
        assert "再分发许可" in text
    scroll = dialog.findChild(QScrollArea)
    assert scroll.verticalScrollBar().maximum() > 0 and scroll.horizontalScrollBar().maximum() == 0
    assert dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Cancel).isDefault()


@pytest.mark.parametrize(
    ("scope", "included", "excluded"), [("plugins", "插件", "安装界面"), ("xml", "安装界面", "插件")]
)
def test_only_the_selected_fomod_scope_is_counted_even_if_every_line_was_kept(scope, included, excluded):
    kept = FomodCoverage(3, 0, 3, 0, 0)
    summary = FomodSummary(scope, kept if scope == "plugins" else _EMPTY, kept if scope == "xml" else _EMPTY)
    plan = _reviewed(summary)
    rows = dict(prepare_review(plan).summary)
    assert rows["汉化范围"] == f"FOMOD · 仅{included}"
    assert rows[included] == "已翻译 0 / 3 条 · 保留原文 3 条"
    assert excluded not in rows
    assert "请核对安装包" not in check_messages(preflight(plan))


def test_fomod_empty_scope_is_distinct_from_unknown_progress_and_does_not_hide_notices():
    summary = FomodSummary("xml", _EMPTY, _EMPTY, notices=("部分预览图无法读取。",))
    preview = prepare_review(_reviewed(summary))
    assert dict(preview.summary)["安装界面"] == "没有可翻译的文字"
    assert "部分预览图无法读取。" in preview.warnings
    assert not any("未完成" in warning or "翻译进度未知" in warning for warning in preview.warnings)


def test_fomod_package_card_resets_when_replaced_with_an_ordinary_archive(own_window):
    inputs = own_window(
        ReleaseInputs(
            None,
            browse=None,
            settings=None,
            use_default=None,
            reload_page=None,
            choose=None,
            package=lambda: None,
            source_name=str,
            scheme_name=str,
        )
    )
    inputs.page(_PLAN.account, _PLAN.selection)
    inputs.defaults(_PLAN.account, ())
    inputs.archive(_reviewed(_REVIEWED).archive)
    inputs.resize(330, 600)
    inputs.show()
    settle_layout(QApplication.instance())
    assert "FOMOD · 插件和安装界面 · 未译 5 条" in inputs.archive_info.text()
    assert "部分完成" in inputs.archive_info.text()
    assert inputs.archive_badge.text() == "请核对"
    assert inputs.archive_info.textFormat() == Qt.TextFormat.PlainText
    assert inputs.width() == 330
    inputs.archive(_PLAN.archive)
    assert inputs.archive_info.text() == "2 KB · 2 个文件"
    assert inputs.archive_badge.text() == "已检查"
    assert "FOMOD" not in review_text(_PLAN)
