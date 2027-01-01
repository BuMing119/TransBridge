# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Offline original archive -> desktop mapping -> three persisted translation variants."""

from pathlib import Path
from zipfile import ZipFile

import pytest

from tests.application.projects import test_nexus_source_update as project
from tests.ui.nexus import test_source_flow as desktop
from transbridge.application.io import Stage
from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, Selection
from transbridge.application.projects.nexus_binding import project_nexus_binding
from transbridge.persistence.project_store.source_updates import ProjectSourceRevisionStore

services = project.services
tracked = project.tracked
flow = desktop.flow


@pytest.mark.parametrize("replace_second", [False, True])
def test_desktop_migrates_all_tracked_plugins_or_rejects_replaced_input(flow, services, tracked, replace_second):
    request, database, ref, paths, evidence = tracked
    store = ProjectSourceRevisionStore(services.projects)
    before = store.read(ref)
    host = flow.host
    host.runtime_context = request
    host.context.active_project_id = ref.identity.value
    host.context.active_version_identity = (
        ref.identity.value,
        services.project_lifecycle.active.formal_variant_ref.identity.value,
    )
    host.context.nexus_binding = project_nexus_binding(before.project)
    host.app_runtime.use_cases.resolve = lambda _: services.project_source_updates
    with ZipFile(flow.archive, "w") as archive:
        for _, name in paths:
            archive.write(name, f"Data/{Path(name).name}")
    version = FileVersion(evidence.file_id, evidence.version_id, evidence.version)
    page = ModPage(evidence.page_id, evidence.mod_id, "原版")
    dialog = flow.start(Selection(page, ModFile(evidence.mod_id, evidence.file_id, "主文件"), (version,), version))
    desktop._prepare(flow, dialog)
    assert dialog.preview is not None, dialog.feedback.text()
    assert dialog.preview.variant_count == 3 and dialog.preview.nexus_adaptation == evidence
    assert store.read(ref) == before
    chosen = tuple(dialog.pairs.paths().values())
    if replace_second:
        Path(chosen[1]).write_bytes(b"replaced after preview")
    dialog.primary.click()
    after = store.read(ref)
    if replace_second:
        assert after == before and not any(event[0] == "migrated" for event in flow.events)
        assert dialog.feedback.text()
        return
    assert project._versions(after.project) == [evidence.version_id, evidence.version_id]
    assert len(after.variants) == 3
    for variant in after.variants:
        assert len(variant.entries) == 4
        assert sum(entry.stage == Stage.QUESTIONABLE and entry.translation == "译文" for entry in variant.entries) == 1
    targets = services.project_source_updates.list_sources(database, request).value
    assert tuple(target.location for target in targets) == chosen
    assert all(Path(path).is_file() for path in chosen)
