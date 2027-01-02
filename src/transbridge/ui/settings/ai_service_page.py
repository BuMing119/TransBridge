# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Global LLM service and request-default settings page."""

from __future__ import annotations

from PyQt6.QtWidgets import QComboBox, QDoubleSpinBox, QFormLayout, QLabel, QLineEdit, QPushButton

from transbridge.config.llm import DEFAULT_MAX_CONCURRENT, MAX_CONCURRENT
from transbridge.config.translation_preferences import apply_service_preferences
from transbridge.infra.llm_request_config import (
    ANTHROPIC_DEFAULT_ENDPOINT,
    OPENAI_DEFAULT_ENDPOINT,
    TRANSLATION_OUTPUT_TOKENS,
)
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle

from .page_common import SettingsPage, apply_if_present, password_editor, spin_box


class AiServicePage(SettingsPage):
    def __init__(self, config: object, *, secret_read_only: bool = False, parent=None, locale_service=None) -> None:
        super().__init__(parent)
        self._config = config
        self._locale = locale_service
        form = QFormLayout(self)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self._note = QLabel(self)
        self._note.setWordWrap(True)
        form.addRow(self._note)

        self.provider_combo = QComboBox(self)
        ComponentStyle.apply_static(self.provider_combo, ComponentKind.INPUT)
        self.provider_combo.addItem(self._text("OpenAI 兼容", "OpenAI compatible"), "openai_compatible")
        self.provider_combo.addItem("Anthropic", "anthropic")
        self._api_provider = str(getattr(config, "provider", "openai_compatible"))
        index = self.provider_combo.findData(self._api_provider)
        self.provider_combo.setCurrentIndex(max(0, index))
        self.provider_combo.setAccessibleName(self._text("供应商", "Provider"))
        form.addRow(self.provider_combo.accessibleName(), self.provider_combo)

        self.model_edit = QLineEdit(str(getattr(config, "model", "") or ""), self)
        ComponentStyle.apply_static(self.model_edit, ComponentKind.INPUT)
        self.model_edit.setPlaceholderText("如 gpt-4o / deepseek-chat")
        model_label = self._text("默认模型", "Default model")
        form.addRow(model_label, self.model_edit)

        self.api_key_edit = password_editor(
            bool(getattr(config, "api_key", "")), read_only=secret_read_only, parent=self
        )
        form.addRow("API Key", self.api_key_edit)

        self.base_url_edit = QLineEdit(str(getattr(config, "base_url", "") or ""), self)
        ComponentStyle.apply_static(self.base_url_edit, ComponentKind.INPUT)
        self._refresh_endpoint_placeholder()
        form.addRow("Base URL", self.base_url_edit)

        self.concurrent_spin = spin_box(
            1,
            MAX_CONCURRENT,
            int(getattr(config, "max_concurrent", DEFAULT_MAX_CONCURRENT) or DEFAULT_MAX_CONCURRENT),
            self,
        )
        form.addRow("默认最大并发", self.concurrent_spin)
        self.retries_spin = spin_box(0, 20, int(getattr(config, "llm_max_retries", 2) or 0), self)
        form.addRow("失败重试次数", self.retries_spin)
        self.input_tokens_spin = spin_box(
            1, 1_000_000, int(getattr(config, "max_tokens_per_batch", 2000) or 2000), self
        )
        form.addRow("每请求业务内容 Token 上限", self.input_tokens_spin)
        self.output_tokens_spin = spin_box(0, 1_000_000, int(getattr(config, "max_output_tokens", 0) or 0), self)
        self.output_tokens_spin.setSpecialValueText("自动")
        self.output_tokens_spin.setToolTip(
            f"自动模式下，Anthropic 翻译使用 {TRANSLATION_OUTPUT_TOKENS:,} Token。OpenAI 兼容翻译使用服务端默认值。"
        )
        form.addRow("默认输出 Token 上限", self.output_tokens_spin)
        self.temperature_spin = QDoubleSpinBox(self)
        ComponentStyle.apply_static(self.temperature_spin, ComponentKind.INPUT)
        self.temperature_spin.setRange(0.0, 2.0)
        self.temperature_spin.setSingleStep(0.1)
        self.temperature_spin.setValue(float(getattr(config, "temperature", 0.0) or 0.0))
        form.addRow("Temperature", self.temperature_spin)
        self.test_button = QPushButton(self._text("测试 AI 连接", "Test AI connection"), self)
        ComponentStyle.apply_static(self.test_button, ComponentKind.BUTTON)
        form.addRow(self.test_button)
        self.test_status = QLabel("", self)
        self.test_status.setWordWrap(True)
        form.addRow("连接结果", self.test_status)
        self._note.setText(self._text("以下设置用于批量翻译和校对。", "Used for batch translation and proofreading."))
        self.provider_combo.currentIndexChanged.connect(self._sync_provider)

    def _text(self, source: str, english: str) -> str:
        if self._locale is None:
            return source
        value = self._locale.gettext(source)
        language = getattr(getattr(self._locale, "snapshot", None), "active_locale", "")
        return english if value == source and language.partition("-")[0].lower() == "en" else value

    def _sync_provider(self) -> None:
        self._api_provider = self.provider_combo.currentData()
        self._apply_provider_defaults()

    def _refresh_endpoint_placeholder(self) -> None:
        anthropic = self._api_provider == "anthropic"
        self.base_url_edit.setPlaceholderText(ANTHROPIC_DEFAULT_ENDPOINT if anthropic else OPENAI_DEFAULT_ENDPOINT)
        self.base_url_edit.setToolTip("留空时读取 ANTHROPIC_BASE_URL，未设置时使用官方地址。" if anthropic else "")

    def _apply_provider_defaults(self) -> None:
        self._refresh_endpoint_placeholder()
        address = self.base_url_edit.text().strip()
        if self._api_provider == "anthropic":
            if address.rstrip("/") == OPENAI_DEFAULT_ENDPOINT:
                self.base_url_edit.clear()
        elif not address:
            self.base_url_edit.setText(OPENAI_DEFAULT_ENDPOINT)

    def apply_api_fields(self, cfg: object) -> None:
        """Only explicit API selections may prepare a connection test or update the API draft."""
        apply_service_preferences(
            cfg,
            {"provider": self._api_provider, "model": self.model_edit.text(), "base_url": self.base_url_edit.text()},
        )
        if self.api_key_edit.isEnabled() and self.api_key_edit.text():
            apply_if_present(cfg, "api_key", self.api_key_edit.text().strip())

    def apply_to_draft(self) -> None:
        cfg = self._config
        self.apply_api_fields(cfg)
        apply_service_preferences(
            cfg, {"max_output_tokens": self.output_tokens_spin.value(), "temperature": self.temperature_spin.value()}
        )
        apply_if_present(cfg, "max_concurrent", self.concurrent_spin.value())
        apply_if_present(cfg, "llm_max_retries", self.retries_spin.value())
        apply_if_present(cfg, "max_tokens_per_batch", self.input_tokens_spin.value())


__all__ = ["AiServicePage"]
