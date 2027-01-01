# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Route explicit desktop actions without starting Nexus on application startup."""

from __future__ import annotations

from functools import cached_property
from typing import TYPE_CHECKING

from PyQt6.QtCore import QObject, QSignalBlocker, Qt, pyqtSignal

from transbridge.application.nexus.contracts import NexusError, Selection
from transbridge.ui.windowing import show_and_activate

if TYPE_CHECKING:
    from transbridge.application.nexus.fomod import FomodSummary


class NexusCoordinator(QObject):
    _account_changed = pyqtSignal()

    def __init__(self, window, widget) -> None:
        super().__init__(window)
        self._window = window
        self._widget = widget
        self._unsubscribe = None
        self._pages = {}
        self._binding = None
        self._closed = False
        self._account_changed.connect(self._reset)
        widget.page_changed.connect(self._show)

    @cached_property
    def _session(self):
        from transbridge.ui.nexus.session import NexusSession

        session = NexusSession(self._window.app_runtime, self._window.context, self._window.runtime_context, self)
        self._unsubscribe = session.config.subscribe(self._account_changed.emit)
        session.project_changed.connect(self._project_changed)
        return session

    def _project_changed(self) -> None:
        if "release" in self._pages:
            self._pages["release"].refresh()
        if "mods" in self._pages:
            self._pages["mods"].reset()

    def _reset(self) -> None:
        if self._closed:
            return
        if self._binding is not None:
            self._binding.reject()
        for page in self._pages.values():
            page.reset()
        if self._widget.isVisible():
            self._show(self._widget.current_page)

    def _page(self, key):
        if key not in self._pages:
            page = self._build_page(key)
            self._pages[key] = page
            self._widget.set_page(key, page)
        return self._pages[key]

    def _build_page(self, key):
        session = self._session
        if key == "mods":
            from transbridge.ui.nexus.my_mods import MyModsPage

            return MyModsPage(
                self._widget,
                jobs=session.jobs,
                catalog=session.catalog,
                account=lambda: session.config.account,
                has_project=lambda: bool(self._window.context.active_project_id),
                on_bind=self.bind_project,
                on_release=self._choose_target,
                on_settings=self._window.tool_windows.show_nexus_settings,
                on_update=self.update_source,
                on_package=self.package,
                on_open_release=self._choose_archive,
            )
        if key == "history":
            from transbridge.ui.nexus.history import HistoryPage

            return HistoryPage(
                self._widget,
                jobs=session.jobs,
                config=session.config,
                journal=session.journal,
                service=session.service,
                on_settings=self._window.tool_windows.show_nexus_settings,
                on_open_release=self._open_release,
            )
        if key == "translations":
            from transbridge.ui.nexus.translations import TranslationsPage

            return TranslationsPage(
                self._widget,
                jobs=session.jobs,
                checks=session.checks,
                catalog=session.catalog,
                account=lambda: session.config.account,
                on_open=self._open_project,
                on_update=self._update_row,
                on_release=lambda project_id: self._open_project(project_id, after=self._open_release),
                on_browse=self._browse,
                on_settings=self._window.tool_windows.show_nexus_settings,
                notify=self._window.show_message,
            )
        if key == "release":
            from transbridge.ui.nexus.release_dialog import ReleasePage

            return ReleasePage(
                self._widget,
                jobs=session.jobs,
                catalog=session.catalog,
                config=session.config,
                service=session.service,
                scope=self.scope,
                targets=session.targets,
                on_history=self.show_history,
                on_result=lambda run_id: self.show_history(run_id=run_id),
                on_browse=self._browse,
                on_package=self.package,
                on_settings=self._window.tool_windows.show_nexus_settings,
                project_name=lambda: self._window.context.project_name or "",
                variant_name=lambda: self._window.context.active_variant or "",
                source_name=session.source_name,
                scheme_name=session.scheme_name,
                drafts=session.drafts,
                journal=session.journal,
            )
        raise ValueError(f"Unknown Nexus page {key!r}")

    def _show(self, key: str) -> None:
        if not self._closed:
            page = self._page(key)
            page.refresh()
            if key == "release":
                self._session.load_profile_names(page.refresh, self._window.show_message)

    def _show_filtered(self, key: str, **filters) -> None:
        # A targeted action supplies its own refresh. Avoid reading every local
        # project or publication on the way to a single result.
        with QSignalBlocker(self._widget):
            self._window.show_nexus(key)
        self._page(key).refresh(**filters)

    def _browse(self) -> None:
        self._window.show_nexus("mods")

    def _open_release(self) -> None:
        self._window.show_nexus("release")

    def _choose_archive(self) -> None:
        self._open_release()
        self._page("release").choose_archive()

    def _choose_target(self, selection: Selection) -> None:
        self._open_release()
        self._page("release").select(selection)

    def scope(self):
        return self._session.scope()

    def show_history(self, *, run_id: str = "") -> None:
        self._show_filtered("history", run_id=run_id)

    def open_archive(
        self, path, scope=None, *, expected_sha256: str | None = None, fomod: FomodSummary | None = None
    ) -> None:
        self._open_release()
        self._page("release").set_archive(path, scope, expected_sha256=expected_sha256, fomod=fomod)

    def package(self, receipt=None) -> None:
        from transbridge.ui.nexus.package_dialog import PackageDialog

        session = self._session
        dialog = PackageDialog(
            self._window,
            jobs=session.jobs,
            preferences=session.config.preferences,
            scope=self.scope,
            on_release=self.open_archive,
            receipt=receipt,
            evidence=session.projects.nexus_source_evidence,
        )
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        show_and_activate(dialog, deferred=True)

    def bind_project(self, selection: Selection | None = None) -> None:
        from transbridge.ui.nexus.binding_dialog import BindingDialog

        if not self._window.context.active_project_id:
            self._window.show_message("请先打开要关联的工程。已有汉化包？可以直接去发布中心。")
            return
        session = self._session
        generation = session.config.generation
        if self._binding is not None:
            self._binding.reject()
        self._binding = BindingDialog(
            self._window,
            context=self._window.context,
            selection=selection,
            account=session.config.account,
            jobs=session.jobs,
            catalog=session.catalog,
            on_browse=self._browse,
            on_settings=self._window.tool_windows.show_nexus_settings,
            is_current=lambda: session.config.generation == generation,
        )
        self._binding.finished.connect(self._forget_dialog)
        show_and_activate(self._binding, deferred=True)

    def _forget_dialog(self) -> None:
        self._binding = None

    def check_project(self) -> None:
        project_id = self._window.context.active_project_id
        if project_id:
            self._show_filtered("translations", project_id=project_id, refresh=self._session.config.account is not None)
        else:
            self._window.show_nexus("translations")
            self._window.show_message("请选择需要检查的工程。")

    def _open_project(self, project_id: str, *, after=None) -> None:
        if self._window.context.active_project_id == project_id:
            self._window.show_workbench()
            if after is not None:
                after()
            return
        projects = self._session.projects

        def locate(_cancelled, _progress):
            for entry in projects.list_projects().projects:
                if entry.project_id == project_id and entry.available:
                    return entry.path
            raise NexusError("找不到这个工程，请回到开始页查看工程目录。")

        def opened(ok):
            if ok and self._window.context.active_project_id == project_id:
                self._window.show_workbench()
                if after is not None:
                    after()

        self._session.jobs.submit(
            "定位本地工程",
            locate,
            lambda path: self._window.project_coordinator.open_project_path(path, on_finished=opened),
            self._window.show_message,
        )

    def _update_row(self, row) -> None:
        if row.track is not None:
            self._open_project(row.project_id, after=lambda: self.update_source(file_id=row.track.file_id))

    def update_source(self, selection: Selection | None = None, *, file_id: str | None = None) -> None:
        from transbridge.ui.nexus.source_flow import start_source_update

        session = self._session
        start_source_update(
            self._window,
            selection=selection,
            file_id=file_id,
            config=session.config,
            downloader=session.downloader,
            catalog=session.catalog,
            jobs=session.jobs,
            on_migrated=lambda *args: self._page("release").set_migration(*args),
        )

    def close(self) -> None:
        self._closed = True
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
            self._session.close()
