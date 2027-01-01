# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Window-local scope snapshots. Background tasks never read the active Qt project."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

from PyQt6.QtCore import QObject, pyqtSignal

from transbridge.application.nexus.release_plan import ReleasePlan, ReleaseScope
from transbridge.application.projects.nexus_binding import NexusProjectBinding
from transbridge.application.tasks import OwnerRef
from transbridge.bootstrap.nexus_services import NexusServices

from .display_names import profile_labels, source_labels
from .jobs import NexusJobs


@dataclass(frozen=True, slots=True)
class _ProjectState:
    project_id: str | None
    variant_id: str | None
    revision: int | None
    variant_revision: int | None
    dirty: bool
    binding: NexusProjectBinding | None
    generation: int
    unavailable: bool


class NexusSession(QObject):
    project_changed = pyqtSignal()

    def __init__(self, runtime, context, request, parent: QObject) -> None:
        super().__init__(parent)
        self._services = NexusServices(
            runtime.use_cases, writes_enabled=runtime.settings.get("nexus_writes_enabled", True) is True
        )
        self.config = self._services.config
        self.projects = self._services.projects
        self.journal = self._services.journal
        self.drafts = self._services.drafts
        self._context = context
        self._request = request
        self._window_id = uuid4().hex
        self._state = self._identity()
        self._closed = False
        self._profiles: dict[str, str] = {}
        self._names_request = 0
        self.jobs = NexusJobs(self, runtime.tasks, self._owner, lambda: self.config.generation)
        for signal in (
            context.project_changed,
            context.project_installed,
            context.variant_changed,
            context.nexus_binding_changed,
            context.project_editability_changed,
            context.dirty_changed,
        ):
            signal.connect(self._capture)

    def _identity(self) -> _ProjectState:
        context = self._context
        return _ProjectState(
            context.active_project_id,
            context.active_variant_id,
            context.project_revision,
            context.variant_revision,
            context.dirty,
            context.nexus_binding,
            context.project_open_generation,
            context.project_opening or context.project_view_failed,
        )

    def _capture(self) -> None:
        state = self._identity()
        if self._closed or state == self._state:
            return
        changed = self._state.project_id != state.project_id or self._state.variant_id != state.variant_id
        self._state = state
        if changed:
            self._names_request += 1
            self._profiles.clear()
            self.project_changed.emit()

    def _owner(self) -> OwnerRef:
        scope = self.scope()
        return OwnerRef(
            self._request.owner_id,
            "gui.nexus",
            project_id=scope.project_id,
            variant_id=scope.translation_version,
            session_id=f"{self._window_id}.{scope.generation}",
            permissions=self._request.permissions,
        )

    def scope(self) -> ReleaseScope:
        self._capture()
        state = self._state
        return ReleaseScope(
            generation=self.config.generation,
            project_id=state.project_id,
            project_revision=state.revision,
            translation_version=state.variant_id,
            variant_revision=state.variant_revision,
            adapted_versions=tuple(
                (item.source_id, item.version_id)
                for track in (state.binding.tracks if state.binding else ())
                for item in track.evidence
            ),
        )

    def targets(self) -> tuple:
        binding = self._context.nexus_binding
        return binding.targets if binding else ()

    def source_name(self, source_id: str) -> str:
        return source_labels(self._context.project_sources).get(source_id, "")

    def scheme_name(self, scheme_id: str) -> str:
        return self._profiles.get(scheme_id, "")

    def load_profile_names(self, refresh, failed) -> None:
        """Only published names are relevant. Ignore replies from a previous project or visit."""
        self._names_request += 1
        request = self._names_request
        project_id = self._context.active_project_id
        factory = self._context.terminology_profile_service_factory
        if not project_id or not factory:
            return

        def loaded(names):
            if request == self._names_request and self._profiles != names:
                self._profiles = names
                refresh()

        def unavailable(message):
            if request == self._names_request:
                self._profiles.clear()
                refresh()
                failed(f"未能读取译名方案名称。{message}")

        self.jobs.submit("读取译名方案", lambda *_: profile_labels(factory, project_id), loaded, unavailable)

    def catalog(self):
        return self._services.catalog(self.jobs.generation())

    def checks(self):
        return self._services.checks(self.jobs.generation())

    def downloader(self):
        return self._services.downloader(self.jobs.generation())

    def service(self):
        scope = self.scope()
        original = self._state

        def is_current(plan: ReleasePlan) -> bool:
            if self._closed or self._state is not original or not self.config.is_current(scope.generation):
                return False
            selected = plan.scope
            if selected.generation != scope.generation or self.config.account != plan.account:
                return False
            if selected.project_id is None:
                return True
            if (
                scope.project_id != selected.project_id
                or scope.translation_version != selected.translation_version
                or scope.project_revision != selected.project_revision
                or scope.variant_revision != selected.variant_revision
                or original.dirty
                or original.unavailable
            ):
                return False
            return self._services.matches_export(selected) and self._state is original and not self._closed

        return self._services.releases(scope.generation, is_current)

    def close(self) -> None:
        self._closed = True
        self.jobs.close()
