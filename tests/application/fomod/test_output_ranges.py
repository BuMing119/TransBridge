"""Use real filter/build stages and inspect distribution contents."""

from dataclasses import replace
import json
from pathlib import Path
import zipfile

import pytest

from transbridge.application.fomod import (
    ArtifactRef,
    DirectCommitGuard,
    FomodRunSpec,
    StageContext,
    StageExecutionError,
)
from transbridge.application.fomod.review import ReviewOptions, ReviewSession
from transbridge.fileops import FilterRules, pack
from transbridge.fomod.output_references import prepare_output_preview, read_output_preview
from transbridge.fomod.stages.build import BuildStage
from transbridge.fomod.stages.filter import FilterStage
from transbridge.fomod.stages.xml import XmlStage


def _context(root, scope, *, analyze=False):
    options = ReviewOptions(scope=scope, analyze_only=analyze)
    spec = FomodRunSpec("test", "new.zip", "digest", "out.zip", "zh_CN", "config", options=options)
    workspace = root.parent / "work"
    workspace.mkdir()
    xml = workspace / "xml-report.json"
    xml.write_text('{"files":[]}')
    return StageContext(
        spec,
        workspace,
        {
            "xml_root": ArtifactRef("xml_root", "directory", str(root)),
            "xml_fidelity_report": ArtifactRef("xml_fidelity_report", "file", str(xml)),
        },
        None,
        DirectCommitGuard(),
        ReviewSession(options),
    )


@pytest.fixture
def resources(tmp_path):
    root = tmp_path / "source"
    files = {
        "fomod/ModuleConfig.xml": (
            '<config><moduleImage path="images\\logo.JPG"/>'
            '<installSteps><installStep name="Patch"><plugin name="Add"><image path="art/shot.png"/>'
            '<files><file source="Core\\Patch.esp"/><file source="textures/file.dds"/></files>'
            "</plugin></installStep></installSteps>"
            '<conditionalFileInstalls><patterns><pattern><files><folder source="Extras/Textures"/>'
            "</files></pattern></patterns></conditionalFileInstalls></config>"
        ).encode("utf-16"),
        "fomod/info.xml": b"<fomod/>",
        "fomod/images/Logo.jpg": b"logo",
        "art/shot.png": b"shot",
        "fomod/unrelated.xml": b"<unknown/>",
        "Core/Patch.esp": b"plugin",
        "Core/Strings/PATCH_English.DLSTRINGS": b"text",
        "Optional/Strings/Patch_English.STRINGS": b"other",
        "Core/Strings/Unrelated_English.STRINGS": b"other",
        "Scripts/Patch.pex": b"script",
        "Extras/Textures/shot.dds": b"texture",
        "textures/file.dds": b"not an installer image",
        "notes.tmp": b"notes",
    }
    for rel, data in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return root


@pytest.mark.parametrize(
    ("scope", "preset", "expected"),
    [
        ("plugins", "仅插件（最小）", {"Core/Patch.esp", "Core/Strings/PATCH_English.DLSTRINGS"}),
        ("xml", "仅安装界面", {"fomod/ModuleConfig.xml", "fomod/info.xml", "fomod/images/Logo.jpg", "art/shot.png"}),
    ],
)
def test_preview_is_the_real_archive_and_uses_exact_branch_for_strings(resources, scope, preset, expected):
    context = _context(resources, scope)
    rules = FilterRules.from_preset(preset)
    assert rules.scope == scope
    result = FilterStage(rules).execute(context)
    manifest = result.artifacts[0]
    context.artifacts["filter_manifest"] = manifest
    assert (
        read_output_preview(manifest.location)
        == context.review.files
        == prepare_output_preview(resources, rules, scope)
    )
    kept = {row["path"] for row in context.review.files if row["action"] == "keep"}
    assert kept == expected
    assert all(
        row["reason"] and row["size"] == (resources / row["path"]).stat().st_size for row in context.review.files
    )
    built = BuildStage(rules).execute(context)
    out = resources.parent / "out.zip"
    pack(built.artifacts[0].location, str(out), fmt="zip")
    with zipfile.ZipFile(out) as bundle:
        assert set(bundle.namelist()) == kept
        for path in kept:
            assert bundle.read(path) == (resources / path).read_bytes()


