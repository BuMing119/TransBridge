"""Use the SDK with a paged Qt workbench and an isolated SQLite dictionary."""

from dataclasses import replace

import pytest

from tests.integration.workbench_api.desktop import desktop
from tests.integration.workbench_api.test_workbench_scripts import _edit, run_script
from transbridge import sdk as tb
from transbridge.application.projects.dictionary_apply import dictionary_library, dictionary_mod_id

pytestmark = pytest.mark.integration


def test_dictionary_tasks_apply_and_save_only_captured_rows(tmp_path, monkeypatch):
    with desktop(tmp_path, monkeypatch) as (app, host, table, bridge, loopback):
        ctx = host.context
        library = dictionary_library(ctx)
        mod = dictionary_mod_id(ctx)
        entries = tuple(ctx.collection)
        library.save(
            (replace(entries[i], translation=f"Value {i}", stage=1) for i in (0, 1, 250, 599)),
            mod,
            main="Shared",
            activate_main=True,
        )
        _edit(table, 0, "Manual")
        table.select_rows((0, 250, 599))
        launch = bridge.start()
        table.clearSelection()

        def apply():
            with loopback.connect(launch) as client:
                tasks = client.ops.tasks
                assert {"dictionary.apply", "dictionary.save"} <= tasks.actions().keys()
                empty = tasks.start("dictionary.apply", {"scope": "selection"}, operation_id="empty")
                assert empty.wait().result.applied == 0
                started = tasks.start("dictionary.apply", {"scope": "launch"}, operation_id="fill")
                return started.wait().result

        result = run_script(app, apply)
        assert (result.applied, result.key_hits, result.text_hits, result.misses) == (2, 2, 0, 0)
        assert not result.warnings
        assert ctx.dirty
        assert [ctx.collection.get(entries[i].identity).translation for i in (0, 1, 250, 599)] == [
            "Manual",
            "",
            "Value 250",
            "Value 599",
        ]

        def save():
            with loopback.connect(launch) as client:
                tasks = client.ops.tasks
                assert tasks.status("fill").result.applied == 2
                with client.data.entries.scan(scope="launch") as rows:
                    refs = [row.ref for row in rows if row.original == entries[599].original]
                assert len(refs) == 1
                params = {"refs": refs}
                assert tasks.start("dictionary.save", params, operation_id="save").wait().result.saved == 1
                assert tasks.start("dictionary.save", params, operation_id="repeat").wait().result.saved == 0
                with pytest.raises(tb.WorkbenchError):
                    tasks.start("dictionary.apply", {"overwrite": True}, operation_id="overwrite").wait()

        run_script(app, save)
        assert list(library.library_entries(library_name="")) == [(entries[599].original, "Value 599", "", mod)]
