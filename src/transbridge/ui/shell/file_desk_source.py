# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Open a file in its saved translation context, or provision one from the file."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from transbridge.application.contracts import Diagnostic, DomainError, ErrorCategory, RequestContext
from transbridge.application.io.contracts import FormatId
from transbridge.application.io.plugin_localized_sources import (
    LOCALIZED_RESOURCE_FINGERPRINTS,
    live_localized_resource_fingerprints,
    localized_plugin_header,
)
from transbridge.application.io.publish.filesystem import OsPublishFilesystem
from transbridge.application.projects.recent_catalog import ProjectCatalogEntry
from transbridge.application.projects.source_extraction import reconstructed_source_snapshot
from transbridge.application.projects.source_hydration_cache import source_path_authorizer
from transbridge.application.projects.write_inputs import bind_plugin_write_input
from transbridge.config.text_encoding import DEFAULT_SOURCE_LANGUAGE
from transbridge.persistence.project_provisioning import TranslationIoProjectSourcePreparer
from transbridge.ui.coordinators.guided_project_coordinator import GuidedDraftPhase, GuidedProjectCoordinator
from transbridge.ui.coordinators.project_creation_operation import ProjectCreationOperation
from transbridge.ui.workbench.file_source_formats import FILE_FILTER_HINTS, FILE_SOURCE_FILTER

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _FileMatch:
    project: ProjectCatalogEntry
    source_namespace: str


@dataclass(frozen=True)
class _FileDestination:
    matches: tuple[_FileMatch, ...]
    new_name: str
    fingerprint: str | None


def _find_destination(catalog, path: Path, context: RequestContext) -> _FileDestination:
    authorize = source_path_authorizer(context)
    if authorize is not None:
        authorize(path)
    listing = catalog.list_projects()
    names = {entry.name.casefold() for entry in listing.projects}
    stem = path.stem.strip()[:80] or "翻译文件"
    name = stem
    index = 1
    while name.casefold() in names:
        index += 1
        suffix = f" ({index})"
        name = stem[: 80 - len(suffix)] + suffix

    matches = []
    fingerprint = None
    localized = None
    live_resources = {}
    for entry in listing.projects:
        if not entry.available:
            continue
        for source in catalog.file_sources(entry.project_id):
            if not source.reference_path or Path(source.reference_path) != path:
                continue
            # A mod update often replaces a plugin at exactly the same path.
            # Stored sources retain a fingerprint rather than the original plugin bytes.
            if fingerprint is None:
                fingerprint = OsPublishFilesystem().fingerprint(str(path)).sha256
            if fingerprint != source.fingerprint:
                continue
            if source.format_id is FormatId.PLUGIN_SSE and dict(source.options).get("discover_sibling_strings", True):
                if localized is None:
                    with path.open("rb") as stream:
                        localized = localized_plugin_header(stream.read(12))
                if localized and not _matches_localized_source(
                    catalog, entry.project_id, source, path, context, live_resources, authorize=authorize
                ):
                    continue
            matches.append(_FileMatch(entry, source.namespace.value))
            break
    return _FileDestination(tuple(matches), name, fingerprint)


def _matches_localized_source(catalog, project_id, source, path, context, live_resources, *, authorize):
    binding = catalog.localized_source_binding(project_id, source)
    if binding is None:
        return False
    info, entries = binding
    fields = dict(info.format_fields)
    expected_resources = fields.get(LOCALIZED_RESOURCE_FINGERPRINTS)
    if expected_resources is not None or authorize is not None:
        language = fields.get("localized_language", dict(info.options).get("language", DEFAULT_SOURCE_LANGUAGE))
        if language not in live_resources:
            try:
                live_resources[language] = live_localized_resource_fingerprints(path, language, authorize=authorize)
            except (OSError, ValueError):
                logger.debug("Could not verify localized resources for %s", path, exc_info=True)
                live_resources[language] = None
        if live_resources[language] is None:
            return False
        if expected_resources is not None:
            return expected_resources == live_resources[language]
    try:
        bind_plugin_write_input(
            reconstructed_source_snapshot(info, ()),
            entries,
            str(path),
            context,
            TranslationIoProjectSourcePreparer(),
            require_same_entries=True,
        )
    except DomainError as exc:
        if exc.category not in {ErrorCategory.PREREQUISITE, ErrorCategory.CONFLICT, ErrorCategory.PERMISSION}:
            raise
        logger.debug("Saved localized source %s could not be verified (%s)", info.namespace.value, exc.code)
        return False
    return True


