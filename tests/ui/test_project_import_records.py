# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Import records must describe the working copy independently of later saves."""

import pytest

from tests.persistence.v2.test_project_provisioning_xml import _services, _xml
from tests.plugin_fixtures import write_plugin
from tests.ui.test_open_file_workflow import host as host_fixture, project as project_fixture, start, wait
from tests.ui.test_project_export_records import records as records_fixture
from tests.ui.test_workbench_translation_import import _open_import, _source, _until, toolbar as toolbar_fixture
from transbridge.application.contracts import RequestContext
from transbridge.application.projects import ProjectProvisioningRequest, ProjectSourceRequest

project = project_fixture
toolbar = toolbar_fixture
host = host_fixture
records = records_fixture


def test_creation_records_original_and_persisted_translation_without_copying_xml(tmp_path, records):
    source = _xml(tmp_path / "source.xml", "xt", "utf-8")
    services = _services(tmp_path / "data")
    try:
        result = services.gui_project_commands.create_project(
            ProjectProvisioningRequest("译文工程", source=ProjectSourceRequest(str(source))), RequestContext("gui")
        )
        assert result.is_success
        translation = services.project_lifecycle.active.variant.snapshot().entries[0].translation
    finally:
        services.close()
    (entries,) = records("project", "entries")
    assert entries["source"] == str(source)
    (row,) = entries["rows"]
    assert row["original"] == "Hello" and row["translation"] == translation == "你好"
    assert "metadata" not in row


@pytest.mark.parametrize("broken", [True, False])
def test_import_matches_source_and_changed_values(project, toolbar, records, broken):
    _source(project)
    path = write_plugin(project.root / "incoming.esp", [(0x800, "TestNpc", "来自这个文件")])
    if broken:
        path.write_bytes(b"broken")
    _open_import(toolbar, path)
    _until(project.app, lambda: toolbar.progress[-1] == "hidden")
    assert records("project", "import")[0]["sources"] == [str(path)]
    if broken:
        assert records("project", "rejected") and not records("project", "applied")
    else:
        assert records("project", "applied")[0]["count"] == 1
        assert records("project", "entries")[0]["rows"][0]["translation"] == "来自这个文件"
    assert not records("project", "save")


def test_partial_open_lists_only_registered_sources(project, host, records):
    source = write_plugin(project.root / "source.esp", [(0x800, "TestNpc", "English")])
    broken = project.root / "broken.esp"
    broken.write_bytes(b"broken")
    start(project, host, [source, broken])
    wait(project, lambda: not host.opener._running)
    (opened,) = records("project", "source")
    assert opened["registered"] and opened["source"] == str(source)
    assert records("project", "source_error")[0]["source"] == str(broken)
