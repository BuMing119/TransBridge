"""Verify DSD export evidence, actual patch records and Data-relative installation layout."""

from dataclasses import replace
import json
from types import SimpleNamespace

import pytest

from tests.plugin_fixtures import write_plugin
from transbridge.application.contracts import OperationOutcome, RequestContext
from transbridge.application.io import FormatId, ParseRequest, SourceDescriptor, SourceSnapshot, SsePluginAdapter
from transbridge.application.io.dsd_projection import DSD_LOCATOR_METADATA
from transbridge.application.io.json_export import JsonExportDraft, JsonExportWorkload, preflight_json_export
from transbridge.application.io.json_source import parse_json_source
from transbridge.application.io.operation_write import HydratedWriteDraft, HydratedWritePreflightService
from transbridge.application.io.publish.guards import ImmediateCommitGuard
from transbridge.application.mod_package.build import build_package
from transbridge.application.mod_package.dsd import dsd_member, dsd_member_from_outcome
from transbridge.application.mod_package.manifest import PackageError, PackageManifest
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.fileops.archive import ArchiveExtractor
from transbridge.filesystem_paths import extended_path

_RECORD = {"form_id": "0x812|Base.esm", "type": "NPC_ FULL", "string": "守卫"}


def _plugin_draft(target):
    snapshot = SourceSnapshot(
        SourceDescriptor("project-source:test", "Patch.esp"),
        FormatId.PLUGIN_SSE,
        "a" * 64,
        0,
        lease_id="project-translation-content",
    )
    entry = TranslationEntry(
        "key",
        "key",
        "Guard",
        _RECORD["string"],
        1,
        "NPC_:FULL",
        metadata=((DSD_LOCATOR_METADATA, (_RECORD["form_id"], _RECORD["type"], 1, "")),),
    )
    context = RequestContext("test", project_id="p", variant_id="v", metadata=(("source_id", "s"),))
    projection = SimpleNamespace(
        metadata=(("terminology_profile_id", "a"), ("terminology_profile_revision", "4")),
        project_entries=lambda entries: (entries, ()),
    )
    return HydratedWriteDraft(
        snapshot, FormatId.PLUGIN_SSE, (entry.snapshot(),), str(target), 7, context, entry_projection=projection
    )


def _preflight(*sources, output_format=FormatId.JSON_DSD):
    draft = JsonExportDraft(sources, output_format, is_batch=len(sources) > 1)
    return preflight_json_export(draft, HydratedWritePreflightService())


def _export(checked):
    assert checked.ready, checked.checks
    return JsonExportWorkload(checked)(
        SimpleNamespace(
            ref=SimpleNamespace(run_id="dsd-export"),
            cancellation=SimpleNamespace(is_cancelled=False),
            publish_commit_guard=lambda: ImmediateCommitGuard("dsd-export"),
        )
    )


def test_original_plugin_activates_patch_even_when_record_belongs_to_master(tmp_path):
    target = tmp_path / "汉化.json"
    result = _export(_preflight(_plugin_draft(target)))
    assert result.outcome is OperationOutcome.COMPLETED
    outcome = result.value["outcomes"][0]
    member = dsd_member_from_outcome(outcome)
    assert member.relative_path == "SKSE/Plugins/DynamicStringDistributor/Patch.esp/汉化.json"
    assert (member.project_id, member.source_id, member.variant_id, member.scheme_id) == ("p", "s", "v", "a")
    assert (member.variant_revision, member.scheme_revision) == (7, "4")
    assert PackageManifest((member,)).members[0].path == target
    assert json.loads(target.read_bytes()) == [_RECORD]
    with pytest.raises(PackageError, match="Patch.esp.*请填写"):
        dsd_member_from_outcome(outcome, plugin_name="Unrelated.esp")
    target.write_bytes(target.read_bytes().replace("守卫".encode(), "士兵".encode()))
    with pytest.raises(PackageError):
        PackageManifest((member,))


@pytest.mark.parametrize("extension", ["zip", "7z"])
def test_plugin_to_standalone_patch_preserves_json_bytes_and_counts(tmp_path, extension):
    source = write_plugin(tmp_path / "Demo.esp", [(0x800, "Guard", "Watchman"), (0x801, "Actor", "Actor")])
    context = RequestContext("test")
    parsed = SsePluginAdapter().parse(ParseRequest(SourceDescriptor(str(source)), context, FormatId.PLUGIN_SSE))
    first, second = parsed.entries
    entries = (replace(first, translation="守望者", stage=2), replace(second, translation="", stage=0))
    target = tmp_path / "汉化.json"
    draft = HydratedWriteDraft(parsed.source_snapshot, FormatId.PLUGIN_SSE, entries, str(target), 1, context)
    outcome = _export(_preflight(draft)).value["outcomes"][0]
    assert (outcome["dsd"]["untranslated"], outcome["dsd"]["review"]) == (1, 1)
    manifest = PackageManifest((dsd_member_from_outcome(outcome),))
    archive = build_package(manifest, tmp_path / f"translation.{extension}")
    unpacked = extended_path(tmp_path / "unpacked", force=True)
    extracted = ArchiveExtractor().extract(archive, unpacked)
    expected = "SKSE/Plugins/DynamicStringDistributor/Demo.esp/汉化.json"
    assert [member.name for member in extracted.manifest.files] == [expected]
    assert (unpacked / expected).read_bytes() == target.read_bytes()
    (record,) = json.loads(target.read_bytes())
    assert record["form_id"].endswith("|Demo.esp")
    assert record["string"] == "守望者"


