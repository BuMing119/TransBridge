# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Wait around a Qt view change, without ever replaying the change itself."""

from PyQt6.QtCore import QTimer
import pytest

from tests.integration.workbench_api.test_workbench_scripts import _connected_workbench, run_script
from transbridge.sdk import WorkbenchError
from transbridge.ui.workbench.external_control.navigation import Navigation
from transbridge.ui.workbench.external_control.port import WindowPort

pytestmark = pytest.mark.integration


def _select(loopback, launch):
    with loopback.connect(launch) as app:
        state = app.context.snapshot()
        with app.data.entries.scan(scope="source") as rows:
            refs = [row.ref for row in rows]
        return app.ops.workbench.select(refs[:2], expected_view=state.view_revision).wait()


@pytest.mark.parametrize("takeover", [False, True])
def test_query_waits_for_current_view_and_preserves_a_later_manual_selection(tmp_path, monkeypatch, takeover):
    with _connected_workbench(tmp_path, monkeypatch, sample=True) as (app, _, table, bridge, loopback):
        launch = bridge.start()
        check_idle = Navigation.check_idle
        pending = True

        def finish():
            nonlocal pending
            if takeover:
                table.selectRow(5)
            pending = False

        def check(nav):
            if pending:
                QTimer.singleShot(0, finish)
                raise WorkbenchError("QUERY_PENDING", retryable=True)
            check_idle(nav)

        monkeypatch.setattr(Navigation, "check_idle", check)
        if takeover:
            with pytest.raises(WorkbenchError, match="VIEW_CHANGED") as error:
                run_script(app, _select, loopback, launch)
            assert "请" not in error.value.message
            assert table.selected_row_spans() == ((5, 5),)
        else:
            receipt = run_script(app, _select, loopback, launch)
            assert receipt.selected_count == 2 and table.selected_row_spans() == ((0, 1),)


@pytest.mark.parametrize("interruption", ["pending-counts", "busy-counts", "after-select"])
def test_only_read_only_counts_can_be_retried_after_selection(tmp_path, monkeypatch, interruption):
    with _connected_workbench(tmp_path, monkeypatch, sample=True) as (app, _, table, bridge, loopback):
        launch = bridge.start()
        select = Navigation.select
        snapshot = WindowPort.snapshot
        changed = []
        sampled = []

        def select_once(nav, keys, **options):
            select(nav, keys, **options)
            changed.append(keys)
            if interruption == "after-select":
                raise WorkbenchError("QUERY_PENDING", retryable=True)

        def counts(port, check, *, expected_view=None):
            if expected_view is not None:
                sampled.append(expected_view)
                if len(sampled) == 1:
                    if interruption == "busy-counts":
                        raise WorkbenchError("BUSY", retryable=True)
                    return {"ready": False}
            return snapshot(port, check, expected_view=expected_view)

        monkeypatch.setattr(Navigation, "select", select_once)
        monkeypatch.setattr(WindowPort, "snapshot", counts)
        if interruption == "after-select":
            with pytest.raises(WorkbenchError, match="QUERY_PENDING"):
                run_script(app, _select, loopback, launch)
            assert not sampled
        else:
            receipt = run_script(app, _select, loopback, launch)
            assert receipt.selected_count == 2 and sampled == [receipt.view_revision] * 2
        assert len(changed) == 1 and table.selected_row_spans() == ((0, 1),)
