"""Exercise real plugin publication, readback and isolated offline packaging."""

from dataclasses import replace
from pathlib import Path
from threading import Event
from types import SimpleNamespace
import zipfile

import pytest

from tests.bsa_fixtures import write_bsa
from tests.contracts.io.test_localized_hydrated_publication import _preflight, _run, localized as localized_fixture
from tests.contracts.io.test_plugin_export_destinations import _draft, inline as inline_fixture
from tests.integration.publish.test_optional_bsa_output import _packed
from tests.plugin_fixtures import write_plugin
from transbridge.application.contracts import OperationOutcome
from transbridge.application.io.operation_write import HydratedWritePreflightService
from transbridge.application.io.operation_write_batch import HydratedWriteBatchWorkload, WriteBatchFailure
from transbridge.application.io.publish import ImmediateCommitGuard, OsPublishFilesystem
from transbridge.application.mod_package import (
    ArchiveCancelledError,
    PackageError,
    PackageManifest,
    PackageMember,
    build_package,
    plugin_candidates,
    plugin_manifest,
)
from transbridge.fileops.archive import ArchiveExtractor

localized = localized_fixture
inline = inline_fixture


@pytest.mark.parametrize("fmt", ["zip", "7z"])
@pytest.mark.parametrize("packed", [False, True])
def test_resources(localized, tmp_path, fmt, packed):
    case = localized
    result = _run(_packed(case) if packed else _preflight(case))
    assert result.is_success, result.diagnostics
    for filename in ("旧版本.esp", ".backup.bak", "工程.sqlite", "log.log", "credentials.json", "old.zip"):
        (case.output / filename).write_bytes(b"not published")
    expected = {
        Path(path).relative_to(case.output).as_posix(): Path(path).read_bytes() for path in result.artifact_refs
    }
    for only in (False, True):
        manifest = plugin_manifest(result, resources_only=only)
        if only:
            del expected[case.target.name]
        assert {m.relative_path for m in manifest.members} == set(expected)
        archive = build_package(manifest, tmp_path / "导出" / f"成品-{only}.{fmt}")
        unpacked = tmp_path / f"unpacked-{only}"
        ArchiveExtractor().extract(archive, unpacked)
        assert {
            p.relative_to(unpacked).as_posix(): p.read_bytes() for p in unpacked.rglob("*") if p.is_file()
        } == expected


def _batch(*checked):
    run = SimpleNamespace(
        ref=SimpleNamespace(run_id="mod-package"),
        cancellation=None,
        publish_commit_guard=lambda: ImmediateCommitGuard("mod-package"),
    )
    return HydratedWriteBatchWorkload(checked)(run)


def _export(inline, target, scheme="common"):
    draft = _draft(inline[1], target, text=scheme)
    draft = replace(
        draft,
        context=replace(draft.context, project_id="p", variant_id="v", metadata=(("source_id", "s"),)),
    )
    projection = SimpleNamespace(
        identity=scheme,
        metadata=(("terminology_profile_id", scheme), ("terminology_profile_revision", "3")),
        project_entries=lambda items: (items, ()),
    )
    return HydratedWritePreflightService().preflight(draft, frozen_projection=projection)


def test_same_plugin_in_two_schemes_cannot_leak_across_packages(inline, tmp_path):
    first, second = (tmp_path / scheme / inline[0].name for scheme in ("A", "B"))
    result = _batch(_export(inline, first, "A"), _export(inline, second, "B"))
    assert result.is_success, result.diagnostics
    choices = plugin_candidates(result)
    assert [(c.scheme_id, c.scheme_revision, c.untranslated, c.review) for c in choices] == [
        ("A", "3", 0, 0),
        ("B", "3", 0, 0),
    ]
    with pytest.raises(PackageError, match="方案"):
        plugin_manifest(result)
    with pytest.raises(PackageError, match="方案"):
        plugin_manifest(result, selected_targets=(str(first),), scheme_id="B")
    manifest = plugin_manifest(
        result, selected_targets=(str(second),), scheme_id="B", source_ids=("s",), variant_id="v"
    )
    assert len(manifest.members) == 1
    assert manifest.members[0].project_id == "p"
    archive = build_package(manifest, tmp_path / "B.zip")
    with zipfile.ZipFile(archive) as reader:
        assert reader.namelist() == [first.name]
        assert reader.read(first.name) == second.read_bytes() != first.read_bytes()
    with pytest.raises(PackageError, match="没有单独的 Strings 或 BSA.*打包插件"):
        plugin_manifest(result, selected_targets=(str(first),), resources_only=True)


def test_partial_batch_needs_an_explicit_successful_target(inline, tmp_path):
    first, failed = tmp_path / "A" / inline[0].name, inline[0]
    result = _batch(_export(inline, first), WriteBatchFailure(str(failed), "旧文件", "WRITE_FAILED", "失败"))
    assert result.outcome is OperationOutcome.PARTIAL
    assert [c.target for c in plugin_candidates(result)] == [str(first)]
    with pytest.raises(PackageError, match="只勾选已成功导出的插件"):
        plugin_manifest(result)
    with pytest.raises(PackageError, match="成功导出"):
        plugin_manifest(result, selected_targets=(str(failed),))
    assert plugin_manifest(result, selected_targets=(str(first),)).members[0].path == first


