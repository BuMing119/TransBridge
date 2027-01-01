# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Recover a materialized workbench after a committed version change."""

import logging

logger = logging.getLogger(__name__)


class LegacySourceRestore:
    def __init__(self, host, install, on_restored):
        self.host = host
        self.view = host.context
        self.projection = host.app_runtime.use_cases.resolve("project_projection")
        self.install = install
        self.on_restored = on_restored

    def start(self, *, current, recover):
        self.current = current
        self.recover = recover
        self.generation = getattr(self.view, "project_open_generation", None)
        expected = self.projection.snapshot()
        if expected is None or self.view.dirty:
            self._fail()
            return
        if not self._read(expected, retry=True) and not getattr(self.view, "project_opening", False):
            # The foreground runner already explained why the read could not start.
            self.view.project_view_failed = True

    def _clear_old_sources(self):
        # A worker that cannot start may report its failure synchronously.
        for key in tuple(self.view.slots):
            self.view.remove_slot(key)

    def _read(self, expected, *, retry):
        return self.host.start_foreground_task(
            lambda: self.host.current_project_opener.prepare_active(self.host.runtime_context),
            message="正在加载当前版本的来源…",
            before_start=self._clear_old_sources if retry else None,
            on_result=lambda result: self._finish(expected, result, retry),
            on_error=lambda error: self._finish(expected, None, retry, error),
        )

    def _finish(self, expected, prepared, retry, error=None):
        if (
            self is not self.current()
            or getattr(self.host, "close_pending", False)
            or getattr(self.view, "project_opening", False)
            or (self.view.slots and not self.view.project_view_failed)
        ):
            logger.info("Ignoring a superseded source restoration")
            return
        current = self.projection.snapshot()
        if current is None or self.view.dirty or current.dirty:
            self._fail()
            return
        if (
            current is expected
            and getattr(self.view, "project_open_generation", None) == self.generation
            and prepared is not None
            and prepared.is_success
            and prepared.value is not None
        ):
            value = prepared.value
            if value.recovery is not None:
                self.view.project_view_failed = True
                self.recover(value.recovery)
                return
            error = self.install(value.sources, value.hydrations)
            if error is None:
                self.view.project_view_failed = False
                if self.on_restored is not None:
                    self.on_restored()
                return
        logger.warning("Source restoration failed or expired: %s", error or getattr(prepared, "diagnostics", ()))
        if retry:
            self.generation = getattr(self.view, "project_open_generation", None)
            if self._read(current, retry=False):
                return
        self._fail()

    def _fail(self):
        self.view.project_view_failed = True
        self.host.show_message("无法显示当前版本的来源，请重新打开工程。")
