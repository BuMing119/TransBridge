# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Follow a window while replacing access to each project visit synchronously on Qt."""

from transbridge.application.mod_tasks.types import TaskError
from transbridge.sdk.protocol import WorkbenchError


class WorkbenchTarget:
    """Observe every external change, including between the UI steps of source registration."""

    def __init__(self, port, edits, retire, *, navigation_idle):
        self.port = port
        self.grant = port.grant
        self._edits = edits
        self._expected = self.grant.binding
        self._mutating = False
        self._retire = retire
        self.navigation_idle = navigation_idle

    def changed(self, binding):
        if self._mutating or self.grant.revoked.is_set():
            return
        # A manual change, project reload or version switch replaces the business
        # owner. Keep the listener, even if a failed open restores the old project.
        owner, previous = self.grant.owner_id, self.grant.binding
        self.grant.begin_visit()
        self._expected = binding
        self._retire(owner, previous)
        if not binding.loading:
            self.grant.finish_transition(binding)

    def require_editable(self, keys=None):
        state = self.port.state
        if not state.editable():
            raise TaskError("READ_ONLY", "当前工作台不可编辑。")
        editing = state.editing()
        if editing and (keys is None or not editing.isdisjoint(keys)):
            raise TaskError("ENTRY_EDITING", "目标词条有未完成的编辑。")

    def begin(self):
        self.grant.verify(self.port.state.binding())
        self.require_editable()
        self.grant.begin_transition()
        self.port.disown_results()
        self._edits.release_source(self.grant.owner_id)

    def mutate(self, callback):
        # A registration holds an open view token across worker I/O. Run its cleanup
        # even if the script was cancelled or the user revoked the grant meanwhile.
        if self._mutating:
            return callback()
        self._mutating = True
        try:
            return callback()
        finally:
            self._mutating = False
            self._expected = self.port.state.binding()
            if not self._same_version(self._expected):
                self.changed(self._expected)

    def _same_version(self, binding):
        old = self.grant.binding
        return (binding.window, binding.project_id, binding.variant_id) == (old.window, old.project_id, old.variant_id)

    def finish(self):
        if self.grant.revoked.is_set():
            return
        binding = self.port.state.binding()
        if not binding.available or binding != self._expected or not self._same_version(binding):
            self.changed(binding)
            return
        self.grant.finish_transition(binding)

    def switch(self, key):
        self.grant.verify(self.port.state.binding())
        ctx = self.port.ctx
        slot = ctx.slots.get(key)
        if not self.port.state.registered(slot) or slot.collection is None:
            raise TaskError("SOURCE_NOT_FOUND", "指定来源未在当前工程登记或尚未加载。")
        if key != ctx.active_key:
            try:
                self.port.navigation.check_idle()
            except WorkbenchError as error:
                if error.code == "QUERY_PENDING" and error.retryable:
                    return None
                raise
            if not self.navigation_idle():
                return None
            self.begin()
            try:
                self.mutate(lambda: ctx.activate_slot(key))
            finally:
                self.finish()
        self.grant.check()
        if ctx.active_key != key or ctx.active_slot is not slot:
            raise WorkbenchError("SOURCE_CHANGED", "工作台当前来源与请求的来源不一致。")
        return {"key": key, "source_id": slot.source_id, "label": slot.label, "ready": self.port.state.ready()}