def test_native_dsd_requires_activation_plugin_and_keeps_conditions(tmp_path):
    records = [
        _RECORD,
        {"form_id": "1|Patch.esp", "type": "INFO NAM1", "index": 0, "string": "", "conditions": ["Self IsDead == 0"]},
    ]
    parsed = parse_json_source(
        str(tmp_path / "unrelated.json"), {"format": "dsd"}, content=json.dumps(records).encode()
    )
    target = tmp_path / "out.json"
    source = HydratedWriteDraft(
        parsed.snapshot,
        FormatId.JSON_DSD,
        tuple(entry.snapshot() for entry in parsed.collection),
        str(target),
        1,
        RequestContext("test"),
    )
    outcome = _export(_preflight(source)).value["outcomes"][0]
    with pytest.raises(PackageError, match="插件"):
        dsd_member_from_outcome(outcome)
    member = dsd_member_from_outcome(outcome, plugin_name="中文版.esl")
    assert PackageManifest((member,)).members[0].relative_path.endswith("/中文版.esl/out.json")
    assert json.loads(target.read_bytes()) == records


def test_failed_batch_export_has_no_dsd_receipt_even_if_file_exists(tmp_path):
    second_path = tmp_path / "second.json"
    checked = _preflight(_plugin_draft(tmp_path / "first.json"), _plugin_draft(second_path))
    second_path.write_text(json.dumps([_RECORD]), encoding="utf-8")
    result = _export(checked)
    assert result.outcome is OperationOutcome.PARTIAL
    first, second = result.value["outcomes"]
    assert dsd_member_from_outcome(first).path.name == "first.json"
    assert "dsd" not in second
    with pytest.raises(PackageError):
        dsd_member_from_outcome(second)


def test_export_with_missing_source_locator_is_blocked(tmp_path):
    draft = _plugin_draft(tmp_path / "out.json")
    entry = replace(draft.entries[0], metadata=())
    checked = _preflight(replace(draft, entries=(entry,)))
    assert not checked.ready
    assert any(check.code == "DSD_LOCATOR_REQUIRED" for check in checked.checks)


def test_paratranz_export_never_gets_a_dsd_receipt(tmp_path):
    target = tmp_path / "out.json"
    result = _export(_preflight(_plugin_draft(target), output_format=FormatId.JSON_PARATRANZ))
    assert result.outcome is OperationOutcome.COMPLETED
    assert "dsd" not in result.value["outcomes"][0]
    with pytest.raises(PackageError, match="DSD"):
        PackageManifest((dsd_member(target, "Patch.esp"),))


@pytest.mark.parametrize("name", ["", "overwrite", "../Patch.esp", r"A\B.esp", "NUL.esp", "Patch.zip", "C:Patch.esp"])
def test_invalid_activation_plugin_is_rejected(tmp_path, name):
    with pytest.raises(PackageError, match="插件"):
        dsd_member(tmp_path / "out.json", name)


@pytest.mark.parametrize(
    "records",
    [
        [],
        {"entries": [_RECORD]},
        [_RECORD, {"key": "paratranz", "original": "Guard", "translation": "守卫"}],
        [_RECORD | {"form_id": "00000812"}],
        [_RECORD | {"form_id": "XYZ|Base.esm"}],
        [_RECORD | {"form_id": "1|../Base.esm"}],
        [_RECORD | {"type": "GMST DATA"}],
        [_RECORD | {"type": "INFO NAM1"}],
        [_RECORD | {"type": "QUST CNAM"}],
        [_RECORD | {"index": False}],
        [_RECORD | {"conditions": [2]}],
        [_RECORD | {"private": "do not publish"}],
    ],
)
def test_invalid_patch_is_not_distributable(tmp_path, records):
    target = tmp_path / "patch.json"
    target.write_text(json.dumps(records), encoding="utf-8")
    with pytest.raises(PackageError, match="DSD"):
        PackageManifest((dsd_member(target, "Patch.esp"),))


def test_ambiguous_strings_cannot_be_hidden_by_the_json_reader(tmp_path):
    target = tmp_path / "patch.json"
    target.write_text('[{"form_id":"0x01|Base.esm","type":"NPC_ FULL","string":"甲","string":"乙"}]', encoding="utf-8")
    with pytest.raises(PackageError, match="重复"):
        PackageManifest((dsd_member(target, "Patch.esp"),))


def test_malformed_record_shows_patch_and_entry_without_raw_parser_message(tmp_path):
    target = tmp_path / "汉化.json"
    target.write_text(json.dumps([_RECORD, _RECORD | {"string": 42}]), encoding="utf-8")
    with pytest.raises(PackageError, match="汉化.json.*第 2 条.*重新导出") as error:
        PackageManifest((dsd_member(target, "Patch.esp"),))
    assert "must be a string" not in str(error.value)
    assert isinstance(error.value.__cause__, TypeError)
