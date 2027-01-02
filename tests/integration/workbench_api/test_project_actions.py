"""Use the SDK to inspect a two-file paged project and apply off-screen labels."""

import pytest

from tests.integration.workbench_api.desktop import desktop
from tests.integration.workbench_api.test_workbench_scripts import run_script
from transbridge import sdk as tb

pytestmark = pytest.mark.integration


def _call(app, action, **params):
    task = app.ops.tasks.start(action, params, operation_id=tb.new_operation_id()).wait()
    assert task.status == "completed", task
    return task.result


def test_project_directory_and_file_pages_are_bound_to_this_window(tmp_path, monkeypatch):
    with desktop(tmp_path, monkeypatch) as (qt, host, _, bridge, loopback):
        launch = bridge.start()

        def inspect():
            with loopback.connect(launch) as app:
                state = _call(app, "project.state")
                directory = _call(app, "project.list")
                (project,) = directory.projects
                assert project.name == state.project == "Batch project"
                assert project.project_id == state.project_id and project.is_active
                assert state.variant_id == app.context.snapshot().variant_id
                first = _call(app, "project.files", limit=1)
                second = _call(app, "project.files", offset=first.next_offset)
                assert first.total == second.total == 2 and second.next_offset is None
                assert first.files[0] == state.file
                assert first.files[0].is_active and not second.files[0].is_active
                assert [(f.name, f.entry_count) for f in (*first.files, *second.files)] == [
                    ("batch.esp", 600),
                    ("unloaded.esp", 300),
                ]
                assert str(tmp_path) not in str((state, directory, first, second))
                return state.file.key, second.files[0].key

        active, other = run_script(qt, inspect)
        assert active == host.context.active_key and other in host.context.slots
        assert not host.context.dirty


def test_label_batches_preserve_other_memberships_and_frozen_targets(tmp_path, monkeypatch):
    with desktop(tmp_path, monkeypatch) as (qt, host, table, bridge, loopback):
        table.select_rows((0, 250, 599))
        launch = bridge.start()
        table.clearSelection()

        def assign():
            with loopback.connect(launch) as app:
                assert _call(app, "project.statistics", scope="selection").total == 0
                assert _call(app, "project.statistics", scope="launch").total == 3
                label = _call(app, "labels.create", name="Review", color="#abcd22")
                assert _call(app, "labels.assign", label_id=label.label_id, scope="launch").assigned_count == 3
                assert _call(app, "labels.assign", name="Review", scope="launch").assigned_count == 0
                _call(app, "labels.create", name="Bulk")
                assert _call(app, "labels.assign", name="Bulk", scope="source").assigned_count == 600
                return label.label_id

        review_id = run_script(qt, assign)

        def remove():
            with loopback.connect(launch) as app:
                app.ops.workbench.filter(
                    search_query="Original 5",
                    search_field="original",
                    expected_view=app.context.snapshot().view_revision,
                ).wait()
                assert _call(app, "project.statistics").total == 600
                stats = _call(app, "project.statistics", scope="filtered")
                assert stats.total == 100 and stats.label_distribution[review_id] == 1
                assert _call(app, "labels.remove", name="Bulk", scope="filtered").removed_count == 100
                with app.data.entries.scan(scope="filtered", fields=("labels",)) as rows:
                    marked = [row.ref for row in rows if review_id in row.labels]
                assert len(marked) == 1
                assert _call(app, "labels.remove", label_id=review_id, refs=marked).removed_count == 1
                labels = _call(app, "labels.list").labels
                assert {item.name: item.count for item in labels} == {"Review": 2, "Bulk": 500}

        run_script(qt, remove)
        assert host.context.dirty
        assert host.context.workbench_statistics(host.context.collection).labels[review_id] == 2
