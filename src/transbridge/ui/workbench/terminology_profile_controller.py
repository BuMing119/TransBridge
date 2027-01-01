# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Qt binding for Project/Variant-scoped terminology profile selection."""

from __future__ import annotations

from dataclasses import replace
import logging

from PyQt6.QtCore import QObject, pyqtSignal

from transbridge.application.terminology_profiles import TerminologyProfileImportPolicy

from .profile_refresh import _READ, ProfileRefreshCoordinator
from .terminology_alignment import AlignmentBarBinding, freeze_alignment_scope
from .terminology_profile_bar import (
    APPLIED_SCHEME,
    TerminologyProfileBar,
    TerminologyProfileBarState,
    TerminologyProfileChoice,
)

logger = logging.getLogger(__name__)


class TerminologyProfileUiController(QObject):
    """Preview a target scheme while retaining the variant's applied revision."""

    state_changed = pyqtSignal(object)
    write_readiness_changed = pyqtSignal()

    def __init__(self, ctx, factory, bar: TerminologyProfileBar, preview, parent=None, *, thread_pool=None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._factory = factory
        self._bar = bar
        self._preview = preview
        self._service = None
        self._project_id: str | None = None
        self._manager = None
        self._manager_identity = None
        self._state = TerminologyProfileBarState()
        self._state_identity = None
        self._refresh_pending = False
        self._preview_selection = _READ
        coordinator = getattr(preview, "terminology_preview", None)
        if coordinator is not None:
            coordinator.write_readiness_changed.connect(self.write_readiness_changed)
        cache_for = getattr(factory, "alignment_cache_for", None)
        if coordinator is not None and callable(cache_for):
            coordinator.set_cache_provider(lambda: None if self.identity is None else cache_for(*self.identity))
        self._alignment = AlignmentBarBinding(
            bar,
            getattr(preview, "terminology_preview", None),
            scope=lambda: freeze_alignment_scope(ctx),
            context_identity=lambda: (
                self.identity,
                getattr(ctx, "project_revision", None),
                getattr(ctx, "variant_revision", None),
            ),
        )
        self._refresh = ProfileRefreshCoordinator(
            self, factory, identity=lambda: self.identity, owner=bar, thread_pool=thread_pool
        )
        self._refresh.ready.connect(self._refreshed)
        self._refresh.failed.connect(self._refresh_failed)
        bar.selection_requested.connect(self.select)
        bar.manage_requested.connect(self.open_manager)
        ctx.project_changed.connect(self.refresh)
        ctx.variant_changed.connect(lambda _variant_id: self.refresh())
        self.refresh()

    @property
    def state(self) -> TerminologyProfileBarState:
        return self._state

    @property
    def refresh_pending(self) -> bool:
        return self._refresh_pending

    @property
    def write_pending(self) -> bool:
        preview = getattr(self._preview, "terminology_preview", None)
        return self.refresh_pending or bool(preview and preview.pending)

    @property
    def write_ready(self) -> bool:
        if self.refresh_pending or not self.state.enabled or self.identity != self._state_identity:
            return False
        preview = getattr(self._preview, "terminology_preview", None)
        return preview is None or preview.write_ready

    @property
    def write_error(self) -> str:
        if self.refresh_pending or self.write_ready:
            return ""
        if not self.state.enabled:
            return self.state.detail
        preview = getattr(self._preview, "terminology_preview", None)
        if preview is not None and preview.error:
            return preview.message
        return "" if self.write_pending else "正文或翻译版本已变化，请先核对当前译名方案。"

    @property
    def identity(self) -> tuple[str, str] | None:
        identity = getattr(self._ctx, "active_version_identity", None)
        if identity is None:
            return None
        return str(identity[0]), str(identity[1])

    def _loaded_identity(self) -> tuple[str, str]:
        identity = self.identity
        if identity is None or identity != self._state_identity:
            raise RuntimeError("工程或翻译版本已变化，请先核对当前译名方案。")
        if self._refresh_pending or not self._state.enabled:
            raise RuntimeError(self._state.load_error or "正在读取译名方案，请稍候。")
        return identity

    def capture_write_projection(self):
        """Freeze the visible source, target and base without reading storage."""

        identity = self._loaded_identity()
        from transbridge.application.terminology_profiles import (
            FrozenProfileWriteProjection,
            TerminologyProfileProjector,
        )

        preview = getattr(self._preview, "terminology_preview", None)
        projector = TerminologyProfileProjector() if preview is None else preview.capture_projector()
        return FrozenProfileWriteProjection(
            identity[0],
            identity[1],
            self._state.selected_revision,
            projector,
            self._state.base_snapshot,
            source_profile=self._state.applied_revision,
        )

    def capture_export_schemes(self):
        from transbridge.application.terminology_profiles.export_source import ProfileExportSource

        return ProfileExportSource(
            tuple(
                (choice.profile_id, choice.label)
                for choice in self.state.choices
                if choice.profile_id != APPLIED_SCHEME
            ),
            self._service,
            self.capture_write_projection(),
        )

    def preview_source_import(
        self, source, *, policy=TerminologyProfileImportPolicy.KEEP_EXISTING, target_profile_id=None
    ):
        """Build a Qt-free import preview for the current Project/Variant."""

        project_id, variant_id = self._loaded_identity()
        read_base = getattr(self._factory, "base_terminology_snapshot", None)
        if not callable(read_base):
            raise RuntimeError("无法读取当前工程的术语，暂时不能创建译名方案。")
        from transbridge.application.terminology_profiles import TerminologyProfileImportService

        base_snapshot = read_base(project_id, variant_id)
        if target_profile_id is not None:
            if self.state.selected_profile_id != target_profile_id:
                raise RuntimeError("当前方案已变化，请重新导入。")
            from transbridge.application.terminology_profiles.existing_import import preview_existing_import

            return preview_existing_import(
                self._service, project_id, variant_id, base_snapshot, source, target_profile_id, policy=policy
            )
        if not getattr(source, "entries", ()):
            raise RuntimeError("该外部来源没有可保存的有效术语。")
        return TerminologyProfileImportService(self._service).preview(
            project_id,
            variant_id,
            base_snapshot,
            source,
            policy=policy,
        )

    def create_from_source_import(self, name: str, preview, *, select: bool = False):
        """Create and publish one imported profile, then refresh every bound view."""

        project_id, variant_id = self._loaded_identity()
        if (project_id, variant_id) != (preview.project_id, preview.variant_id):
            raise RuntimeError("工程或翻译版本已变化，请重新导入。")
        if preview.target_publication is not None:
            target = preview.target_publication
            if self.state.selected_profile_id != target.profile_id:
                raise RuntimeError("当前方案已变化，请重新导入。")
            from transbridge.application.terminology_profiles import TerminologyProfileImportResult

            published = self._service.publish_reviewed(target)
            result = TerminologyProfileImportResult(self._service.get_profile(target.profile_id), published)
            self._preview_selection = target.profile_id
            self.refresh()
            return result
        read_base = getattr(self._factory, "base_terminology_snapshot", None)
        if not callable(read_base):
            raise RuntimeError("无法读取当前工程的术语，暂时不能创建译名方案。")
        current_base = read_base(project_id, variant_id)
        if getattr(getattr(current_base, "status", None), "value", None) not in {"ready", "no_project_version"}:
            raise RuntimeError("当前项目术语不可读取，请修复后重新预览外部来源。")
        if (
            current_base.version_id != preview.base_version_id
            or current_base.content_digest != preview.base_content_digest
        ):
            raise RuntimeError("项目术语在预览后发生了变化，请重新读取外部来源。")
        from transbridge.application.terminology_profiles import TerminologyProfileImportService

        result = TerminologyProfileImportService(self._service).create_and_publish(
            project_id,
            variant_id,
            name,
            preview,
            select=False,
        )
        if select:
            self._preview_selection = result.published.profile_id
        self.refresh()
        return result

    def refresh(self) -> None:
        identity = self.identity
        if self._manager is not None and identity != self._manager_identity:
            manager = self._manager
            self._manager = None
            self._manager_identity = None
            manager.context_changed()
        if identity is None:
            self._refresh.invalidate()
            self._refresh_pending = False
            self._service = None
            self._project_id = None
            self._state_identity = None
            self._preview_selection = _READ
            self._preview.set_terminology_profile(None)
            self._render(TerminologyProfileBarState())
            return
        if identity != self._state_identity:
            self._state = TerminologyProfileBarState()
            self._preview_selection = _READ
            self._preview.set_terminology_profile(None)
        if self._project_id != identity[0]:
            self._service = None
            self._project_id = None
        self._state_identity = identity
        self._loading("正在读取译名方案…")
        self._refresh.request(identity, service=self._service, selection=self._preview_selection)

    def _loading(self, message):
        self._refresh_pending = True
        self._render(
            replace(
                self._state,
                enabled=False,
                can_manage=False,
                detail=message,
                selection_error="",
                loading=True,
                load_error="",
            )
        )

    def _refresh_failed(self, identity, error):
        logger.warning("Could not read naming schemes for %s", identity, exc_info=error)
        self._refresh_pending = False
        detail = (
            "无法读取译名方案，请检查工程目录的访问权限。"
            if isinstance(error, PermissionError)
            else "无法读取译名方案，请核对当前工程和翻译版本。"
        )
        self._render(
            replace(self._state, loading=False, enabled=False, can_manage=False, detail=detail, load_error=detail)
        )

    def _refreshed(self, identity, result):
        self._refresh_pending = False
        self._service = result.service
        self._project_id = identity[0]
        profiles, selected, base = result.profiles, result.selected, result.base
        applied = result.applied

        choices = []
        for profile in profiles:
            revision = getattr(profile, "latest_published_revision", None)
            if revision is None:
                continue
            label = profile.name
            if selected is not None and profile.profile_id == selected.profile_id and selected.revision != revision:
                label = f"{profile.name}（有更新）"
            elif selected is not None and profile.profile_id == selected.profile_id and selected.name != profile.name:
                label = f"{profile.name}（名称未发布）"
            choices.append(TerminologyProfileChoice(profile.profile_id, label))
        if applied is not None:
            choices.insert(0, TerminologyProfileChoice(APPLIED_SCHEME, f"{applied.name}（当前翻译版本）"))
        selected_id = None if selected is None else selected.profile_id
        state = TerminologyProfileBarState(
            choices=tuple(choices),
            selected_profile_id=selected_id,
            enabled=True,
            can_manage=True,
            selected_revision=selected,
            applied_revision=applied,
            base_snapshot=base,
        )
        target_name = "项目默认译名" if selected is None else f"“{selected.name}”"
        detail = (
            f"正在预览{target_name}；保存为翻译版本后才会关联该方案。"
            if state.is_preview
            else f"当前翻译版本使用{target_name}；正文可直接编辑。"
        )
        if result.selection_error:
            logger.warning("Could not switch naming scheme for %s: %s", identity, result.selection_error)
            self._preview_selection = _READ
            detail = f"切换失败。当前翻译版本使用{target_name}，请重新选择方案。"
        self._preview.set_terminology_profile(selected, base_snapshot=base, source_profile=applied)
        self._render(
            replace(
                state,
                detail=detail,
                selection_error=detail if result.selection_error else "",
            )
        )

    def select(self, profile_id: str | None) -> None:
        identity = self.identity
        if identity is None or self._service is None or identity != self._state_identity or self._state.load_error:
            self.refresh()
            return
        self._loading("正在切换译名方案…")
        self._preview_selection = (
            _READ if profile_id == APPLIED_SCHEME else (None if profile_id is None else str(profile_id))
        )
        self._refresh.request(identity, service=self._service, selection=self._preview_selection)

    def open_manager(self, *, original: str | None = None, scope=None, rename=False, create_from_base=False) -> None:
        identity = self.identity
        if identity is None or identity != self._state_identity or self._service is None or not self._state.can_manage:
            self.refresh()
            return
        if self._manager is not None and self._manager.isVisible():
            if not self._manager.select_profile(self._state.selected_profile_id):
                return
            self._manager.raise_()
            self._manager.activateWindow()
            self._manager.open_intent(original=original, scope=scope, rename=rename, create_from_base=create_from_base)
            return
        from transbridge.ui.tools.terminology_profiles import TerminologyProfileManagerDialog

        project_id, variant_id = str(identity[0]), str(identity[1])
        read_base = getattr(self._factory, "base_terminology_snapshot", None)
        manager = TerminologyProfileManagerDialog(
            self._service,
            project_id,
            self._bar.window(),
            selected_profile_id=self._state.selected_profile_id,
            project_name=getattr(self._ctx, "project_name", None),
            variant_names={str(item["id"]): str(item["name"]) for item in getattr(self._ctx, "project_variants", ())},
            variant_id=variant_id,
            base_snapshot_reader=(lambda: read_base(project_id, variant_id)) if callable(read_base) else None,
        )
        manager.profiles_changed.connect(self._profiles_changed)
        manager.preview_requested.connect(self.select)
        manager.finished.connect(lambda _result, current=manager: self._clear_manager(current))
        self._manager = manager
        self._manager_identity = self.identity
        manager.open()
        manager.open_intent(original=original, scope=scope, rename=rename, create_from_base=create_from_base)

    def _clear_manager(self, manager) -> None:
        if self._manager is manager:
            self._manager = None

    def _profiles_changed(self) -> None:
        self.refresh()

    def _render(self, state: TerminologyProfileBarState) -> None:
        self._state = state
        self._bar.render(state)
        self._alignment.set_state(state)
        self.state_changed.emit(state)
        self.write_readiness_changed.emit()


__all__ = ["TerminologyProfileUiController"]
