# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import QObject, QSignalBlocker, Qt
from PyQt6.QtWidgets import QListWidgetItem

from transbridge.config.llm import workflow_config

from ..config_dialogs import render_paratranz_source
from .translator_view import AITranslatorView, AITranslatorViewCallbacks


class WindowConfigView:
    """Adapter exposing config fields without leaking widgets to the presenter."""

    def __init__(
        self,
        view: AITranslatorView,
        callbacks: AITranslatorViewCallbacks,
        current_project: Callable[[], object | None],
    ) -> None:
        self._view = view
        self._callbacks = callbacks
        self._current_project = current_project

    def render_config(self, cfg: object) -> None:
        # Programmatic hydration is one transaction, never a sequence of user edits.
        blockers = [QSignalBlocker(value) for value in vars(self._view).values() if isinstance(value, QObject)]
        try:
            self._render_config(cfg)
        finally:
            del blockers

    def render_service(self, cfg: object) -> None:
        h = self._view.controls
        fields = (h.provider_combo, h.model_edit, h.apikey_edit, h.baseurl_edit)
        blockers = [QSignalBlocker(widget) for widget in fields]
        if cfg.provider != "codex":
            h.provider_combo.setCurrentIndex(0 if cfg.provider != "anthropic" else 1)
            h.model_edit.setText(cfg.model)
            h.apikey_edit.setText(cfg.api_key)
            h.baseurl_edit.setText(cfg.base_url)
        del blockers
        self._callbacks.on_provider_changed()
        self._view.refresh_service_summary(workflow_config(cfg, allow_incomplete=True))

    def _render_config(self, cfg: object) -> None:
        h = self._view.controls
        self.render_service(cfg)
        target_index = h.target_lang_combo.findData(cfg.target_lang)
        if target_index < 0:
            h.target_lang_combo.addItem(f"{cfg.target_lang}（配置不可用）", cfg.target_lang)
            target_index = h.target_lang_combo.count() - 1
        h.target_lang_combo.setCurrentIndex(target_index)
        h.concurrent_spin.setValue(cfg.max_concurrent)
        h.tokens_spin.setValue(cfg.max_tokens_per_batch)
        h.output_tokens_spin.setValue(cfg.max_output_tokens)
        h.max_terms_spin.setValue(cfg.max_terms_per_batch)
        h.json_path_edit.setText(cfg.local_json_path)
        h.csv_path_edit.setText(getattr(cfg, "local_csv_path", ""))
        h.excel_path_edit.setText(cfg.local_excel_path)
        h.excel_orig_col_edit.setText(cfg.excel_original_col)
        h.excel_trans_col_edit.setText(cfg.excel_translation_col)
        h.pp_enable_check.setChecked(cfg.enable_post_process)
        h.pp_strategy_combo.setCurrentIndex(1 if getattr(cfg, "pp_strategy", "proofread") == "strict" else 0)
        h.pp_consistency_check.setChecked(cfg.pp_enable_consistency_check)
        h.pp_format_check.setChecked(cfg.pp_enable_format_validation)
        h.pp_quality_gate_check.setChecked(cfg.pp_enable_quality_gate)
        h.pp_refinement_check.setChecked(cfg.pp_enable_refinement)
        h.pp_polish_check.setChecked(cfg.pp_enable_polish)
        h.pp_polish_scope_combo.setCurrentIndex({"all": 0, "passed": 1, "has_issues": 2}.get(cfg.pp_polish_scope, 0))
        h.pp_polish_level_combo.setCurrentIndex(
            {"light": 0, "moderate": 1, "aggressive": 2}.get(cfg.pp_polish_level, 1)
        )
        h.pp_arbitration_check.setChecked(cfg.pp_enable_arbitration)
        h.pp_strict_mode_check.setChecked(cfg.pp_strict_arbitration)
        h.polish_preview_check.setChecked(cfg.polish_preview_enabled)
        h.order_combo.setCurrentIndex(1 if getattr(cfg, "mixed_execution_order", "serial") == "parallel" else 0)
        h.rule_editor.set_rules(list(getattr(cfg, "action_rules", [])))
        embed_mode = str(getattr(cfg.embedding, "mode", "disabled") or "disabled").casefold()
        if embed_mode not in {"disabled", "local", "api"}:
            embed_mode = "local" if cfg.embedding.provider == "local" else "api"
        h.embed_provider_combo.setCurrentIndex(max(h.embed_provider_combo.findData(embed_mode), 0))
        h.embed_api_provider_combo.setCurrentIndex(max(h.embed_api_provider_combo.findData(cfg.embedding.provider), 0))
        h.embed_local_model_id_edit.setText(getattr(cfg.embedding, "local_model_id", ""))
        h.embed_local_model_edit.setText(cfg.embedding.local_model_path)
        h.embed_model_edit.setText(cfg.embedding.model)
        h.embed_apikey_edit.setText(cfg.embedding.api_key)
        h.embed_baseurl_edit.setText(cfg.embedding.base_url)
        priority_map = {
            "dynamic": "dynamic（动态词库）",
            "paratranz": "paratranz（ParaTranz 术语）",
            "json": "json（本地 JSON）",
            "csv": "csv（本地 CSV）",
            "excel": "excel（本地 Excel）",
        }
        if cfg.term_priority:
            h.priority_list.clear()
            for key in cfg.term_priority:
                if key in priority_map:
                    item = QListWidgetItem(priority_map[key])
                    item.setData(Qt.ItemDataRole.UserRole, key)
                    h.priority_list.addItem(item)
        self._callbacks.on_embed_provider_changed()
        from ..view_state import TranslatorViewPort

        TranslatorViewPort(self._view).update_post_process_controls()
        render_paratranz_source(h.priority_list, self._current_project())

    def update_config(self, cfg: object) -> object:
        h = self._view.controls
        if cfg.provider != "codex":
            cfg.provider = "anthropic" if h.provider_combo.currentIndex() == 1 else "openai_compatible"
            cfg.model = h.model_edit.text().strip()
            cfg.api_key = h.apikey_edit.text().strip()
            cfg.base_url = h.baseurl_edit.text().strip()
        cfg.target_lang = str(h.target_lang_combo.currentData() or "")
        cfg.max_concurrent = h.concurrent_spin.value()
        cfg.max_tokens_per_batch = h.tokens_spin.value()
        cfg.max_output_tokens = h.output_tokens_spin.value()
        cfg.max_terms_per_batch = h.max_terms_spin.value()
        cfg.local_json_path = h.json_path_edit.text().strip()
        cfg.local_csv_path = h.csv_path_edit.text().strip()
        cfg.local_excel_path = h.excel_path_edit.text().strip()
        cfg.excel_original_col = h.excel_orig_col_edit.text().strip() or "A"
        cfg.excel_translation_col = h.excel_trans_col_edit.text().strip() or "B"
        cfg.enable_post_process = h.pp_enable_check.isChecked()
        cfg.pp_strategy = "strict" if h.pp_strategy_combo.currentIndex() == 1 else "proofread"
        cfg.pp_enable_consistency_check = h.pp_consistency_check.isChecked()
        cfg.pp_enable_format_validation = h.pp_format_check.isChecked()
        cfg.pp_enable_quality_gate = h.pp_quality_gate_check.isChecked()
        cfg.pp_enable_refinement = h.pp_refinement_check.isChecked()
        cfg.pp_enable_polish = h.pp_polish_check.isChecked()
        cfg.pp_polish_scope = {0: "all", 1: "passed", 2: "has_issues"}.get(
            h.pp_polish_scope_combo.currentIndex(), "all"
        )
        cfg.pp_polish_level = {0: "light", 1: "moderate", 2: "aggressive"}.get(
            h.pp_polish_level_combo.currentIndex(), "moderate"
        )
        cfg.pp_enable_arbitration = h.pp_arbitration_check.isChecked()
        cfg.pp_strict_arbitration = h.pp_strict_mode_check.isChecked()
        cfg.polish_preview_enabled = h.polish_preview_check.isChecked()
        cfg.mixed_execution_order = "parallel" if h.order_combo.currentIndex() == 1 else "serial"
        cfg.action_rules = h.rule_editor.get_rules()
        embed_mode = str(h.embed_provider_combo.currentData() or "disabled")
        cfg.embedding.mode = embed_mode
        if embed_mode == "local":
            cfg.embedding.provider = "local"
        elif embed_mode == "api":
            cfg.embedding.provider = str(h.embed_api_provider_combo.currentData() or "openai")
        cfg.embedding.local_model_id = h.embed_local_model_id_edit.text().strip()
        cfg.embedding.local_model_path = ""
        cfg.embedding.model = h.embed_model_edit.text().strip()
        cfg.embedding.api_key = h.embed_apikey_edit.text().strip()
        cfg.embedding.base_url = h.embed_baseurl_edit.text().strip()
        cfg.term_priority = [
            str(h.priority_list.item(index).data(Qt.ItemDataRole.UserRole))
            for index in range(h.priority_list.count())
            if h.priority_list.item(index).data(Qt.ItemDataRole.UserRole)
        ]
        return cfg
