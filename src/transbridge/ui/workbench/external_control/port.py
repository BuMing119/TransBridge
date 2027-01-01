# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Qt side of the window API. Only frozen values and readers leave the GUI thread."""

from time import sleep

from transbridge.application.workbench_api.scopes import Grant
from transbridge.sdk.protocol import WorkbenchError

from .entry_reader import freeze_reader
from .references import freeze_references


def _check_view(actual, expected):
    if expected is not None and actual != expected:
        raise WorkbenchError("VIEW_CHANGED", "视图已经改变，请重新查询工作台状态。")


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
                raise WorkbenchError("READ_STALE", "工作副本已变化，请重新读取。")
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

    def snapshot(self, allowed, check, *, expected_view=None):
        def capture():
            state = self.state
            _check_view(state.view_revision(), expected_view)
            data = (
                state.snapshot() if expected_view is None else {"view_revision": expected_view, "ready": state.ready()}
            )
            if not data["ready"]:
                return data, None, None, None
            selected = state.freeze_selection()
            if allowed is None or len(allowed) <= 200:
                filtered = state.filtered_count(allowed)
            else:
                filtered = state.freeze_filtered()
            return data, selected, filtered, state.focus()

        data, selected, filtered, focus = self._call(capture, check)
        if selected is None:
            data.update(count=None, selected_count=None)
        else:
            data["selected_count"] = len(selected) if allowed is None else sum(key in allowed for key in selected)
            data["count"] = filtered if isinstance(filtered, int) else sum(key in allowed for key in filtered)
        data["partial"] = allowed is not None
        data["scope"] = self.grant.scope
        data["focus"] = focus if allowed is None or focus in allowed else None
        if expected_view is not None:
            self.verify(check, view=expected_view)
        return data

    def keys(self, scope, check, *, expected_view=None):
        def capture():
            _check_view(self.state.view_revision(), expected_view)
            if scope == "launch":
                return self.grant.launch
            if scope == "selection":
                return self.state.freeze_selection()
            return self.state.freeze_filtered()

        return self._call(capture, check)

    def revision(self, check):
        return self._call(self.state.revision, check)

    def reader(self, check):
        return self._call(lambda: freeze_reader(self.ctx), check)

    def editing(self, check):
        return self._call(self.state.editing, check)

    def references(self, check):
        return self._call(lambda: freeze_references(self.ctx, freeze_reader(self.ctx), check=check), check)

    def change_view(self, method, params, keys, check, *, read_revision=None):
        def start():
            if read_revision is not None and self.state.revision() != read_revision:
                raise WorkbenchError("READ_STALE", "工作副本已变化，请重新分析后再展示。")
            _check_view(self.state.view_revision(), params["expected_view"])
            self.results.before_navigation()
            if method == "workbench.filter":
                request = self.navigation.filter(**{k: v for k, v in params.items() if k != "expected_view"})
                return request, None
            if method == "workbench.select":
                self.navigation.select(keys, mode=params["mode"])
            elif method == "workbench.focus":
                self.navigation.focus(keys[0], select=params["select"])
            elif method == "workbench.show_results":
                return self.results.show(keys, title=params["title"]), None
            elif method == "workbench.restore_view":
                return self.results.restore(), None
            else:
                raise WorkbenchError("UNKNOWN_METHOD")
            self.results.adopt()
            return None, self.state.view_revision()

        def finish():
            if not pending.ready():
                return None
            if method == "workbench.filter":
                self.results.adopt()
            return self.state.view_revision()

        pending, revision = self._call(start, check)
        while revision is None:
            revision = self._call(finish, check)
            if revision is None:
                sleep(0.015)
        return revision
