"""Verify service settings and offscreen task scopes on a paged desktop via the SDK."""

import pytest

from tests.contracts.config.test_unified_repository import _repository
from tests.integration.gui.test_project_paged_workbench import _wait_until
from tests.integration.workbench_api.desktop import desktop
from tests.integration.workbench_api.test_workbench_scripts import run_script
from transbridge import sdk as tb
from transbridge.config.llm import LLMConfig

pytestmark = pytest.mark.integration


def test_preview_tracks_frozen_selections_filters_and_shared_defaults_after_reconnect(tmp_path, monkeypatch):
    repo = _repository(tmp_path)
    load = LLMConfig.load_from_file
    monkeypatch.setattr(LLMConfig, "load_from_file", lambda: load(repository=repo, environment={}))
    monkeypatch.setattr("transbridge.config.llm.get_data_dir", lambda: str(tmp_path))
    with desktop(tmp_path, monkeypatch) as (app, host, table, bridge, loopback):
        table.select_rows((0, 250, 599))
        launch = bridge.start()
        table.clearSelection()
        host.context.set_filter(search_orig="Original 5")
        _wait_until(
            app, lambda: table.rowCount() == 100 and host.workbench.preview.workbench_surface.paging.query_ready
        )

        def action(client, name, **params):
            task = client.ops.tasks.start(f"translation.{name}", params, operation_id=tb.new_operation_id())
            done = task.wait()
            assert done.status == "completed", done
            return done.result

        def queries():
            with loopback.connect(launch) as client:
                assert action(client, "preview", scope="launch").matched == 3
                assert action(client, "preview", scope="selection").matched == 0
                assert action(client, "preview", scope="filtered").matched == 100
                assert action(client, "preview", scope="source").matched == 600
                with client.data.entries.scan(scope="launch", fields=("original",)) as rows:
                    refs = [row.ref for row in rows if row.original == "Original 599"]
                assert action(client, "preview", refs=refs).matched == 1
                action(client, "set_scope", stages=[1])
                action(client, "set_config", temperature=0.56)

            with loopback.connect(launch) as client:
                assert action(client, "config").temperature == 0.56
                assert action(client, "preview").matched == 0
                assert action(client, "preview", stages=[0]).matched == 600
                with pytest.raises(tb.WorkbenchError, match="SCOPE_DENIED"):
                    action(client, "preview", refs=refs)

        run_script(app, queries)
        assert host.context.translation_scope["stages"] == [1]
        assert not host.context.dirty and table.rowCount() == 100
