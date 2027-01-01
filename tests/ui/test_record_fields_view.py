"""The record browser preserves occurrences and shares the draft editor."""

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPalette, QTextCursor
from PyQt6.QtWidgets import QApplication, QProxyStyle, QStyle, QStyleOptionViewItem, QTableView

from tests.dialogue_support import dialogue_entry
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.converter.translation_entry import (
    STAGE_CHECKED,
    STAGE_HIDDEN,
    STAGE_LOCKED,
    STAGE_QUESTIONABLE,
    STAGE_REVIEWED,
    STAGE_TRANSLATED,
    STAGE_UNTRANSLATED,
    TranslationEntry,
)
from transbridge.ui.dialogue.models import STAGE_ROLE, DialogueTableModel, RecordFieldsModel
from transbridge.ui.dialogue.record_browser import RecordBrowser
from transbridge.ui.dialogue.table_delegate import ContextTableStageDelegate
from transbridge.ui.dialogue.view import DialogueEditorView
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.theme_service import ThemePreference, ThemeService

_APP = QApplication.instance() or QApplication([])


def test_record_browser_failure_keeps_selected_entry_and_offers_retry(monkeypatch):
    from transbridge.ui.workers import ApiWorker

    view = DialogueEditorView()
    workers, messages = [], []
    browser = RecordBrowser(view, workers)
    entry = dialogue_entry("QUST")
    record = SimpleNamespace(signature="QUST", form_id="00000020")
    collection = SimpleNamespace(collection_revision=1)
    monkeypatch.setattr(ApiWorker, "start", lambda _worker: None)
    monkeypatch.setattr(view, "show_message", lambda message, *, error: messages.append((message, error)))
    try:
        browser.present(collection, entry, record, None)
        assert browser.pending
        worker = workers[0]
        worker.error.emit("internal detail")
        worker.finished.emit()
        assert browser.present(collection, entry, record, None) == (entry.identity,)
        assert not browser.pending and not workers
        message, error = messages[-1]
        assert error and "重新打开词条" in message and "internal detail" not in message
    finally:
        view.close()
        view.deleteLater()
        _APP.processEvents()


def test_record_fields_keep_repeated_field_occurrences_and_exact_identities():
    entries = (dialogue_entry("QUST", index=1), dialogue_entry("QUST", index=2))
    model = RecordFieldsModel()
    model.set_entries(entries)

    assert model.rowCount() == 2
    assert model.columnCount() == 3
    assert [model.headerData(column, Qt.Orientation.Horizontal) for column in range(3)] == [
        "字段",
        "原文",
        "译文",
    ]
    assert model.index(0, 0).data(STAGE_ROLE) == 0
    assert "未翻译" in model.index(0, 0).data(Qt.ItemDataRole.ToolTipRole)
    assert "未翻译" in model.index(0, 0).data(Qt.ItemDataRole.AccessibleDescriptionRole)
    assert model.index(0, 0).data() == "FULL [1]"
    assert model.index(1, 0).data() == "FULL [2]"
    assert [model.index(row, 0).data(Qt.ItemDataRole.UserRole) for row in range(2)] == [
        entry.identity for entry in entries
    ]
    assert entries[1].key in model.index(1, 0).data(Qt.ItemDataRole.ToolTipRole)


def test_programmatic_browser_updates_are_silent_and_user_selection_emits():
    view = DialogueEditorView()
    modes, selected = [], []
    view.browse_mode_changed.connect(modes.append)
    view.record_entry_selected.connect(selected.append)
    entries = (dialogue_entry("QUST", index=1), dialogue_entry("QUST", index=2))
    try:
        view.set_record_available(True)
        view.set_browse_mode("record")
        view.show_record(entries, 1, record_type="QUST", editor_id="Quest", form_id="00000020")
        view.set_context_available(True, "任务索引已加载")
        assert view.browsing_mode == "record"
        assert modes == selected == []
        assert view.record_table.currentIndex().row() == 1
        assert all(value in view.record_heading.text() for value in ("QUST", "Quest", "00000020"))
        assert view.context_reason.isHidden()

        view.record_table.selectRow(0)
        assert selected == [0]
        view.browse_tabs.setCurrentIndex(1)
        assert modes == ["dialogue"]
        assert not view.context_reason.isHidden()
        view.set_context_available(False, "无任务关系")
        assert modes == ["dialogue"]
        assert view.browsing_mode == "record"
        assert view.context_reason.isHidden()
        view.set_record_available(False)
        assert view.browse_tabs.isHidden()
        assert not view.editor_panel.isHidden()
    finally:
        view.close()
        view.deleteLater()
        _APP.processEvents()


