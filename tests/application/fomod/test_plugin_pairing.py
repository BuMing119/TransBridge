# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Archive roles, plugin pairing and validation of the one-shot handoff."""

from dataclasses import replace
import json
from pathlib import Path
import zipfile

import pytest

from tests.plugin_fixtures import write_plugin
from transbridge.application.fomod import (
    FomodManifest,
    FomodRunSpec,
    FomodStageId,
    FomodTaskDraft,
    FomodTaskEntrypoint,
    FomodTaskPreflightService,
    PipelineEngine,
)
from transbridge.application.fomod.review import ReviewOptions
from transbridge.application.tasks import CallbackThreadBackend, JobState, OwnerRef, TaskRuntime
from transbridge.bootstrap.adapters import SystemClock, UuidGenerator
from transbridge.fomod.plugin_pairing import pair_plugins, read_plugin_pairs
from transbridge.fomod.stages import default_stages


def _plugin(path, form=0x800, text="Item"):
    path.parent.mkdir(parents=True, exist_ok=True)
    return write_plugin(path, [(form, "ItemRecord", text)])


def test_moves_case_and_renames_do_not_steal_an_exact_path(tmp_path):
    new, old = tmp_path / "new", tmp_path / "old"
    _plugin(old / "Core" / "Same.esp")
    _plugin(old / "Extra" / "Same.esp", 0x801)
    _plugin(old / "Removed.esp", 0x802)
    _plugin(old / "Former.esp", 0x803)
    _plugin(new / "core" / "SAME.ESP")
    _plugin(new / "01" / "Same.esp", 0x801)
    _plugin(new / "New.esp", 0x804)
    _plugin(new / "Renamed.esp", 0x803)
    pairs = {row.relative_path: row for row in pair_plugins(new, old, None)}
    assert pairs["core/SAME.ESP"].old == old / "Core" / "Same.esp"
    assert pairs["01/Same.esp"].old == old / "Extra" / "Same.esp"
    assert pairs["Renamed.esp"].old is None
    assert pairs["Renamed.esp"].alternatives == ("Former.esp",)
    assert pairs["New.esp"].old is None and not pairs["New.esp"].alternatives
    assert "Removed.esp" not in pairs


def test_duplicate_basenames_require_a_unique_matching_option(tmp_path):
    new, old = tmp_path / "new", tmp_path / "old"
    for path in (old / "Red", old / "Blue", new / "01"):
        _plugin(path / "Color.esp")
    (ambiguous,) = pair_plugins(new, old, None)
    assert ambiguous.old is None
    assert ambiguous.alternatives == ("Blue/Color.esp", "Red/Color.esp")
    for root, folders in ((new, ("01",)), (old, ("Blue", "Red"))):
        opts = "".join(
            f'<plugin><files><file source="{folder}/Color.esp"/></files>'
            f'<conditionFlags><flag name="Blue">{int(folder != "Red")}</flag></conditionFlags></plugin>'
            for folder in folders
        )
        (root / "ModuleConfig.xml").write_text(f"<config>{opts}</config>", encoding="utf-8")
    (paired,) = pair_plugins(new, old, None)
    assert paired.old == old / "Blue" / "Color.esp"


def test_mismatching_legacy_metadata_or_record_sets_downgrades_original(tmp_path):
    new, old, original = [tmp_path / name for name in ("new", "old", "original")]
    for root in (new, old, original):
        _plugin(root / "Sample.esp")
    assert pair_plugins(new, old, original)[0].old_original == original / "Sample.esp"
    assert pair_plugins(new, None, original)[0].old_original == original / "Sample.esp"
    for root, version in ((old, "1"), (original, "2")):
        (root / "info.xml").write_text(f"<fomod><Version>{version}</Version></fomod>", encoding="utf-8")
    (pair,) = pair_plugins(new, old, original)
    assert pair.old_original is None and pair.old == old / "Sample.esp" and "版本" in pair.reason
    (old / "info.xml").write_text("<fomod><Version>2</Version></fomod>", encoding="utf-8")
    _plugin(original / "Sample.esp", 0x802)
    (pair,) = pair_plugins(new, old, original)
    assert pair.old_original is None and "记录" in pair.reason


def _archive(root, source, text):
    path = root / f"{source}.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"{source}/fomod/ModuleConfig.xml", "<config/>")
        archive.write(_plugin(root / source / "A.esp", text=text), arcname=f"{source}/A.esp")
    return str(path)


def _draft(root):
    return FomodTaskDraft(
        _archive(root, "new", "Iron Sword"),
        str(root / "out.zip"),
        "zh_CN",
        "cfg",
        old_archive=_archive(root, "translation", "铁剑"),
        old_original_archive=_archive(root, "original", "Iron Sword"),
        workspace_root=str(root / "work"),
    )


