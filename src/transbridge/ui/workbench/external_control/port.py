# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Qt side of the window API. Only frozen values and readers leave the GUI thread."""

import logging
from time import sleep

from transbridge.application.workbench_api.read_wait import read_when_ready
from transbridge.application.workbench_api.scopes import Grant
from transbridge.sdk.protocol import WorkbenchError

from .entry_reader import freeze_reader
from .references import freeze_references


def _check_view(actual, expected):
    if expected is not None and actual != expected:
        raise WorkbenchError("VIEW_CHANGED", "工作台视图已改变。")


def _knowledge_path(project):
    from transbridge.ui.coordinators.agent_workspace import project_knowledge_path

    try:
        return project_knowledge_path(project)
    except (ValueError, OSError) as exc:
        logging.getLogger(__name__).warning("Cannot verify workbench knowledge directory (%s)", type(exc).__name__)
        return None


class WindowPort:
    def __init__(self, grant: Grant, *, ctx, state, navigation, results, dispatch):
        self.grant = grant
        self.ctx = ctx
        self.state = state
        self.navigation = navigation
        self.results = results
        self.dispatch = dispatch

    def _call(self, callback, check):
        def guarded():
            self.grant.verify(self.state.binding())
            return callback()

        return self.dispatch.call(guarded, check)

    def verify(self, check, *, revision=None, view=None):
        def verify():
            if revision is not None and self.state.revision() != revision:
                raise WorkbenchError("READ_STALE", "工作副本已变化。")
            if view is not None:
                _check_view(self.state.view_revision(), view)

        self._call(verify, check)

    def observe(self, check):
        def collect():
            state = self.state
            return {
                "content": state.revision(),
                "view": state.view_revision(),
                "editing": state.editing(),
                "ready": state.ready(),
                "dirty": self.ctx.dirty,
                "editable": state.editable(),
            }

        return self._call(collect, check)

    def snapshot(self, check, *, expected_view=None):
        def capture():
            state = self.state
            _check_view(state.view_revision(), expected_view)
            data = (
                state.snapshot() if expected_view is None else {"view_revision": expected_view, "ready": state.ready()}
            )
            ready = data["ready"]
            data.update(
                count=len(state.freeze_filtered()) if ready or self.ctx.active_slot is None else None,
                selected_count=len(state.freeze_selection()) if ready or self.ctx.active_slot is None else None,
                focus=state.focus() if ready else None,
                partial=False,
                scope="source",
            )
            return data

        # Resolve the optional folder on the connection worker before sampling
        # the live view. A transition during lookup fails the epoch check in _call.
        with_knowledge = expected_view is None and self.grant.window_bound
        knowledge = _knowledge_path(self.grant.binding.project_id) if with_knowledge else None
        data = self._call(capture, check)
        if expected_view is not None:
            self.verify(check, view=expected_view)
        elif with_knowledge:
            data["knowledge_dir"] = knowledge
        return data

    def keys(self, scope, check, *, expected_view=None, wait_for_query=False):
        intent = None

        def capture():
            nonlocal intent
            _check_view(self.state.view_revision(), expected_view)
            if scope == "launch":
                return self.grant.launch
            if wait_for_query:
                # Model publication may change the view revision. A different
                # selection, filter or sort must invalidate the in-flight read.
                current = self.state.intent_revision()
                _check_view(current, intent)
                intent = current
            if scope == "selection":
                return self.state.freeze_selection()
            return self.state.freeze_filtered()

        if wait_for_query:
            return read_when_ready(lambda: self._call(capture, check), check)
        return self._call(capture, check)

    def revision(self, check):
        return self._call(self.state.revision, check)

    def reader(self, check):
        return self._call(lambda: freeze_reader(self.ctx), check)

    def editing(self, check):
        return self._call(self.state.editing, check)

    def references(self, check):
        return self._call(lambda: freeze_references(self.ctx, freeze_reader(self.ctx), check=check), check)

    def disown_results(self):
        """Release only this launch's rights on the shared window, on the Qt thread."""
        self.results.disown(owner=self.grant.id)

    def change_view(self, method, params, keys, check, *, read_revision=None):
        owner = self.grant.id

        def verify_view():
            if read_revision is not None and self.state.revision() != read_revision:
                raise WorkbenchError("READ_STALE", "工作副本已变化，未展示原分析结果。")
            _check_view(self.state.view_revision(), params["expected_view"])
            self.navigation.check_idle()

        def start():
            verify_view()
            if method == "workbench.show_results":
                return self.results.show(keys, title=params["title"], owner=owner), None
            if method == "workbench.restore_view":
                return self.results.restore(owner=owner), None
            self.results.before_navigation(owner=owner)
            if method == "workbench.filter":
                request = self.navigation.filter(**{k: v for k, v in params.items() if k != "expected_view"})
                return request, None
            if method == "workbench.select":
                self.navigation.select(keys, mode=params["mode"])
            elif method == "workbench.focus":
                self.navigation.focus(keys[0], select=params["select"])
            else:
                raise WorkbenchError("UNKNOWN_METHOD")
            self.results.adopt(owner=owner)
            return None, self.state.view_revision()

        def finish():
            if not pending.ready():
                return None
            if method == "workbench.filter":
                self.results.adopt(owner=owner)
            return self.state.view_revision()

        # Only the read-only admission check can be repeated. The issuing
        # callback rechecks the same view on Qt and is dispatched exactly once.
        read_when_ready(lambda: self._call(verify_view, check), check)
        pending, revision = self._call(start, check)
        try:
            while revision is None:
                revision = self._call(finish, check)
                if revision is None:
                    sleep(0.015)
            return revision
        finally:
            if revision is None and method in ("workbench.show_results", "workbench.restore_view"):
                pending.cancel()
