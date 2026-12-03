from __future__ import annotations

import gc
import os
from pathlib import Path
from time import perf_counter

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QPersistentModelIndex, Qt
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication, QLineEdit, QStyleOptionViewItem
import pytest

from tests.ui.fixtures.current_editing import CurrentEditingProject
from transbridge.config.paratranz_credentials import UnavailableCredentialStore
from transbridge.config.repository import ConfigRepository
from transbridge.config.ui_preferences import ThemeMode, UiPreferenceRepository
from transbridge.converter.translation_entry import STAGE_QUESTIONABLE, TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.ui import context as context_module
from transbridge.ui.foundation.adapters import ThemeView
from transbridge.ui.foundation.builtins import DEFAULT_THEME_ID, create_builtin_registry
from transbridge.ui.foundation.theme_service import ThemePreference, ThemeService
from transbridge.ui.workbench.cards.download_card import DownloadCard
from transbridge.ui.workbench.cards.upload_card import UploadCard
from transbridge.ui.workbench.cards.write_card import WriteCard
from transbridge.ui.workbench.filters_presenter import FilterState
from transbridge.ui.workbench.step2 import Step2PreviewWidget
from transbridge.ui.workbench.translation_table import COL_CONTEXT, COL_ORIGINAL, COL_TRANSLATION
from transbridge.ui.workbench.widget import WorkbenchWidget


class _Config:
    token = ""


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def restore_application_theme(qapp: QApplication):
    palette = QPalette(qapp.palette())
    stylesheet = qapp.styleSheet()
    yield
    qapp.setPalette(palette)
    qapp.setStyleSheet(stylesheet)


def _theme(qapp: QApplication, tmp_path: Path) -> tuple[ThemeService, ThemeView]:
    path = tmp_path / "ui.ini"
    preferences = UiPreferenceRepository(
        ConfigRepository(
            path,
            legacy_path=path,
            credential_store=UnavailableCredentialStore(),
        )
    )
    service = ThemeService(qapp, create_builtin_registry(), preferences)
    service.start()
    return service, ThemeView(service)


def _collection(count: int) -> TranslationEntryCollection:
    return TranslationEntryCollection(
        TranslationEntry(
            str(index),
            f"key-{index}",
            f"Original {index}",
            f"Translation {index}" if index % 3 == 0 else "",
            1 if index % 3 == 0 else 0,
            "NPC_:FULL",
        )
        for index in range(count)
    )


def _drain_render(qapp: QApplication, widget: Step2PreviewWidget, expected: int) -> None:
    deadline = perf_counter() + 8.0
    while widget._table.rowCount() < expected and perf_counter() < deadline:
        qapp.processEvents()
    assert widget._table.rowCount() == expected


def test_theme_switch_preserves_table_identity_selection_scroll_edit_and_generation(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch,
    own_window,
) -> None:
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: _Config())
    service, theme_view = _theme(qapp, tmp_path)
    widget = own_window(Step2PreviewWidget(context_module.AppContext(), theme_view=theme_view))
    widget.resize(900, 640)
    widget.show()
    widget.refresh(_collection(600))
    _drain_render(qapp, widget, 600)
    table = widget._table
    table.selectRow(320)
    table.verticalScrollBar().setValue(300)
    translation_item = table.model().index(320, COL_TRANSLATION)
    table.openPersistentEditor(translation_item)
    qapp.processEvents()
    editor = table.indexWidget(table.model().index(320, COL_TRANSLATION))
    assert isinstance(editor, QLineEdit)
    editor.setText("尚未提交的编辑草稿")

    indices = tuple(
        QPersistentModelIndex(table.model().index(320, column)) for column in range(table.model().columnCount())
    )
    resets = []
    table.model().modelReset.connect(lambda: resets.append(True))
    entry_ids = tuple(
        id(table.model().index(320, column).data(Qt.ItemDataRole.UserRole))
        for column in range(table.model().columnCount())
    )
    selected = widget.selected_row_entry_ids()
    scroll = table.verticalScrollBar().value()
    generation = table.render_session.generation

    result = service.set_preference(ThemePreference(ThemeMode.DARK, DEFAULT_THEME_ID), persist=False)
    qapp.processEvents()

    assert result.snapshot is not None
    assert table.theme_revision == result.snapshot.revision
    assert all(index.isValid() for index in indices)
    assert tuple(table.model().index(320, column) for column in range(table.model().columnCount())) == indices
    assert resets == []
    assert (
        tuple(
            id(table.model().index(320, column).data(Qt.ItemDataRole.UserRole))
            for column in range(table.model().columnCount())
        )
        == entry_ids
    )
    assert widget.selected_row_entry_ids() == selected
    assert table.verticalScrollBar().value() == scroll
    assert table.render_session.generation == generation
    assert table.indexWidget(table.model().index(320, COL_TRANSLATION)) is editor
    assert editor.text() == "尚未提交的编辑草稿"

    widget.close()
    theme_view.close()
    service.close()


