# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Serialize model choices and input admission on the same per-view queue."""

from dataclasses import dataclass
import logging

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import QComboBox, QSizePolicy

from transbridge.application.assistant_requests.session_models import SessionModels, load_models, select_model
from transbridge.config.model_presets import ModelPresetError
from transbridge.smart_assistant.service_readiness import ServiceAvailability

from .session_execution_access import execution_allowed

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Selection:
    models: SessionModels
    status: ServiceAvailability | None = None

    def capture(self):
        if self.status and not self.status.ready:
            raise ModelPresetError(self.status.message)
        return self.models.capture()


class MainModelSelector(QComboBox):
    """Keep the editor usable during local catalogue reads and session writes."""

    def __init__(self, binding, store):
        super().__init__()
        self._binding = binding
        self.store = store
        self._pending = None
        self._context = None
        self._preview = None
        self.setAccessibleName("会话主模型")
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMaximumWidth(260)
        self.setMinimumHeight(28)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setPlaceholderText("正在读取主模型…")
        self.setEnabled(False)
        self.hide()
        self.activated.connect(self._select)

    def load(self, values):
        self._context = self._binding.context
        self._pending = None
        self.clear()
        self.setEnabled(False)
        self.setPlaceholderText("正在读取主模型…")
        self._preview = (values.get("assistant_state") or {}) if values.get("_preview") else None
        self.refresh()

    def refresh(self):
        context = self._context
        if not context or not context.session_id or self._binding.closed:
            return
        preview = self._preview
        service = self._binding.service
        read_status = self._binding.facade._navigation.get("read_model_status")
        store = self.store

        def read():
            models = load_models(service, context, store.catalog(), preview=preview)
            status = read_status() if not models.explicit and not models.selected and read_status else None
            return _Selection(models, status)

        self._schedule(read)

    def capture(self):
        # A future is immutable once published. Subsequent clicks replace the
        # pointer, never the value captured by an earlier admission.
        return self._pending

    @property
    def has_selection(self):
        return self._pending is not None and (not self._pending.done() or self.currentIndex() >= 0)

    def _select(self, index):
        choice = self.itemData(index)
        if choice is None or self._preview is not None:
            return
        context, previous = self._context, self._pending
        binding = self._binding

        def persist():
            if binding.context != context or not execution_allowed(binding.facade):
                raise ValueError("会话已切换，未更改主模型。")
            return _Selection(select_model(binding.service, context, previous.result().models, choice))

        self._schedule(persist, saving=True)

    def _schedule(self, work, *, saving=False):
        binding = self._binding
        future = self._pending = binding._queue.submit(work)

        def display():
            if binding.closed or self._pending is not future or binding.context != self._context:
                return
            try:
                selection = future.result()
            except Exception as exc:
                logger.warning("Assistant model selection failed (%s)", type(exc).__name__)
                self.setEnabled(False)
                self.clear()
                self.setPlaceholderText("主模型不可用")
                if saving:
                    binding.facade.add_system_message("主模型未能保存，已重新读取会话的选择。")
                    self.refresh()
                else:
                    binding.facade.add_system_message("无法读取会话主模型，请检查设置后重新打开会话。")
                return
            self._display(selection.models, selection.status)

        def completed(_):
            try:
                binding.delivered.emit(display)
            except RuntimeError:
                logger.debug("Model selection finished after the view was destroyed")

        future.add_done_callback(completed)

    def _display(self, models, status=None):
        with QSignalBlocker(self):
            self.clear()
            self.setPlaceholderText("请选择主模型" if models.choices else "暂无可用主模型")
            for choice in models.choices:
                self.addItem(choice.name, choice)
            self.setCurrentIndex(models.choices.index(models.selected) if models.available else -1)
            self.setEnabled(bool(models.choices) and self._preview is None)
        publish = self._binding.facade._navigation.get("show_model_status")
        self.setVisible(models.explicit or models.selected is not None)
        if not models.explicit and not models.selected:
            if status and publish:
                publish(status)
            return
        name = models.selected.name if models.selected else ""
        hint = "切换只影响随后发送的新问题。" if models.available else "请重新选择主模型或检查设置。"
        self.setToolTip(f"{name}\n{hint}".strip())
        self.setAccessibleDescription(self.toolTip())
        if publish:
            publish(ServiceAvailability(name, models.available, message=hint))