@pytest.mark.parametrize(("preset", "scripts"), [("常规 mod", "strip"), ("含脚本 mod", "keep"), ("自定义", "keep")])
def test_standard_overlay_reports_removed_folder_and_file_dependencies(resources, preset, scripts):
    context = _context(resources, "all")
    rules = FilterRules.from_preset(preset)
    if preset == "自定义":
        rules.strip_exts.add(".tmp")
    result = FilterStage(rules).execute(context)
    decisions = {row["path"]: row["action"] for row in context.review.files}
    assert decisions["Scripts/Patch.pex"] == scripts
    assert decisions["notes.tmp"] == ("strip" if preset == "自定义" else "keep")
    assert decisions["textures/file.dds"] == "strip"
    assert decisions["art/shot.png"] == "keep"
    assert result.diagnostics[0].code == "FOMOD_OUTPUT_REQUIRES_ORIGINAL"
    assert set(dict(result.diagnostics[0].details)["sources"]) == {"Extras/Textures", "textures/file.dds"}
    assert any("请先安装原 MOD" in message for message in context.review.notices)


@pytest.mark.parametrize(
    ("removed", "code"),
    [
        ("art/shot.png", "FOMOD_OUTPUT_MISSING_UI"),
        ("Core/Patch.esp", "FOMOD_OUTPUT_MISSING_PLUGIN"),
        ("Extras/Textures/shot.dds", "FOMOD_OUTPUT_MISSING_SOURCE"),
    ],
)
def test_preview_shows_missing_references_but_publication_rejects_them(resources, removed, code):
    (resources / removed).unlink()
    context = _context(resources, "all", analyze=True)
    result = FilterStage().execute(context)
    assert result.diagnostics[0].code == code
    assert any("打包前需处理" in text for text in context.review.notices)
    context.artifacts["filter_manifest"] = result.artifacts[0]
    with pytest.raises(StageExecutionError) as error:
        BuildStage().execute(context)
    assert error.value.code == "FOMOD_FILTER_PLAN_CHANGED"
    options = ReviewOptions()
    full = replace(context, spec=replace(context.spec, options=options), review=ReviewSession(options))
    with pytest.raises(StageExecutionError) as error:
        FilterStage().execute(full)
    assert error.value.code == code


@pytest.mark.parametrize("suffix", [".esp", ".dlstrings"])
def test_directory_filter_may_not_strip_required_plugin_inputs(resources, suffix):
    rules = FilterRules(dir_rules={"core": {"strip": [suffix]}})
    with pytest.raises(StageExecutionError) as error:
        FilterStage(rules).execute(_context(resources, "all"))
    assert error.value.code == "FOMOD_OUTPUT_MISSING_PLUGIN"


def test_installer_cannot_change_after_validation(resources):
    context = _context(resources, "all")
    context.artifacts["translated_root"] = ArtifactRef("translated_root", "directory", str(resources))
    for artifact in XmlStage().execute(context).artifacts:
        context.artifacts[artifact.artifact_id] = artifact
    (resources / "fomod/ModuleConfig.xml").write_text("<config/>", encoding="utf-8")
    with pytest.raises(StageExecutionError) as error:
        FilterStage().execute(context)
    assert error.value.code == "FOMOD_XML_SOURCE_CHANGED"


@pytest.mark.parametrize("tamper", ["asset", "plan"])
def test_build_rejects_changed_plan_or_source_after_preview(resources, tamper):
    context = _context(resources, "all")
    manifest = FilterStage().execute(context).artifacts[0]
    context.artifacts["filter_manifest"] = manifest
    if tamper == "asset":
        (resources / "art/shot.png").write_bytes(b"evil")
    else:
        target = Path(manifest.location)
        value = json.loads(target.read_text(encoding="utf-8"))
        row = next(item for item in value["decisions"] if item["path"] == "art/shot.png")
        row["action"] = "strip"
        target.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(StageExecutionError) as error:
        BuildStage().execute(context)
    assert error.value.code == ("FOMOD_FILTER_SOURCE_CHANGED" if tamper == "asset" else "FOMOD_FILTER_PLAN_CHANGED")
    assert not (context.workspace / "build").exists()