def test_filter_and_stage_states_have_text_and_accessible_metadata(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch,
    own_window,
) -> None:
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: _Config())
    service, theme_view = _theme(qapp, tmp_path)
    widget = own_window(Step2PreviewWidget(context_module.AppContext(), theme_view=theme_view))
    widget.refresh(_collection(3))
    _drain_render(qapp, widget, 3)

    widget._filters_view.apply_state(FilterState(focus_labeled=True))
    assert widget._filters_view.focus_button.isChecked()
    assert widget._filters_view.focus_button.accessibleDescription() == "已启用"
    assert widget._table.model().index(0, COL_CONTEXT).data(Qt.ItemDataRole.DisplayRole) == "NPC_:FULL"
    assert "已翻译" in widget._table.model().index(0, COL_CONTEXT).data(Qt.ItemDataRole.ToolTipRole)
    assert "未翻译" in widget._table.model().index(1, COL_CONTEXT).data(Qt.ItemDataRole.ToolTipRole)
    assert widget._table.accessibleDescription()

    widget.close()
    theme_view.close()
    service.close()


def test_status_cell_text_and_theme_visual_follow_the_same_stage(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch,
    own_window,
) -> None:
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: _Config())
    service, theme_view = _theme(qapp, tmp_path)
    collection = _collection(1)
    project = CurrentEditingProject(collection)
    widget = own_window(Step2PreviewWidget(project.context, theme_view=theme_view))
    widget.refresh(collection)
    _drain_render(qapp, widget, 1)
    entry = collection.get_by_id("0")

    widget._on_stage_change(entry, STAGE_QUESTIONABLE)
    for column in (COL_CONTEXT, COL_ORIGINAL):
        option = QStyleOptionViewItem()
        index = widget._table.model().index(0, column)
        widget._table.itemDelegate().initStyleOption(option, index)
        assert option.backgroundBrush.color() == QColor("#FFF7E0")

    assert widget._table.model().index(0, COL_CONTEXT).data(Qt.ItemDataRole.DisplayRole) == "NPC_:FULL"
    assert "有疑问" in widget._table.model().index(0, COL_CONTEXT).data(Qt.ItemDataRole.ToolTipRole)

    service.set_preference(ThemePreference(ThemeMode.DARK, DEFAULT_THEME_ID), persist=False)
    for column in (COL_CONTEXT, COL_ORIGINAL):
        option = QStyleOptionViewItem()
        index = widget._table.model().index(0, column)
        widget._table.itemDelegate().initStyleOption(option, index)
        assert option.backgroundBrush.color() == QColor("#31281B")

    widget.close()
    project.close()
    theme_view.close()
    service.close()


def test_10k_model_rows_switch_theme_without_model_rebuild(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch,
) -> None:
    # Qt themes apply application-wide; release widgets from earlier tests before
    # measuring this table, just as the standalone Foundation benchmark does.
    gc.collect()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: _Config())
    service, theme_view = _theme(qapp, tmp_path)
    widget = Step2PreviewWidget(context_module.AppContext(), theme_view=theme_view)
    widget.refresh(_collection(10_000))
    _drain_render(qapp, widget, 10_000)
    table = widget._table
    generation = table.render_session.generation
    sentinel = QPersistentModelIndex(table.model().index(9_999, COL_TRANSLATION))
    resets = []
    table.model().modelReset.connect(lambda: resets.append(True))
    stylesheet_applies = 0
    real_set_stylesheet = qapp.setStyleSheet

    def counted_set_stylesheet(stylesheet: str) -> None:
        nonlocal stylesheet_applies
        stylesheet_applies += 1
        real_set_stylesheet(stylesheet)

    monkeypatch.setattr(qapp, "setStyleSheet", counted_set_stylesheet)

    try:
        started = perf_counter()
        result = service.set_preference(ThemePreference(ThemeMode.DARK, DEFAULT_THEME_ID), persist=False)
        qapp.processEvents()
        elapsed = perf_counter() - started

        assert result.snapshot is not None
        assert elapsed <= 0.250
        assert stylesheet_applies == 0
        assert table.render_session.generation == generation
        assert sentinel.isValid() and resets == []
        assert table.model().index(9_999, COL_TRANSLATION) == sentinel
    finally:
        widget.close()
        widget.deleteLater()
        theme_view.close()
        service.close()
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qapp.processEvents()


def test_composition_roots_accept_the_shared_optional_theme_view(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: _Config())
    service, theme_view = _theme(qapp, tmp_path)
    context = context_module.AppContext()
    workbench = WorkbenchWidget(context, theme_view=theme_view)
    cards = (
        UploadCard(context, lambda **_kwargs: None, theme_view=theme_view),
        DownloadCard(context, lambda **_kwargs: None, theme_view=theme_view),
        WriteCard(context, lambda **_kwargs: None, theme_view=theme_view),
    )

    assert workbench.preview._theme_view is theme_view
    assert workbench.project_bar._domain is not None
    assert all(card._theme_view is theme_view for card in cards)

    for card in cards:
        card.close()
    workbench.close()
    theme_view.close()
    service.close()
