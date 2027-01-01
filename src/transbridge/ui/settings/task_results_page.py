# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Conflict defaults with a detached draft and explicit persistence errors."""

from __future__ import annotations

import logging

from PyQt6.QtWidgets import QComboBox, QFormLayout, QLabel, QWidget

from transbridge.application.translation.result_merge import ResultConflictPolicy
from transbridge.config.task_results import TaskResultPreferences
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle


class TaskResultsSettingsPage(QWidget):
    def __init__(self, repository, parent=None) -> None:
        super().__init__(parent)
        self._repository = repository
        self._loaded = None
        layout = QFormLayout(self)
        layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        note = QLabel("仅用于之后新任务中的同词条冲突；原文变化或删除的词条会保留待处理。", self)
        note.setWordWrap(True)
        layout.addRow(note)
        self.ai_policy = self._combo("AI 翻译冲突默认处理")
        self.download_policy = self._combo("下载冲突默认处理")
        layout.addRow("AI 翻译", self.ai_policy)
        layout.addRow("下载", self.download_policy)
        try:
            self._loaded = repository.load()
        except Exception:
            logging.getLogger(__name__).exception("Could not load result conflict preferences")
            error = QLabel("无法读取冲突处理设置。请检查设置文件的读取权限，再重新打开设置。", self)
            error.setWordWrap(True)
            layout.addRow(error)
            self.ai_policy.setEnabled(False)
            self.download_policy.setEnabled(False)
        if self._loaded is not None:
            self.ai_policy.setCurrentIndex(self.ai_policy.findData(self._loaded.ai_policy))
            self.download_policy.setCurrentIndex(self.download_policy.findData(self._loaded.download_policy))

    def _combo(self, label: str) -> QComboBox:
        combo = QComboBox(self)
        ComponentStyle.apply_static(combo, ComponentKind.INPUT)
        combo.setAccessibleName(label)
        for text, policy in (
            ("保留工作台内容", ResultConflictPolicy.KEEP_CURRENT),
            ("采用本次任务结果", ResultConflictPolicy.PREFER_INCOMING),
            ("暂不处理，稍后选择", ResultConflictPolicy.DEFER),
        ):
            combo.addItem(text, policy)
        return combo

    def save(self) -> None:
        if self._loaded is None:
            return
        preferences = TaskResultPreferences(self.ai_policy.currentData(), self.download_policy.currentData())
        if preferences != self._loaded:
            self._repository.save(preferences)
            self._loaded = preferences
