# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Drop a task response on a real, synthetic Windows named pipe."""

from contextlib import closing
import os
import secrets

import pytest

from tests.contracts.workbench_api.test_task_recovery import Desktop
from tests.integration.workbench_api.test_transport import local_access as local_access
from transbridge import sdk
from transbridge.infra.workbench_ipc.pipe import PipeServer
from transbridge.sdk import _discovery

pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.name != "nt", reason="Windows named pipes")]


@pytest.mark.parametrize("drop", ["tasks.start", "tasks.status"])
@pytest.mark.usefixtures("local_access")
def test_original_session_recovers_one_lost_receipt_on_real_pipe(drop, monkeypatch):
    desktop = Desktop()
    token = secrets.token_bytes(32)
    grant = desktop.grant.id
    monkeypatch.setattr(_discovery, "resolve", lambda launch: {grant: token}[launch])
    pipe = PipeServer(
        grant,
        token,
        lambda payload: desktop.exchange(payload, timeout=1),
        on_connect=desktop.server.connected,
        on_disconnect=desktop.server.disconnected,
    )
    with closing(desktop.server), closing(pipe):
        pipe.start()
        with sdk.connect(grant) as app:
            if drop == "tasks.start":
                desktop.interrupt = "lost"
            job = app.ops.tasks.start("project.create", {"name": "Synthetic"}, operation_id="create")
            if drop == "tasks.status":
                desktop.interrupt = "lost"
            done = job.wait()
            assert done.result.confirmed
            assert desktop.runs == [("create", {"name": "Synthetic"})]
            assert {request["grant_id"] for request in desktop.requests} == {grant}
            assert [request["method"] for request in desktop.requests].count("tasks.start") == 1