def test_missing_resource(localized):
    result = _run(_preflight(localized))
    preview = plugin_manifest(result)
    member = preview.members[-1].path
    member.write_bytes(b"Z" * member.stat().st_size)
    with pytest.raises(PackageError, match="导出后有改动"):
        plugin_manifest(result)
    with pytest.raises(PackageError, match="预览后有改动.*重新选择"):
        build_package(preview, member.parent / "bad.zip")
    member.unlink()
    with pytest.raises(PackageError, match="找不到文件"):
        plugin_manifest(result)
    with pytest.raises(PackageError, match="缺少"):
        PackageManifest((preview.members[0],))


def test_archive_policy_and_member_types_apply_before_staging(inline, tmp_path):
    source = inline[0]
    plugin = PackageMember(source, source.name)
    for invalid in ("../origin.esp", "/origin.esp", "C:/origin.esp", "other.esp"):
        with pytest.raises(PackageError):
            PackageManifest((replace(plugin, relative_path=invalid),))
    with pytest.raises(PackageError, match="重名.*只选一份") as error:
        PackageManifest((plugin, replace(plugin, relative_path=source.name.upper())))
    assert source.name in str(error.value).lower()
    assert "ARCHIVE_DUPLICATE_PATH" not in str(error.value)
    assert "ARCHIVE_DUPLICATE_PATH" in str(error.value.__cause__)
    other = tmp_path / "backup.bak"
    other.write_bytes(source.read_bytes())
    with pytest.raises(PackageError):
        PackageManifest((PackageMember(other, other.name),))
    archive = write_bsa(tmp_path / "origin.bsa", {"textures/other.dds": b"private"})
    with pytest.raises(PackageError, match="other.dds.*只含 Strings 的 BSA"):
        PackageManifest((PackageMember(archive, archive.name, kind="bsa"),))
    archive = write_bsa(tmp_path / "new.bsa", {"strings/new_English.strings": b"not strings"})
    with pytest.raises(PackageError, match="BSA"):
        PackageManifest((PackageMember(archive, archive.name, kind="bsa"),))


def test_parent_directory_replaced_by_a_link_after_preview(tmp_path, monkeypatch):
    root = tmp_path / "source"
    root.mkdir()
    source = write_plugin(root / "main.esl", [(1, "key", "text")])
    manifest = PackageManifest((PackageMember(source, source.name),))
    monkeypatch.setattr(Path, "is_junction", lambda path: path == source.parent)
    with pytest.raises(PackageError, match="链接"):
        build_package(manifest, tmp_path / "release.zip")
    assert not (tmp_path / "release.zip").exists()


def test_same_size_replacement_between_export_and_selection_is_rejected(inline, tmp_path):
    target = tmp_path / "export" / inline[0].name
    result = _run(_export(inline, target))
    assert result.is_success
    target.write_bytes(target.read_bytes()[:-1] + b"X")
    with pytest.raises(PackageError, match="导出后有改动"):
        plugin_manifest(result)


def test_cancellation_and_concurrent_writes_never_replace_previous_package(inline, tmp_path):
    manifest = PackageManifest((PackageMember(inline[0], inline[0].name),))
    target = tmp_path / "release.zip"
    target.write_bytes(b"original")
    with pytest.raises(PackageError, match="确认覆盖"):
        build_package(manifest, target)
    stop = Event()
    with pytest.raises(ArchiveCancelledError):
        build_package(manifest, target, overwrite=True, cancellation=stop, progress=lambda *_: stop.set())
    assert target.read_bytes() == b"original"
    with pytest.raises(PackageError, match="release.zip.*未覆盖"):
        build_package(manifest, target, overwrite=True, progress=lambda *_: target.write_bytes(b"competing"))
    assert target.read_bytes() == b"competing"
    assert not list(tmp_path.glob(".tb_package_*"))
    verified = []
    assert build_package(manifest, target, overwrite=True, on_verified=verified.append) == target
    assert zipfile.is_zipfile(target)
    assert verified == [OsPublishFilesystem().fingerprint(str(target)).sha256]


@pytest.mark.parametrize("foreign", [True, False])
def test_readback_rejects_unexpected_or_substituted_member_before_publication(tmp_path, monkeypatch, foreign):
    path = write_plugin(tmp_path / "example.esp", [(1, "A", "Original")])
    manifest = PackageManifest((PackageMember(path, path.name),))
    target = tmp_path / "release.zip"
    target.write_bytes(b"previous")

    def broken_pack(_source, destination, **kwargs):
        with zipfile.ZipFile(destination, "w") as archive:
            archive.writestr("backup.log" if foreign else path.name, b"!" * path.stat().st_size)

    monkeypatch.setattr("transbridge.application.mod_package.build.pack", broken_pack)
    with pytest.raises(PackageError, match="已停止保存"):
        build_package(manifest, target, overwrite=True)
    assert target.read_bytes() == b"previous"
    assert not list(tmp_path.glob(".tb_package_*"))


def test_corrupt_archive_explains_what_stopped_and_keeps_diagnostics(inline, tmp_path, monkeypatch):
    source = inline[0]
    manifest = PackageManifest((PackageMember(source, source.name),))
    target = tmp_path / "release.zip"

    def broken_pack(_source, destination, **kwargs):
        Path(destination).write_bytes(b"corrupt")

    monkeypatch.setattr("transbridge.application.mod_package.build.pack", broken_pack)
    with pytest.raises(PackageError, match="无法解压检查.*停止保存.*重试") as error:
        build_package(manifest, target)
    assert "ARCHIVE_CORRUPT" not in str(error.value)
    assert "ARCHIVE_CORRUPT" in str(error.value.__cause__)
    assert not target.exists()