def _submit(checked, *, defer=False):
    runtime = TaskRuntime(
        id_generator=UuidGenerator(),
        clock=SystemClock(),
        backend=CallbackThreadBackend(lambda _run_id, target: target()),
    )
    owner = OwnerRef("gui", "pairing")
    spec_seen = []

    def factory(spec, run_guard, commit_guard):
        spec_seen.append(spec)
        return PipelineEngine(default_stages(), run_guard=run_guard, commit_guard=commit_guard)

    try:
        entrypoint = FomodTaskEntrypoint(runtime, factory)
        ref = entrypoint.submit(checked, owner, defer_input_check=defer)
        return runtime.get(ref, owner).state, entrypoint.report(ref, owner), spec_seen[0]
    finally:
        runtime.close()


def test_three_archive_preflight_diff_manifest_and_checked_handoff(tmp_path):
    draft = _draft(tmp_path)
    checked = FomodTaskPreflightService().preflight(draft)
    assert checked.ready
    state, report, spec = _submit(checked)
    assert state == JobState.COMPLETED
    assert report.metric(FomodStageId.DISCOVER, "archive_count") == 3
    assert report.metric(FomodStageId.DIFF, "changed") == 0
    assert report.metric(FomodStageId.MIGRATE, "old_matches") == 1
    manifest = FomodManifest.from_dict(json.loads(Path(draft.output_archive + ".manifest.json").read_text("utf-8")))
    assert manifest.schema_version == 2 and manifest.old_original_archive_hash == checked.old_original_archive_hash
    assert FomodManifest.from_dict(manifest.to_dict()) == manifest
    with pytest.raises(ValueError, match="provided together"):
        replace(spec, old_original_archive_hash=None)
    by_id = {a.artifact_id: a for a in report.artifacts}
    plan = Path(by_id["migration_plan"].location)
    expected = by_id["migration_plan"].attribute("content")
    roots = [Path(by_id[key].location) for key in ("new_root", "old_root", "old_original_root")]
    (pair,) = read_plugin_pairs(plan, *roots, expected=expected)
    assert pair.relative_path == "A.esp" and pair.old == roots[1] / "A.esp"
    assert pair.old_original == roots[2] / "A.esp"
    plan.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="配对清单已变化"):
        read_plugin_pairs(plan, *roots, expected=expected)


def test_analysis_and_output_preflight_are_distinct(tmp_path):
    draft = _draft(tmp_path)
    service = FomodTaskPreflightService()
    normal = service.preflight(draft)
    assert not service.preflight(replace(draft, output_archive="")).ready
    for path in (draft.new_archive, draft.old_archive, draft.old_original_archive):
        refused = service.preflight(replace(draft, output_archive=path, overwrite_confirmed=True))
        assert "FOMOD_OUTPUT_IS_INPUT" in refused.diagnostics
    analysis = service.preflight(replace(draft, output_archive="", options=ReviewOptions(analyze_only=True)))
    assert analysis.ready and normal.request_digest != analysis.request_digest
    assert analysis.target_revision == "not-requested"
    FomodRunSpec(
        "analysis", draft.new_archive, analysis.new_archive_hash, "", "zh_CN", "cfg", options=analysis.draft.options
    )
    _archive(tmp_path, "original", "Different")
    with pytest.raises(ValueError, match="stale"):
        _submit(normal)
    state, report, _ = _submit(normal, defer=True)
    assert state == JobState.FAILED
    assert report.diagnostics[0].code == "FOMOD_INPUT_CHANGED"
    assert not Path(draft.output_archive).exists()


@pytest.mark.parametrize("analyze", [False, True])
def test_automatic_workspace_is_released_and_only_live_artifacts_remain(tmp_path, analyze):
    draft = replace(_draft(tmp_path), workspace_root=None, options=ReviewOptions(analyze_only=analyze))
    checked = FomodTaskPreflightService().preflight(draft)
    state, report, spec = _submit(checked)
    assert state == JobState.COMPLETED
    assert not spec.workspace.parent.exists()
    assert all(Path(artifact.location).exists() for artifact in report.artifacts)
    assert all(Path(item.location).exists() for stage in report.stages for item in stage.artifacts)
    assert report.metric(FomodStageId.MIGRATE, "plugins") == 1
    assert Path(draft.output_archive).exists() is not analyze
    if analyze:
        assert report.review.status == "analysis" and not spec.ai_enabled


def test_deep_caller_workspace_allows_nested_extraction_and_keeps_caller_files(tmp_path):
    workspace = tmp_path / "work"
    workspace.mkdir()
    marker = workspace / "untouched"
    marker.write_text("before")
    nested = workspace / ("a" * 100) / ("b" * 100) / ("c" * 70)
    checked = FomodTaskPreflightService().preflight(replace(_draft(tmp_path), workspace_root=str(nested)))
    state, report, spec = _submit(checked)
    assert state == JobState.COMPLETED, report.diagnostics
    assert spec.workspace.is_dir()
    assert marker.read_text() == "before"