def test_record_field_label_uses_metadata_for_nonlegacy_identity():
    entry = TranslationEntry(
        id="opaque",
        key="opaque",
        original="Read this book",
        translation="",
        stage=0,
        context=None,
        metadata=(("plugin.field_type", "DESC"),),
    )
    model = RecordFieldsModel()
    model.set_entries((entry,))
    assert model.index(0, 0).data() == "DESC"


def test_browser_switch_keeps_shared_draft_selection_and_undo():
    view = DialogueEditorView()
    entry = dialogue_entry("QUST")
    try:
        view.body.setEnabled(True)
        view.set_record_available(True)
        view.show_entry(entry, "")
        view.translation.insertPlainText("pending draft")
        cursor = view.translation.textCursor()
        cursor.setPosition(2)
        cursor.setPosition(7, QTextCursor.MoveMode.KeepAnchor)
        view.translation.setTextCursor(cursor)
        view.set_browse_mode("record")
        view.show_record((entry,), 0, record_type="QUST")
        view.set_browse_mode("dialogue")
        view.show_entry(entry, "pending draft")
        assert view.translation.toPlainText() == "pending draft"
        assert view.translation.textCursor().anchor() == 2
        assert view.translation.textCursor().position() == 7
        view.translation.undo()
        assert view.translation.toPlainText() == ""
    finally:
        view.close()
        view.deleteLater()
        _APP.processEvents()


def test_field_text_is_drawn_only_by_the_badge():
    class ItemTextRecorder(QProxyStyle):
        def drawControl(self, element, option, painter, widget=None):  # noqa: N802 - Qt override
            if element == QStyle.ControlElement.CE_ItemViewItem:
                item_texts.append(option.text)
            super().drawControl(element, option, painter, widget)

    item_texts = []
    table = QTableView()
    style = ItemTextRecorder()
    table.setStyle(style)
    model = DialogueTableModel()
    model.set_entries((TranslationEntry("id", "key", "Original", "", STAGE_TRANSLATED, "INFO:NAM1"),))
    delegate = ContextTableStageDelegate(table)
    image = QImage(144, 36, QImage.Format.Format_RGB32)
    option = QStyleOptionViewItem()
    option.initFrom(table)
    option.widget = table
    option.rect = image.rect()
    try:
        with QPainter(image) as painter:
            delegate.paint(painter, option, model.index(0, 0))
            delegate.paint(painter, option, model.index(0, 1))
        assert item_texts == ["", "Original"]
    finally:
        table.setStyle(None)


