# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""General UI settings dialog with isolated theme preview and safe recovery UX."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from enum import StrEnum
import logging
from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QMessageBox,
    QWidget,
)

from transbridge.config.nexus import NexusConfig
from transbridge.config.text_encoding import TextEncodingDefaults
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode

from .foundation.accessibility import update_accessible_state
from .foundation.components import ComponentStyle, SemanticState, configure_dialog
from .foundation.preview import ThemePreviewWidget
from .foundation.registry import ThemeRegistry
from .foundation.theme_service import (
    ThemeApplyResult,
    ThemeApplyStatus,
    ThemePreference,
    ThemeService,
    ThemeSnapshot,
)
from .settings.center_layout import build_settings_center
from .settings.draft import SettingsConfigDraft
from .settings.sections import SettingsSection
from .settings.theme_draft import ThemeOption, UiSettingsDraft, theme_options

logger = logging.getLogger(__name__)


class PersistFailureChoice(StrEnum):
    KEEP_SESSION = "keep_session"
    RESTORE_PERSISTED = "restore_persisted"


PersistFailureResolver = Callable[[ThemeApplyResult], PersistFailureChoice]


class SettingsDialog(QDialog):
    """Own the appearance draft; shell composition owns its menu intent."""

    service_settings_requested = pyqtSignal()

    def __init__(
        self,
        theme_service: ThemeService,
        preferences,
        parent: QWidget | None = None,
        *,
        registry: ThemeRegistry | None = None,
        persist_failure_resolver: PersistFailureResolver | None = None,
        locale_service: object | None = None,
        initial_section: SettingsSection | str = SettingsSection.APPEARANCE,
        llm_config: object | None = None,
        paratranz_config: object | None = None,
        nexus_config: NexusConfig | None = None,
        reload_llm: Callable[[], object] | None = None,
        on_llm_saved: Callable[[object], None] | None = None,
        on_paratranz_saved: Callable[[object], None] | None = None,
        task_result_preferences=None,
        text_encoding_defaults: TextEncodingDefaults | None = None,
        storage_blocker: Callable[[], str] | None = None,
        app_context: object | None = None,
        section_warning: str = "",
    ) -> None:
        super().__init__(parent)
        configure_dialog(self)
        self._theme_service = theme_service
        self._preferences = preferences
        self._locale_service = locale_service
        candidate = getattr(locale_service, "gettext", None)
        self._gettext: Callable[[str], str] = candidate if callable(candidate) else lambda value: value
        self._persist_failure_resolver = persist_failure_resolver or self._ask_persist_failure
        self._initial_section = SettingsSection.parse(initial_section)
        self._paratranz_config = paratranz_config
        self._task_result_preferences = task_result_preferences
        self._text_encoding_defaults = text_encoding_defaults or TextEncodingDefaults()
        self._storage_blocker = storage_blocker
        self._app_context = app_context
        self.storage_destination: Path | None = None
        self._config_draft = SettingsConfigDraft(
            llm_config,
            paratranz_config,
            nexus_config=nexus_config,
            reload_llm=reload_llm,
            on_llm_saved=on_llm_saved,
            on_paratranz_saved=on_paratranz_saved,
        )
        self._disposed = False
        self._last_notice = ""
        self._preview_error = False
        self._theme_options = theme_options(() if registry is None else registry.themes, self._theme_service.snapshot)
        self._state = self._initial_state()
        self.setWindowTitle(self._tr("通用设置"))
        self.setMinimumSize(720, 480)
        self.resize(940, 680)
        self.setAccessibleName(self._tr("通用设置"))
        self.setAccessibleDescription(self._tr("管理外观、AI 服务、术语和安全设置"))
        self._build_ui()
        self._sync_controls()
        self._refresh_preview()
        if section_warning:
            self._show_notice(section_warning, error=True)
        self._theme_service.theme_changed.connect(self._on_active_theme_changed)

    @property
    def state(self) -> UiSettingsDraft:
        return self._state

    @property
    def preview(self) -> ThemePreviewWidget:
        return self._preview

    @property
    def last_notice(self) -> str:
        return self._last_notice

    @property
    def disposed(self) -> bool:
        return self._disposed

    @property
    def current_section(self) -> SettingsSection:
        item = self._section_list.currentItem()
        return SettingsSection.parse(None if item is None else item.data(Qt.ItemDataRole.UserRole))

    def select_section(self, section: SettingsSection | str) -> None:
        target = SettingsSection.parse(section).value
        for index in range(self._section_list.count()):
            if self._section_list.item(index).data(Qt.ItemDataRole.UserRole) == target:
                self._section_list.setCurrentRow(index)
                return

    def set_draft(self, preference: ThemePreference) -> None:
        self._state = self._state.select(preference)
        self._sync_controls()
        self._refresh_preview()

    def restore_default(self) -> None:
        self.set_draft(ThemePreference(ThemeMode.SYSTEM, DEFAULT_THEME_ID))

    def apply_draft(self) -> bool:
        if self.current_section is SettingsSection.NEXUS:
            # A Nexus connection must remain usable without valid AI or ParaTranz settings.
            page = self._settings_pages[SettingsSection.NEXUS]
            page.apply_to_draft()
            result = self._config_draft.save_nexus()
            if not result.saved:
                self._show_notice(result.message, error=True)
                return False
            page.refresh_account()
            self._show_notice(result.message or "Nexus Mods 设置已保存。", error=bool(result.message))
            return True
        encoding_page = self._settings_pages[SettingsSection.TEXT_ENCODING]
        if self.current_section is SettingsSection.TEXT_ENCODING and encoding_page.dirty:
            if not self._save_text_encodings():
                return False
            self._show_notice(self._tr("默认文本编码已保存。"))
            self._sync_controls()
            return True
        preference = self._state.draft_preference
        candidate = self._preview_candidate(preference)
        if not self._state.matches_preview(candidate):
            return False

        ai_page = self._settings_pages.get(SettingsSection.AI_SERVICE)
        if ai_page is not None and (issue := ai_page.workflow_issue):
            self.select_section(SettingsSection.AI_SERVICE)
            self._show_notice(issue, error=True)
            return False
        for page in self._settings_pages.values():
            apply_to_draft = getattr(page, "apply_to_draft", None)
            if callable(apply_to_draft):
                apply_to_draft()
        service_result = self._config_draft.save()
        if not service_result.saved:
            self._show_notice(self._tr(service_result.message or "无法保存服务设置，请检查后重试。"), error=True)
            return False
        if service_result.message:
            self._settings_pages[SettingsSection.NEXUS].refresh_account()
            self._show_notice(service_result.message, error=True)
            return False

        previous_active = self._active_preference()
        results_page = self._settings_pages.get(SettingsSection.TASK_RESULTS)
        save_results = getattr(results_page, "save", None)
        if callable(save_results):
            try:
                save_results()
            except Exception:
                logger.exception("Could not save result conflict preferences")
                self._show_notice(self._tr("无法保存冲突处理设置。请检查存储空间和写入权限后重试。"), error=True)
                return False
        if not self._save_text_encodings():
            return False
        if not self._save_dictionary_preferences():
            return False
        result = self._theme_service.set_preference(preference, persist=True)
        if result.status is ThemeApplyStatus.FAILED:
            self._theme_failure(self._tr("无法应用所选主题。"), services_saved=True)
            return False
        if result.status is ThemeApplyStatus.FALLBACK and (
            result.snapshot is None or result.snapshot.theme_id != preference.theme_id
        ):
            self._compensate_fallback(previous_active)
            self._theme_failure(self._tr("所选主题当前不可用，请选择其他主题。"), services_saved=True)
            return False

        if result.persisted:
            self._state = UiSettingsDraft(preference, self._active_preference(), preference, result.snapshot)
            self.done(QDialog.DialogCode.Accepted)
            return True

        self._show_notice(self._tr("主题已应用到本次会话，但无法保存供下次启动使用。"), error=True)
        choice = self._persist_failure_resolver(result)
        if choice is PersistFailureChoice.KEEP_SESSION:
            self._state = replace(self._state, active_preference=self._active_preference())
            self.done(QDialog.DialogCode.Accepted)
            return True

        restored = self._theme_service.set_preference(self._state.persisted_preference, persist=False)
        if restored.status is ThemeApplyStatus.FAILED:
            self._theme_failure(self._tr("无法恢复已保存的主题。"))
            return False
        self._state = replace(
            self._state,
            active_preference=self._active_preference(),
            draft_preference=self._state.persisted_preference,
            preview_snapshot=restored.snapshot,
        )
        self.done(QDialog.DialogCode.Accepted)
        return True

    def _save_text_encodings(self) -> bool:
        try:
            self._settings_pages[SettingsSection.TEXT_ENCODING].save()
        except (OSError, RuntimeError, ValueError):
            logger.exception("Could not save text encoding defaults")
            self._show_notice(self._tr("无法保存默认文本编码。请检查编码设置和写入权限。"), error=True)
            return False
        return True

    def _save_dictionary_preferences(self) -> bool:
        page = self._settings_pages.get(SettingsSection.DICTIONARY)
        save = getattr(page, "save", None)
        if not callable(save):
            return True
        try:
            save()
        except (OSError, RuntimeError, TypeError, ValueError):
            logger.exception("Could not save dictionary preferences")
            self._show_notice(self._tr("无法保存翻译词典设置。请检查写入权限后重试。"), error=True)
            return False
        return True

    def reject(self) -> None:
        self.done(QDialog.DialogCode.Rejected)

    def _accept_storage_change(self, destination: Path) -> None:
        self.storage_destination = destination
        self.accept()

    def done(self, result: int) -> None:
        self._dispose()
        super().done(result)

    def _initial_state(self) -> UiSettingsDraft:
        active = self._active_preference()
        persisted = active
        try:
            snapshot = self._preferences.load()
            persisted = ThemePreference(snapshot.theme_mode, snapshot.theme_id)
        except Exception:
            self._last_notice = self._tr("无法读取已保存设置；当前会话主题仍可正常使用。")
        draft = UiSettingsDraft.initial(persisted, active, self._theme_options)
        if draft.dirty and not self._last_notice:
            self._theme_failure(self._tr("已保存的主题当前不可用。"))
        return draft

    def _build_ui(self) -> None:
        build_settings_center(self, self._initial_section)

    def _sync_controls(self) -> None:
        preference = self._state.draft_preference
        self._set_combo_data(self._mode_combo, preference.mode)
        self._set_combo_data(self._theme_combo, preference.theme_id)
        option = next((item for item in self._theme_options if item.theme_id == preference.theme_id), None)
        provider_text = (
            self._tr("不可用") if option is None else f"{option.provider_id} · v{option.version} · {option.theme_id}"
        )
        self._provider_metadata.setText(provider_text)
        update_accessible_state(self._provider_metadata, provider_text)
        dictionary_page = self._settings_pages.get(SettingsSection.DICTIONARY)
        self._apply_button.setEnabled(
            self._state.needs_apply
            or self._config_draft.has_llm
            or self._config_draft.has_paratranz
            or self._config_draft.nexus is not None
            or self._task_result_preferences is not None
            or self._settings_pages[SettingsSection.TEXT_ENCODING].dirty
            or bool(getattr(dictionary_page, "dirty", False))
        )

    def _refresh_preview(self) -> None:
        snapshot = self._preview_candidate(self._state.draft_preference)
        self._state = replace(self._state, preview_snapshot=snapshot)
        if snapshot is None:
            snapshot = self._theme_service.snapshot()
            suffix = self._tr("（当前主题）")
        else:
            if self._preview_error:
                self._show_notice("")
            suffix = self._tr("（系统）") if self._state.draft_preference.mode is ThemeMode.SYSTEM else ""
        self._preview.show_snapshot(snapshot)
        mode_text = self._tr("深色") if snapshot.effective_scheme.value == "dark" else self._tr("浅色")
        self._effective_scheme.setText(f"{mode_text}{suffix}")
        update_accessible_state(self._effective_scheme, f"{mode_text}{suffix}")

    def _preview_candidate(self, preference: ThemePreference) -> ThemeSnapshot | None:
        try:
            snapshot = self._theme_service.preview(preference)
        except Exception:
            logger.exception("Could not preview selected theme")
            self._theme_failure(self._tr("无法生成所选主题的预览。"))
            self._preview_error = True
            return None
        if snapshot.theme_id != preference.theme_id:
            logger.warning("Theme preview fell back from %s to %s", preference.theme_id, snapshot.theme_id)
            self._theme_failure(self._tr("所选主题当前不可用，请选择其他主题。"))
            self._preview_error = True
            return None
        return snapshot

    def _theme_failure(self, reason: str, *, services_saved: bool = False) -> None:
        current = self._theme_service.snapshot()
        name = next((item.display_name for item in self._theme_options if item.theme_id == current.theme_id), "")
        scheme = self._tr("深色") if current.effective_scheme.value == "dark" else self._tr("浅色")
        status = self._tr("当前使用{name}（{scheme}）。").format(name=name or self._tr("默认主题"), scheme=scheme)
        if services_saved and (self._config_draft.has_llm or self._config_draft.has_paratranz):
            reason = self._tr("服务设置已保存。") + reason
        self._show_notice(reason + status, error=True)

    def _on_mode_changed(self, _index: int) -> None:
        mode = self._mode_combo.currentData()
        if isinstance(mode, ThemeMode):
            self.set_draft(ThemePreference(mode, self._state.draft_preference.theme_id))

    def _on_theme_changed(self, _index: int) -> None:
        theme_id = self._theme_combo.currentData()
        if isinstance(theme_id, str) and theme_id:
            self.set_draft(ThemePreference(self._state.draft_preference.mode, theme_id))

    def _on_active_theme_changed(self, _revision: int, _snapshot: ThemeSnapshot) -> None:
        if self._disposed:
            return
        self._state = replace(self._state, active_preference=self._active_preference())
        if self._state.draft_preference.mode is ThemeMode.SYSTEM:
            self._refresh_preview()
        self._sync_controls()

    def _active_preference(self) -> ThemePreference:
        snapshot = self._theme_service.snapshot()
        return ThemePreference(self._theme_service.preference.mode, snapshot.theme_id)

    def _compensate_fallback(self, previous_active: ThemePreference) -> None:
        persisted = self._state.persisted_preference
        restored = self._theme_service.set_preference(previous_active, persist=False)
        if restored.status is not ThemeApplyStatus.FAILED:
            try:
                self._preferences.save_theme_preference(persisted.mode, persisted.theme_id)
            except Exception:
                logger.exception("Could not restore persisted theme preference after fallback")

    def _ask_persist_failure(self, _result: ThemeApplyResult) -> PersistFailureChoice:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(self._tr("主题未保存"))
        box.setText(self._tr("主题已应用到本次会话，但无法保存供下次启动使用。"))
        keep = box.addButton(self._tr("保留本次会话"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(self._tr("恢复已保存主题"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return (
            PersistFailureChoice.KEEP_SESSION if box.clickedButton() is keep else PersistFailureChoice.RESTORE_PERSISTED
        )

    def _show_notice(self, message: str, *, error: bool = False) -> None:
        self._preview_error = False
        self._last_notice = message
        if hasattr(self, "_feedback"):
            self._feedback.setText(message)
            self._feedback.setVisible(bool(message))
            self._feedback.setProperty("tbStatusId", "error" if error else "info")
            ComponentStyle.apply_state(self._feedback, SemanticState.ERROR if error else SemanticState.INFO)

    def _dispose(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        for controller in getattr(self, "_connection_controllers", ()):
            controller.close()
        for page in getattr(self, "_settings_pages", {}).values():
            dispose = getattr(page, "dispose", None)
            if callable(dispose):
                dispose()
        try:
            self._theme_service.theme_changed.disconnect(self._on_active_theme_changed)
        except (TypeError, RuntimeError):
            pass
        self._preview.dispose()

    def _tr(self, msgid: str) -> str:
        return self._gettext(msgid)

    @staticmethod
    def _set_combo_data(combo: QComboBox, value: object) -> None:
        index = combo.findData(value)
        if index >= 0 and combo.currentIndex() != index:
            previous = combo.blockSignals(True)
            combo.setCurrentIndex(index)
            combo.blockSignals(previous)


__all__ = [
    "PersistFailureChoice",
    "SettingsDialog",
    "ThemeOption",
    "UiSettingsDraft",
]
