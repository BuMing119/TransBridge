# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One script launch, including its task ownership, edits and window subscription."""

from transbridge.application.workbench_api import WorkbenchSession
from transbridge.infra.workbench_ipc.availability import Availability
from transbridge.ui.workbench.external_control.edit_flow import EditFlow

from .workbench_navigation import navigation_idle
from .workbench_target import WorkbenchTarget


class WorkbenchConnection:
    def __init__(self, port, host, *, save_failed, notify, revoke, window_id=None):
        self._port = port
        self._edits = EditFlow(port.ctx, port.state, host, save_failed=save_failed)
        target = WorkbenchTarget(port, self._edits, self._retire_visit, navigation_idle=lambda: navigation_idle(host))
        tasks = getattr(port.ctx, "mod_tasks", None)
        if tasks is not None:
            from .workbench_tasks import WorkbenchTasks

            tasks = WorkbenchTasks(tasks, target, host)
        self._tasks = tasks
        self._notify = notify
        self._window_id = window_id
        self.slot = Availability() if window_id is not None else None
        self._session = WorkbenchSession(
            port.grant, port, self._edits, notify, tasks=tasks, on_use=self.slot.used if self.slot else None
        )
        self._detach = port.state.observe_window(target.changed, revoke)
        self._transport = None

    def start(self, worker, factory):
        session = self._session
        if factory is None:
            from transbridge.infra.workbench_ipc.listener import Listener

            if self.slot is None:
                self._transport = Listener(session, self._notify)
            else:
                self._transport = Listener(session, self._notify, owner=self._window_id, availability=self.slot)
            return worker.submit(self._transport.start)
        self._transport = factory(session.grant.id, session.handle, session.connected, session.disconnected)
        self._transport.start()
        return None

    def park(self, worker):
        if self.slot is None or not self.slot.park():
            return False
        worker.submit(self._transport.suspend)
        return True

    def wake(self, worker):
        self._session.grant.check()
        if self.slot.parked:
            self.slot.wake()
            return self._session.grant, worker.submit(self._transport.start)
        return self._session.grant, None

    def _retire_visit(self, owner_id, binding):
        self._port.disown_results()
        self._edits.revoke(owner_id)
        if self._tasks is not None:
            self._tasks.retire(owner_id, binding)

    def close(self, worker, *, synchronous):
        self._session.close()
        self._detach()
        grant = self._port.grant
        self._retire_visit(grant.owner_id, grant.binding)
        if self._tasks is not None:
            self._tasks.revoke()
        self._edits.close()
        self._edits.deleteLater()
        if self._transport is not None:
            if synchronous:
                self._transport.close()
            else:
                worker.submit(self._transport.close)
