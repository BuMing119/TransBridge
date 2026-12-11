# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Context-menu view for Workbench translation entries."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

from PyQt6.QtGui import QActionGroup
from PyQt6.QtWidgets import QMenu, QWidget

from transbridge.converter.translation_entry import STAGE_LABELS, TranslationEntry

if TYPE_CHECKING:
    from .translation_reset import TranslationResetAction


def populate_label_menu(
    label_menu,
    *,
    label_library,
    assigned_labels,
    label_error,
    on_label_toggle,
    on_manage_labels,
    on_create_label,
    hide_unavailable=False,
) -> None:
    if label_error:
        label_menu.addAction(label_error).setEnabled(False)
    if not label_error or not hide_unavailable:
        if not label_library:
            label_menu.addAction("暂无标签，请先创建").setEnabled(False)
        for label_id, info in label_library.items():
            action = label_menu.addAction(f"● {info['name']}")
            action.setCheckable(True)
            action.setChecked(label_id in assigned_labels)
            action.setEnabled(not label_error)
            action.toggled.connect(lambda checked, value=label_id: on_label_toggle(value, checked))
    label_menu.addSeparator()
    label_menu.addAction("管理标签…", on_manage_labels)
    label_menu.addAction("+ 新建标签…", on_create_label).setEnabled(not label_error)


def build_preview_entry_menu(
    *,
    parent: QWidget,
    clicked_entry: TranslationEntry,
    reset: TranslationResetAction,
    after_reset: Callable[[], None],
    terminology_active: bool,
    label_options: dict,
    on_stage_change: Callable[[int], None],
    on_dictionary_lookup: Callable[[str], None],
) -> QMenu:
    """Derive all preview menu choices from the same captured row selection."""
    stages = {entry.stage for entry in reset.scope}

    def cancel_translation() -> None:
        if reset.run():
            after_reset()

    return build_entry_menu(
        parent=parent,
        current_stage=next(iter(stages)) if len(stages) == 1 else None,
        on_stage_change=on_stage_change,
        on_cancel_translation=cancel_translation,
        cancel_translation_enabled=reset.enabled and not terminology_active,
        on_dictionary_lookup=lambda: on_dictionary_lookup(clicked_entry.original),
        dictionary_lookup_enabled=bool(clicked_entry.original.strip()),
        **label_options,
    )


def build_entry_menu(
    *,
    current_stage: int | None,
    label_library: Mapping[str, Mapping[str, str]],
    assigned_labels: set[str],
    label_error: str,
    on_label_toggle: Callable[[str, bool], None],
    on_manage_labels: Callable[[], None],
    on_create_label: Callable[[], None],
    on_stage_change: Callable[[int], None],
    parent: QWidget,
    on_cancel_translation: Callable[[], None] | None = None,
    cancel_translation_enabled: bool = False,
    on_dictionary_lookup: Callable[[], None] | None = None,
    dictionary_lookup_enabled: bool = False,
) -> QMenu:
    """Build a stateless menu that emits intents through explicit callbacks."""
    menu = QMenu(parent)
    label_menu = menu.addMenu("标签")
    populate_label_menu(
        label_menu,
        label_library=label_library,
        assigned_labels=assigned_labels,
        label_error=label_error,
        on_label_toggle=on_label_toggle,
        on_manage_labels=on_manage_labels,
        on_create_label=on_create_label,
    )

    stage_menu = menu.addMenu("翻译状态")
    stage_group = QActionGroup(stage_menu)
    stage_group.setExclusive(True)
    for stage_value, stage_name in sorted(STAGE_LABELS.items()):
        action = stage_menu.addAction(stage_name)
        action.setCheckable(True)
        action.setChecked(stage_value == current_stage)
        stage_group.addAction(action)
        action.triggered.connect(lambda _checked=False, value=stage_value: on_stage_change(value))
    if on_dictionary_lookup is not None:
        menu.addSeparator()
        lookup_action = menu.addAction("查询词典…")
        lookup_action.setEnabled(dictionary_lookup_enabled)
        lookup_action.triggered.connect(on_dictionary_lookup)
    menu.addSeparator()
    cancel_action = menu.addAction("取消翻译")
    cancel_action.setToolTip("清空译文并恢复为“未翻译”；右键选中行时应用于全部选中词条。")
    cancel_action.setEnabled(cancel_translation_enabled and on_cancel_translation is not None)
    if on_cancel_translation is not None:
        cancel_action.triggered.connect(on_cancel_translation)
    return menu
