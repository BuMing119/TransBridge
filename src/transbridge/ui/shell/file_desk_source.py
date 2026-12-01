# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Open a file in its saved translation context, or provision one from the file."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from transbridge.application.io.publish.filesystem import OsPublishFilesystem
from transbridge.application.projects.recent_catalog import ProjectCatalogEntry
from transbridge.ui.coordinators.guided_project_coordinator import GuidedDraftPhase, GuidedProjectCoordinator
from transbridge.ui.coordinators.project_creation_operation import ProjectCreationOperation
from transbridge.ui.workbench.file_source_formats import FILE_FILTER_HINTS, FILE_SOURCE_FILTER


@dataclass(frozen=True)
class _FileDestination:
    matches: tuple[ProjectCatalogEntry, ...]
    new_name: str
    fingerprint: str | None


def _find_destination(catalog, path: Path) -> _FileDestination:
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
            if fingerprint == source.fingerprint:
                matches.append(entry)
                break
    return _FileDestination(tuple(matches), name, fingerprint)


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

        def located(destination):
            if host.close_pending or host.context.active_version_identity != identity:
                self._finish()
                return
            self._open_destination(destination, selected, format_hint)

        if not host.start_foreground_task(
            lambda: _find_destination(host.context.project_catalog, selected),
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

        active = next((item for item in destination.matches if item.project_id == host.context.active_project_id), None)
        if active is not None:
            self._select_source(path, destination.fingerprint)
            return
        if destination.matches:
            match = destination.matches[0]
            if len(destination.matches) > 1:
                candidates = {entry.name: entry for entry in destination.matches}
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
                match.path,
                on_finished=lambda success: (
                    self._select_source(path, destination.fingerprint) if success else self._finish()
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

    def _select_source(self, path: Path, fingerprint: str | None) -> None:
        context = self._host.context
        for key, slot in context.slots.items():
            if (
                slot.reference_path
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
