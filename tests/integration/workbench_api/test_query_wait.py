"""Exercise worker-side waits with a real paged workbench and an in-memory pipe."""

import pytest

from tests.integration.workbench_api.desktop import desktop
from tests.integration.workbench_api.test_workbench_scripts import _connected_workbench, run_script
from transbridge.sdk import WorkbenchError, new_operation_id
from transbridge.ui.coordinators.workbench_dispatch import GuiDispatch
from transbridge.ui.workbench.external_control.state_reader import StateReader

pytestmark = pytest.mark.integration


def test_snapshot_waits_for_pending_filter_without_blocking_qt(tmp_path, monkeypatch):
    with _connected_workbench(tmp_path, monkeypatch, sample=True) as (app, host, table, bridge, transport):
        launch = bridge.start()
        gui = GuiDispatch(table)
        surface = host.workbench.preview.workbench_surface

        def filter_rows():
            surface.filters_view.search_all.setText("Dwemer")
            assert surface.filters_view.search_timer.isActive()

        def read():
            with transport.connect(launch) as client:
                gui.call(filter_rows, lambda: None)
                state = client.context.snapshot()
                assert state.ready and state.count == 5
                assert client.context.capture_filtered(expected_view=state.view_revision).count == 5

        run_script(app, read)


@pytest.mark.parametrize("takeover", [False, True])
def test_pending_selection_uses_original_intent_or_stops(tmp_path, monkeypatch, takeover):
    with _connected_workbench(tmp_path, monkeypatch, sample=True) as (app, _, table, bridge, transport):
        table.selectRow(0)
        launch = bridge.start()
        freeze = StateReader.freeze_selection
        pending = True

        def refreshing(state):
            nonlocal pending
            if pending:
                pending = False
                if takeover:
                    table.selectRow(6)
                raise WorkbenchError("QUERY_PENDING", retryable=True)
            return freeze(state)

        monkeypatch.setattr(StateReader, "freeze_selection", refreshing)

        def read():
            with transport.connect(launch) as client:
                if takeover:
                    with pytest.raises(WorkbenchError, match="VIEW_CHANGED"):
                        client.context.capture_selection(for_edit=True)
                    return
                capture = client.context.capture_selection(for_edit=True)
                assert [row.original for row in capture.entries()] == ["Dwemer ruins"]

        run_script(app, read)
        assert table.selected_row_spans() == (((6, 6),) if takeover else ((0, 0),))


@pytest.mark.parametrize("retarget", [False, True])
def test_task_waits_for_filtered_scope_before_admission(tmp_path, monkeypatch, retarget):
    with desktop(tmp_path, monkeypatch, sample=True) as (app, host, table, bridge, transport):
        launch = bridge.start()
        gui = GuiDispatch(table)
        surface = host.workbench.preview.workbench_surface
        if retarget:
            freeze = StateReader.freeze_filtered

            def change_filter(state):
                surface.filters_view.search_all.setText("Other")
                return freeze(state)

            monkeypatch.setattr(StateReader, "freeze_filtered", change_filter)

        def read():
            with transport.connect(launch) as client:
                gui.call(lambda: surface.filters_view.search_all.setText("Dwemer"), lambda: None)
                start = client.ops.tasks.start
                if retarget:
                    with pytest.raises(WorkbenchError, match="VIEW_CHANGED"):
                        start("project.statistics", {"scope": "filtered"}, operation_id=new_operation_id())
                    return
                task = start("project.statistics", {"scope": "filtered"}, operation_id=new_operation_id()).wait()
                assert task.status == "completed" and task.result.total == 5

        run_script(app, read)
