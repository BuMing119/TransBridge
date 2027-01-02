# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read the installed Codex model catalog only while editing the Codex provider."""

from __future__ import annotations

import logging
from threading import Event

from PyQt6.QtCore import QSignalBlocker, pyqtSignal
from PyQt6.QtWidgets import QComboBox

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.workers import ApiWorker


def _read_models(cancelled: Event):
    from transbridge.infra.codex_app_server import list_models

    return list_models(cancelled=cancelled)


class CodexModelCombo(QComboBox):
    loading = pyqtSignal(bool)

    def __init__(self, parent, *, saved: str, text) -> None:
        super().__init__(parent)
        self._text = text
        self._saved = self._preferred = saved
        self._worker = None
        self._cancel = Event()
        self._attempted = False
        ComponentStyle.apply_static(self, ComponentKind.INPUT)
        self.setAccessibleName(self._text("Codex 模型", "Codex model"))
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(8)
        self.currentIndexChanged.connect(self._selection_changed)

    @property
    def selected_model(self) -> str:
        # An unrelated edit may keep a preexisting choice, never replace it
        # with the catalog default or revert a pending edit to a different model.
        return self.currentText() or (self._saved if self._saved == self._preferred else "")

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._attempted:
            self.refresh()

    def cancel(self) -> None:
        self._cancel.set()
        self._worker = None
        self._attempted = False

    def refresh(self) -> None:
        if not self.isVisible() or self._worker is not None:
            return
        self._attempted = True
        self._cancel = Event()
        worker = ApiWorker(
            _read_models,
            self._cancel,
            route_http_errors=False,
            report_api_status=False,
            cancel_read_on_close=self._cancel.set,
        )
        self._worker = worker
        worker.result.connect(self._loaded)
        worker.error.connect(self._failed)
        worker.finished.connect(worker.deleteLater)
        with QSignalBlocker(self):
            self.clear()
        self.setEnabled(False)
        self._status(self._text("正在获取 Codex 模型…", "Loading Codex models…"))
        self.loading.emit(True)
        try:
            worker.start()
        except RuntimeError:
            logging.getLogger(__name__).exception("Could not start Codex model discovery")
            worker.deleteLater()
            self._unavailable()

    def _loaded(self, models) -> None:
        if self._worker is None or self.sender() is not self._worker or self._cancel.is_set():
            return
        if not models:
            self._unavailable()
            return
        self._worker = None
        self.loading.emit(False)
        with QSignalBlocker(self):
            selected = 0
            for model in models:
                self.addItem(model.model, model)
                if model.is_default:
                    selected = self.count() - 1
            self.setCurrentIndex(self.findText(self._preferred) if self._preferred else selected)
        self.setEnabled(True)
        self._selection_changed()

    def _selection_changed(self) -> None:
        model = self.currentData()
        if model is None:
            self._status(self._text("原模型不可用，请重新选择。", "Saved model unavailable. Select another model."))
            return
        self._preferred = self.currentText()
        effort = model.lowest_known_effort
        if effort == "none":
            detail = self._text("可请求关闭思考（none）", "Supports no reasoning (none)")
        elif effort is not None:
            detail = self._text(
                "需要直接回答时使用最低可用档位（{effort}），仍会推理。",
                "Direct answers use the lowest supported effort ({effort}). Reasoning remains enabled.",
            ).format(effort=effort)
        else:
            detail = self._text(
                "无法确定最低档位，直接回答时沿用模型默认档位（{effort}）。",
                "The lowest effort is unknown. Direct answers use the model default ({effort}).",
            ).format(effort=model.default_effort)
        limits = self._text(
            "指定输出上限时，本地检查通过后才交付译文。",
            "With an output limit, translations are delivered after local validation.",
        )
        self._status(f"{detail}\n{limits}")

    def _failed(self, _message: str) -> None:
        if self._worker is not None and self.sender() is self._worker and not self._cancel.is_set():
            self._unavailable()

    def _unavailable(self) -> None:
        self._worker = None
        self.loading.emit(False)
        self._status(self._text("请更新 Codex，登录后刷新模型。", "Update Codex, sign in and refresh models."))

    def _status(self, message: str) -> None:
        if self.currentIndex() < 0:
            self.setPlaceholderText(message)
        description = f"{self._preferred}\n{message}" if self._preferred else message
        self.setToolTip(description)
        self.setAccessibleDescription(description)
