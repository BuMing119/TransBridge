# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Recover a single receipt from the original Qt workbench after a transport failure."""

import pytest

from tests.integration.workbench_api.test_edit_flow import desk as desk_fixture
from tests.integration.workbench_api.test_workbench_scripts import _Channel, _connected_workbench, run_script
from transbridge import sdk
from transbridge.sdk import _discovery, _pipe
from transbridge.sdk.protocol import decode_request, encode_response
from transbridge.ui.coordinators.workbench_dispatch import GuiDispatch
from transbridge.ui.workbench.external_control.commit import WorkbenchCommit

pytestmark = pytest.mark.integration
desk = desk_fixture


@pytest.mark.parametrize("interrupt", ["lost", "timeout", "duplicate", "changed"])
def test_correlated_receipt_only_recovers_its_own_edit_and_undo(tmp_path, monkeypatch, interrupt):
    with _connected_workbench(tmp_path, monkeypatch) as (app, host, table, bridge, transport):
        table.selectRow(0)
        launch = bridge.start()
        requests = []
        lost = set()
        revision = host.context.variant_revision
        dispatch = GuiDispatch(table)
        first, second = host.context.slots
        assert host.context.active_key == first

        def exchange(payload):
            request = decode_request(payload)
            requests.append(request)
            response = transport.handler(payload)
            if request["method"] in lost:
                lost.remove(request["method"])
                if interrupt == "timeout":
                    return encode_response(request["request_id"], error=sdk.WorkbenchError("TIMEOUT"))
                if interrupt == "changed":
                    dispatch.call(lambda: host.context.activate_slot(second), lambda: None)
                raise BrokenPipeError()
            return response

        def reopen(identifier, secret, *, deadline=None):
            assert identifier == launch and secret == b"test"
            transport.on_connect()
            return _Channel(exchange, transport.on_disconnect)

        monkeypatch.setattr(_discovery, "resolve", lambda identifier: {launch: b"test"}[identifier])
        monkeypatch.setattr(_pipe, "connect_pipe", reopen)

        def run():
            with sdk.connect(launch) as client:
                scope = client.context.capture_selection(for_edit=True)
                (row,) = scope.entries()

                def edit(text):
                    change = sdk.TranslationEdit(row.ref, translation=text)
                    return client.ops.translation.apply(scope, [change], operation_id="edit")

                if interrupt == "duplicate":
                    assert edit("first").count == 1
                lost.add("translation.apply")
                if interrupt in {"duplicate", "changed"}:
                    with pytest.raises(sdk.WorkbenchError, match="DISCONNECTED") as error:
                        edit("second")
                    assert error.value.operation_id == "edit"
                    code = "UNCONFIRMED_START" if interrupt == "duplicate" else "TARGET_CHANGED"
                    assert error.value.__cause__.code == code
                    return
                result = edit("staged")
                assert (result.id, result.count, result.status) == ("edit", 1, "staged")
                lost.add("history.undo")
                inverse = client.ops.history.undo(result.id, operation_id="inverse")
                assert (inverse.id, inverse.status, inverse.count) == ("inverse", "staged", 1)
                lost.add("history.status")
                assert client.ops.history.status("inverse").status == "staged"

        run_script(app, run)
        assert not lost
        assert host.context.active_key == (second if interrupt == "changed" else first)
        writes = [item for item in requests if "operation_id" in item]
        assert [item["method"] for item in writes] == {
            "duplicate": ["translation.apply", "translation.apply"],
            "changed": ["translation.apply"],
        }.get(interrupt, ["translation.apply", "history.undo"])
        assert host.context.variant_revision == revision + (1 if interrupt in {"duplicate", "changed"} else 2)
        lookups = [item["params"] for item in requests if "start_request_id" in item["params"]]
        assert lookups == [
            {"id": item["operation_id"], "start_request_id": item["request_id"]}
            for item in (writes[1:] if interrupt == "duplicate" else writes)
        ]


def test_released_source_stops_unpublished_edit_without_expiring_grant(desk, monkeypatch):
    original = WorkbenchCommit.apply
    dispatch = GuiDispatch(desk.window)

    def release_before_commit(*args, **kwargs):
        dispatch.call(lambda: desk.flow.release_source(desk.grant.id), desk.grant.check)
        return original(*args, **kwargs)

    monkeypatch.setattr(WorkbenchCommit, "apply", release_before_commit)
    with pytest.raises(sdk.WorkbenchError, match="TARGET_CHANGED"):
        desk.apply()
    assert desk.record().status == "cancelled"
    assert not desk.ctx.dirty
    assert desk.command("history.status")["status"] == "cancelled"