class FileDeskSource(QObject):
    changed = pyqtSignal()

    def __init__(self, host) -> None:
        super().__init__(host if isinstance(host, QObject) else None)
        self._host = host
        self._busy = False
        self._creation = ProjectCreationOperation(host)
        self._guided = GuidedProjectCoordinator(
            host.project_commands,
            host.runtime_context,
            dispatch=self._dispatch_creation,
            on_state=self._creation_state,
            on_created=lambda _value: self._finish(),
        )

    @property
    def busy(self) -> bool:
        return self._busy

    def open_source(self) -> None:
        if self.busy:
            return
        path, selected_filter = QFileDialog.getOpenFileName(self._host, "打开源文件", "", FILE_SOURCE_FILTER)
        if path:
            self.open_path(path, format_hint=FILE_FILTER_HINTS.get(selected_filter))

    def open_path(self, path: str, *, format_hint: str | None = None) -> None:
        if self.busy:
            return
        host = self._host
        selected = Path(path).absolute()
        identity = host.context.active_version_identity
        self._busy = True
        self.changed.emit()

        def locate() -> _FileDestination | Diagnostic:
            try:
                return _find_destination(host.context.project_catalog, selected, host.runtime_context)
            except DomainError as exc:
                logger.warning("Cannot locate source file (%s)", exc.code)
                return Diagnostic.from_error(exc)

        def located(destination: _FileDestination | Diagnostic):
            if host.close_pending or host.context.active_version_identity != identity:
                self._finish()
                return
            if isinstance(destination, Diagnostic):
                if destination.code == "PATH_OUTSIDE_GRANT":
                    self._fail("源文件或所需的 Strings 资源超出授权范围。请授权访问所在目录后重试。")
                else:
                    self._fail("请检查源文件及其所需的资源是否可读。")
                return
            self._open_destination(destination, selected, format_hint)

        if not host.start_foreground_task(
            locate,
            message="正在打开源文件…",
            on_result=located,
            on_error=self._fail,
        ):
            self._finish()

    def _open_destination(self, destination: _FileDestination, path: Path, hint: str | None) -> None:
        host = self._host
        identity = host.context.active_version_identity

        def still_current():
            if host.close_pending or host.context.active_version_identity != identity:
                self._fail("当前文件已切换，请重新选择。")
                return False
            return True

        active = next(
            (item for item in destination.matches if item.project.project_id == host.context.active_project_id), None
        )
        if active is not None:
            self._select_source(active.source_namespace, path, destination.fingerprint)
            return
        if destination.matches:
            match = destination.matches[0]
            if len(destination.matches) > 1:
                candidates = {item.project.name: item for item in destination.matches}
                name, accepted = QInputDialog.getItem(
                    host, "继续已有翻译", "选择要继续的翻译", list(candidates), 0, False
                )
                if not accepted:
                    self._finish()
                    return
                if not still_current():
                    return
                match = candidates[name]
            host.project_coordinator.open_project_path(
                match.project.path,
                on_finished=lambda success: (
                    self._select_source(match.source_namespace, path, destination.fingerprint)
                    if success
                    else self._finish()
                ),
            )
            return

        def create(saved=True):
            if not saved:
                self._finish()
                return
            if not still_current():
                return
            self._guided.begin_sources((str(path),), source_format_hint=hint)
            self._guided.set_project_name(destination.new_name)
            if not self._guided.create() and self.busy:
                self._fail("文件尚未打开，请重试。")

        if host.context.dirty or host.context.authoritative_projection_diverged():
            answer = QMessageBox.question(
                host,
                "保存当前译文",
                "保存当前修改并打开所选文件？",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Save,
            )
            if answer != QMessageBox.StandardButton.Save:
                self._finish()
                return
            if still_current() and not host.save_current_project_async(on_finished=create):
                self._finish()
            return
        create()

    def _select_source(self, namespace: str, path: Path, fingerprint: str | None) -> None:
        context = self._host.context
        for key, slot in context.slots.items():
            if (
                slot.source_namespace == namespace
                and slot.reference_path
                and Path(slot.reference_path) == path
                and slot.source_snapshot is not None
                and slot.source_snapshot.sha256 == fingerprint
            ):
                context.activate_slot(key)
                self._finish()
                return
        self._fail("保存的来源已发生变化，请重新选择文件。")

    def _dispatch_creation(self, operation, _message, on_result, on_error):
        state = self._guided.state
        if state.phase is GuidedDraftPhase.COMMITTING:
            return self._creation.start(
                operation, "正在打开源文件…", on_result, on_error, has_sources=True, preview_token=state.preview_token
            )
        return self._host.start_foreground_task(
            operation, message="正在读取源文件…", on_result=on_result, on_error=on_error
        )

    def _creation_state(self, state) -> None:
        if state.phase is GuidedDraftPhase.FAILED:
            self._fail(state.diagnostic_message)

    def _fail(self, message: str) -> None:
        self._host.show_message(f"无法打开源文件：{message}", error=True)
        self._finish()

    def _finish(self) -> None:
        if self.busy:
            self._busy = False
            self.changed.emit()
