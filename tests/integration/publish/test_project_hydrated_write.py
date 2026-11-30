"""Plugin hydration omits blank source fields and publication preserves their physical contents."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from tests.parser.test_original_match_plugin import physical_texts, quest_plugin
from tests.plugin_fixtures import write_plugin
from transbridge.application.contracts import OperationOutcome, RequestContext
from transbridge.application.io.operation_write import (
    HydratedWriteDraft,
    HydratedWritePreflightService,
    HydratedWriteWorkload,
)
from transbridge.application.io.publish import ImmediateCommitGuard
from transbridge.application.projects.provisioning import ProjectSourceRequest
from transbridge.application.projects.write_inputs import bind_plugin_write_input
from transbridge.parser.plugin.plugin_with_context import SSEPluginWithContext
from transbridge.persistence.project_provisioning import TranslationIoProjectSourcePreparer


@pytest.mark.parametrize("record_kind", ["npc", "quest"])
@pytest.mark.parametrize("options", [(), (("skip_empty", False),)])
def test_project_hydration_and_legacy_write_preserve_blank_plugin_fields(tmp_path, record_kind, options):
    texts = ["", " ", "\r\n", "Original"]
    source = tmp_path / "source.esp"
    if record_kind == "quest":
        quest_plugin(source, texts)
    else:
        write_plugin(source, [(0x800 + index, f"Actor{index}", text) for index, text in enumerate(texts)])
    source_bytes = source.read_bytes()
    context = RequestContext("project-hydrated-write", run_id="project-hydrated-write")
    prepared = TranslationIoProjectSourcePreparer().prepare_source(
        ProjectSourceRequest(str(source)), context, role="primary", common_options=options
    )
    hydration = prepared.hydration
    assert hydration is not None
    assert "skip_empty" not in prepared.to_dict()["format_options"]
    (row,) = hydration.entries
    assert row.original == "Original"
    entries = (replace(row, translation="Translated", stage=1),)
    if options:
        # Old projects can have a saved translation on a blank field, including a shared quest locator.
        old_key = replace(row.entry_key, original="" if record_kind == "quest" else None)
        legacy = replace(row, original="", entry_key=old_key, translation="Old blank translation", stage=1)
        entries = (legacy, *entries)
    snapshot = bind_plugin_write_input(
        hydration.source_snapshot, entries, str(source), context, TranslationIoProjectSourcePreparer()
    )
    target = tmp_path / "translated.esp"
    checked = HydratedWritePreflightService().preflight(
        HydratedWriteDraft(snapshot, hydration.format_id, entries, str(target), 1, context)
    )
    assert checked.ready
    result = HydratedWriteWorkload(checked)(
        SimpleNamespace(
            ref=SimpleNamespace(run_id=context.run_id),
            cancellation=None,
            publish_commit_guard=lambda: ImmediateCommitGuard(context.run_id),
        )
    )
    assert result.outcome is OperationOutcome.COMPLETED, result.diagnostics
    assert physical_texts(SSEPluginWithContext.from_file(target)) == ["", " ", "\r\n", "Translated"]
    assert source.read_bytes() == source_bytes