def test_dialogue_and_record_tables_share_flat_stage_colors_and_top_locked_badge():
    original_style, original_palette = _APP.styleSheet(), QPalette(_APP.palette())
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(_APP, create_builtin_registry(), preferences)
    service.start()
    view = DialogueEditorView()
    try:
        entries = (
            TranslationEntry("s0", "k0", "O0", "", STAGE_UNTRANSLATED, "DIAL:FULL"),
            TranslationEntry("s1", "k1", "O1", "T1", STAGE_TRANSLATED, "INFO:NAM1|0001"),
            TranslationEntry("s2", "k2", "O2", "T2", STAGE_QUESTIONABLE, "INFO:NAM1|0001"),
            TranslationEntry("s3", "k3", "O3", "T3", STAGE_CHECKED, "INFO:NAM1|0001"),
            TranslationEntry("s5", "k5", "O5", "T5", STAGE_REVIEWED, "INFO:NAM1|0001"),
            TranslationEntry("s9", "k9", "O9", "T9", STAGE_LOCKED, "INFO:NAM1|0001"),
            TranslationEntry("sh", "kh", "Oh", "Th", STAGE_HIDDEN, "INFO:NAM1|0001"),
        )
        assert isinstance(view.table_model, DialogueTableModel)
        assert [view.table_model.headerData(col, Qt.Orientation.Horizontal) for col in range(3)] == [
            "字段",
            "原文",
            "译文",
        ]
        assert not view.table.alternatingRowColors()
        assert not view.record_table.alternatingRowColors()
        assert view.browse_tabs.property("tbComponentKind") == "tabs"
        assert all(table.parentWidget().objectName() == "tbTableSurface" for table in (view.table, view.record_table))
        assert view.context_splitter.widget(1) is view.table.parentWidget()
        for splitter in (view.context_splitter, view.vertical_splitter):
            assert splitter.property("tbReviewSplitter")

        view.resize(1000, 720)
        view.set_record_available(True)
        view.set_browse_mode("dialogue")
        view.show_entries(entries, 5)
        view.show_entry(entries[5], entries[5].translation)
        assert not view.stage_badge.isHidden()
        assert view.stage_badge.text() == "已锁定"
        assert view.stage_badge.property("tbSemanticState") == "error"

        hidden_opt = QStyleOptionViewItem()
        view.table.itemDelegate().initStyleOption(hidden_opt, view.table_model.index(6, 1))
        assert hidden_opt.palette.color(QPalette.ColorRole.Text) == QColor("#64748B")
        assert hidden_opt.palette.color(QPalette.ColorRole.HighlightedText) != QColor("#64748B")

        view.show()
        _APP.processEvents()
        assert view.stage_badge.isVisible()

        light_expected = {
            1: ("#EFF6FF", "#3B82F6"),
            4: ("#EDFBF2", "#16A34A"),
            5: ("#FEF0F0", "#DC2626"),
            6: ("#F3F5F8", "#94A3B8"),
        }
        dark_expected = {
            1: ("#1B2838", "#60A5FA"),
            4: ("#1A2E25", "#4ADE80"),
            5: ("#331F22", "#F87171"),
            6: ("#252931", "#64748B"),
        }

        def check_table_pixels(table, model, expected):
            img = table.viewport().grab().toImage()
            scale = img.devicePixelRatio()

            def pixel_at(x: int, y: int) -> QColor:
                return img.pixelColor(round(x * scale), round(y * scale))

            for row, (bg_hex, accent_hex) in expected.items():
                field_rect = table.visualRect(model.index(row, 0))
                assert pixel_at(field_rect.left() + 1, field_rect.center().y()) == QColor(accent_hex)
                if row != 5:
                    orig_rect = table.visualRect(model.index(row, 1))
                    assert pixel_at(orig_rect.right() - 12, orig_rect.center().y()) == QColor(bg_hex)

        check_table_pixels(view.table, view.table_model, light_expected)
        view.set_browse_mode("record")
        view.show_record(entries, 5, record_type="INFO", editor_id="Info", form_id="0001")
        view.vertical_splitter.setSizes([380, 300])
        _APP.processEvents()
        check_table_pixels(view.record_table, view.record_model, light_expected)

        service.set_preference(ThemePreference(ThemeMode.DARK, DEFAULT_THEME_ID), persist=False)
        _APP.processEvents()
        check_table_pixels(view.record_table, view.record_model, dark_expected)
        view.set_browse_mode("dialogue")
        _APP.processEvents()
        check_table_pixels(view.table, view.table_model, dark_expected)
    finally:
        view.close()
        view.deleteLater()
        service.close()
        _APP.setStyleSheet(original_style)
        _APP.setPalette(original_palette)
        _APP.processEvents()
