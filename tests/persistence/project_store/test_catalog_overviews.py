from datetime import datetime

from tests.persistence.project_store.test_source_extraction import _create_project
from tests.plugin_fixtures import write_plugin
from transbridge.application.io import FormatId, Stage
from transbridge.application.projects.working_copy import ProjectWorkingCopy
from transbridge.persistence.project_store.catalog import ActiveProjectPreference, ProjectCatalog
from transbridge.persistence.project_store.records import WorkspaceProjects
from transbridge.persistence.project_store.repository import ProjectStore
from transbridge.persistence.v2 import OsPersistenceFilesystem


def test_catalog_overview_uses_saved_active_variant_stages_and_skips_removed_rows(tmp_path):
    source = write_plugin(tmp_path / "Actors.esp", [(0x800 + i, f"Npc{i}", f"Hello {i}") for i in range(4)])
    root = tmp_path / "data"
    database, variant = _create_project(root, source, FormatId.PLUGIN_SSE, role="primary")
    store = ProjectStore(database)
    entries = store.read_page(variant)
    working = ProjectWorkingCopy(store, variant)
    working.edit(entries[0].snapshot.entry_key, translation="甲", stage=Stage.CHECKED)
    working.edit(entries[1].snapshot.entry_key, translation="乙", stage=Stage.QUESTIONABLE)
    working.edit(entries[2].snapshot.entry_key, tombstone=True)
    working.save()

    catalog = ProjectCatalog(WorkspaceProjects(root), ActiveProjectPreference(root, OsPersistenceFilesystem()))
    (plain,) = catalog.list_projects().projects
    (row,) = catalog.list_project_overviews().projects
    assert plain.translated is None and plain.total is None
    assert row.source_name == "Actors.esp"
    assert [name for _ns, name in row.sources] == ["Actors.esp"]
    assert row.sources[0][0].startswith("source:plugin.sse:")
    assert (row.translated, row.total) == (1, 3)
    assert (row.proofread, row.questionable) == (1, 1)
    assert abs(datetime.fromisoformat(row.updated_at).timestamp() - database.stat().st_mtime) < 0.00001


def test_catalog_overview_lists_multi_source_entries_in_ordinal_order(tmp_path):
    from transbridge.application.contracts import RequestContext
    from transbridge.application.projects import ProjectSourceRequest
    from transbridge.application.projects.source_extraction import extract_source
    from transbridge.persistence.project_provisioning import TranslationIoProjectSourcePreparer
    from transbridge.persistence.project_store.paths import project_path
    from transbridge.persistence.v2 import ProjectId, VariantId

    first = write_plugin(tmp_path / "First.esm", [(0x800, "Npc0", "One")])
    second = write_plugin(tmp_path / "Second.esp", [(0x801, "Npc1", "Two")])
    root = tmp_path / "multi"
    ctx = RequestContext("storage-test", run_id="multi-overview")
    preparer = TranslationIoProjectSourcePreparer()
    extracted_first = extract_source(
        preparer.prepare_source(
            ProjectSourceRequest(str(first), format_hint=FormatId.PLUGIN_SSE), ctx, role="primary", common_options=()
        )
    )
    extracted_second = extract_source(
        preparer.prepare_source(
            ProjectSourceRequest(str(second), format_hint=FormatId.PLUGIN_SSE), ctx, role="primary", common_options=()
        )
    )
    project = ProjectId("multi-source")
    database = project_path(root, project)
    ProjectStore(database).create(project, "Multi", VariantId("main"), "Main", (extracted_first, extracted_second))

    catalog = ProjectCatalog(WorkspaceProjects(root), ActiveProjectPreference(root, OsPersistenceFilesystem()))
    (row,) = catalog.list_project_overviews().projects
    assert row.source_name == "First.esm 等 2 个文件"
    assert row.sources == (
        (extracted_first.info.namespace.value, "First.esm"),
        (extracted_second.info.namespace.value, "Second.esp"),
    )
