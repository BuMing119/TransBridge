# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
import logging

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QWidget

from .translator_view import AITranslatorView, AITranslatorViewCallbacks

logger = logging.getLogger(__package__)


class ConfigAutosaveBinding:
    """Own the debounced Qt connections and releases its timer on close."""

    def __init__(
        self,
        view: AITranslatorView,
        parent: QWidget,
        save_callback: Callable[[], object],
        callbacks: AITranslatorViewCallbacks,
        *,
        refresh_callback: Callable[[], None] | None = None,
    ) -> None:
        self._view = view
        self._callbacks = callbacks
        self._save_callback = save_callback
        self._refresh_callback = refresh_callback
        self._timer = QTimer(parent)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._save_safely)
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        h = self._view.controls
        for signal in (
            h.provider_combo.currentIndexChanged,
            h.target_lang_combo.currentIndexChanged,
            h.apikey_edit.textChanged,
            h.baseurl_edit.textChanged,
            h.output_tokens_spin.valueChanged,
            h.max_terms_spin.valueChanged,
            h.json_path_edit.textChanged,
            h.csv_path_edit.textChanged,
            h.excel_path_edit.textChanged,
            h.excel_orig_col_edit.textChanged,
            h.excel_trans_col_edit.textChanged,
            h.priority_list.model().rowsMoved,
            h.pp_enable_check.toggled,
            h.pp_strategy_combo.currentIndexChanged,
            h.pp_consistency_check.toggled,
            h.pp_format_check.toggled,
            h.pp_quality_gate_check.toggled,
            h.pp_refinement_check.toggled,
            h.pp_polish_check.toggled,
            h.pp_polish_scope_combo.currentIndexChanged,
            h.pp_polish_level_combo.currentIndexChanged,
            h.pp_arbitration_check.toggled,
            h.pp_strict_mode_check.toggled,
            h.polish_preview_check.toggled,
            h.embed_provider_combo.currentIndexChanged,
            h.embed_api_provider_combo.currentIndexChanged,
            h.embed_local_model_id_edit.textChanged,
            h.embed_local_model_edit.textChanged,
            h.embed_model_edit.textChanged,
            h.embed_apikey_edit.textChanged,
            h.embed_baseurl_edit.textChanged,
            h.order_combo.currentIndexChanged,
        ):
            signal.connect(self.schedule)
        for signal in (
            h.model_edit.textChanged,
            h.concurrent_spin.valueChanged,
            h.tokens_spin.valueChanged,
            h.rule_editor.rules_changed,
        ):
            signal.connect(self.schedule_scope)
        h.pp_enable_check.toggled.connect(self._callbacks.on_pp_enable_changed)
        h.pp_strategy_combo.currentIndexChanged.connect(self._callbacks.on_pp_enable_changed)
        h.pp_polish_check.toggled.connect(self._callbacks.on_polish_changed)

    def schedule(self, *_args: object) -> None:
        request = self._refresh_callback
        if request is not None:
            request()
        else:
            self._callbacks.update_estimate()
            self._callbacks.update_quick_run()
        self._timer.start(2000)

    def schedule_scope(self, *_args: object) -> None:
        self.schedule()

    def close(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
            self._save_safely()

    def _save_safely(self) -> None:
        try:
            self._save_callback()
        except Exception as exc:
            logger.warning("AI configuration autosave failed: %s", exc, exc_info=True)
