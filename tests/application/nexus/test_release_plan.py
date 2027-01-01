from dataclasses import replace
from pathlib import Path
from zipfile import ZipFile

import pytest

from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusAccount, NexusError, Selection
from transbridge.application.nexus.fomod import FomodCoverage, FomodSummary
from transbridge.application.nexus.release_plan import (
    ReleaseMetadata,
    ReleasePlan,
    ReleaseScope,
    confirm,
    inspect_archive,
    preflight,
    recheck,
    require_confirmation,
    stable_archive,
)
from transbridge.application.preflight.operation import OperationKind, PreflightCheckStatus


@pytest.fixture
def plan(tmp_path: Path) -> ReleasePlan:
    source = tmp_path / "汉化成品.ZIP"
    with ZipFile(source, "w") as archive:
        archive.writestr("Data/Test.esp", b"test")
    page = ModPage(40, "game-40", "中文名称", description="旧正文", summary="旧简介", can_publish=True)
    return ReleasePlan(
        NexusAccount(12, "username"), Selection(page), inspect_archive(source), ReleaseMetadata("Test", "1.1")
    )


def _update(plan):
    chain = ModFile(plan.selection.page.mod_id, "translation", "Test")
    old = FileVersion(chain.file_id, "old", "1.0")
    return replace(plan, selection=Selection(plan.selection.page, chain, (old,), old, (chain,)))


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"name": "汉化成品"}, "NAME"),
        ({"name": "f" * 51}, "NAME"),
        ({"name": "   "}, "NAME"),
        ({"version": "2027/01/01"}, "VERSION"),
        ({"category": "old_version"}, "CATEGORY"),
        ({"description": "d" * 256}, "DESCRIPTION"),
        ({"archive_previous": True}, "ARCHIVE"),
        ({"summary": " "}, "SUMMARY"),
        ({"summary": "s" * 351}, "SUMMARY"),
        ({"page_description": "   "}, "PAGE_DESCRIPTION"),
        ({"changelog": "x" * 65536}, "CHANGELOG"),
        ({"changelog": "https://example.invalid/x?key=synthetic&expires=100"}, "PRIVACY"),
        ({"page_description": "Authorization: Bearer synthetic"}, "PRIVACY"),
    ],
)
def test_invalid_metadata_blocks_confirmation_without_renaming_local_file(plan, fields, code):
    draft = replace(plan, metadata=replace(plan.metadata, **fields))
    result = preflight(draft)
    assert not result.ready
    assert [item.check_id for item in result.checks if item.status == PreflightCheckStatus.BLOCKED] == [code]
    with pytest.raises(NexusError) as error:
        confirm(draft, accepted=True)
    assert "synthetic" not in str(error.value)
    assert Path(plan.archive.path).name == "汉化成品.ZIP"


def test_external_package_is_unknown_and_file_only_by_default(plan):
    result = preflight(plan)
    assert result.kind == OperationKind.NEXUS_RELEASE and result.ready
    assert result.expected_side_effects == ("添加新文件",)
    assert Path(plan.archive.path).is_file()
    warnings = {item.check_id: item.reason for item in result.checks if item.status == PreflightCheckStatus.WARNING}
    assert warnings.keys() == {"COVERAGE", "ADAPTATION", "LICENSE"}
    assert "未知" in warnings["COVERAGE"]
    with pytest.raises(NexusError, match="取消"):
        confirm(plan, accepted=False)
    with pytest.raises(NexusError, match="确认"):
        require_confirmation(plan)
    assert Path(plan.archive.path).is_file()


@pytest.fixture
def fomod_plan(plan):
    summary = FomodSummary("plugins", FomodCoverage(3, 2, 1, 0, 0), FomodCoverage(0, 0, 0, 0, 0))
    archive = inspect_archive(plan.archive.path, expected_sha256=plan.archive.sha256, fomod=summary)
    return replace(plan, archive=archive, scope=ReleaseScope(generation=3))


def test_fomod_requires_original_bytes_and_never_uses_project_coverage(fomod_plan):
    archive = fomod_plan.archive
    for digest in (None, "", "0" * 64):
        with pytest.raises(NexusError, match="安装包.*请回到 FOMOD"):
            inspect_archive(archive.path, expected_sha256=digest, fomod=archive.fomod)
    with pytest.raises(NexusError, match="内容已改变"):
        inspect_archive(archive.path, expected_sha256="0" * 64)
    assert inspect_archive(archive.path, expected_sha256=archive.sha256) == replace(archive, fomod=None)
    result = preflight(fomod_plan)
    assert result.ready
    assert {item.check_id for item in result.checks if item.status == PreflightCheckStatus.WARNING} == {
        "ADAPTATION",
        "LICENSE",
    }
    for scope in (ReleaseScope(project_id="other"), ReleaseScope(scheme_id="s"), ReleaseScope(source_ids=("a",))):
        with pytest.raises(NexusError, match="单独发布"):
            confirm(replace(fomod_plan, scope=scope), accepted=True)


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"plugins": FomodCoverage(5, 1, 1, 3, 1)}, "仍有 3 条未翻译，其中 1 条翻译失败。"),
        ({"plugins": FomodCoverage(3, 1, 1, 1, 0)}, "仍有 1 条未翻译。"),
        ({"notices": ("请先安装原版 Mod。",)}, "请先安装原版 Mod。"),
        ({"partial": True}, "安装包已生成，但有步骤未完成。"),
    ],
)
def test_fomod_issues_are_visible_and_changes_require_new_confirmation(fomod_plan, changes, reason):
    summary = replace(fomod_plan.archive.fomod, **changes)
    edited = replace(fomod_plan, archive=replace(fomod_plan.archive, fomod=summary))
    result = preflight(edited)
    assert result.ready
    checks = {item.check_id: item for item in result.checks}
    assert "COVERAGE" not in checks
    warning = checks["FOMOD"]
    assert (warning.status, warning.label, warning.reason) == (PreflightCheckStatus.WARNING, "请核对安装包", reason)
    signed = confirm(edited, accepted=True)
    for changed in (fomod_plan.archive.fomod, None):
        with pytest.raises(NexusError, match="重新预览"):
            require_confirmation(replace(signed, archive=replace(signed.archive, fomod=changed)))
    with pytest.raises(NexusError, match="授权已变化"):
        recheck(signed, account=signed.account, selection=signed.selection, scope=ReleaseScope(generation=4))


def test_update_previews_side_effects_and_counts_only_the_selected_scope(plan):
    draft = replace(
        _update(plan),
        metadata=ReleaseMetadata(
            "Test-1 (CN)",
            "1.0",
            "optional",
            "描述",
            archive_previous=True,
            sync_version=True,
            changelog="新增",
            summary="新简介",
            page_description="[b]正文[/b]",
        ),
        scope=ReleaseScope(
            generation=3,
            project_id="p",
            project_revision=5,
            translation_version="v",
            scheme_id="s",
            source_ids=("a",),
            source_evidence=(("a", "revision"),),
            untranslated=5,
            review=3,
            adapted_versions=(("a", "origin-version"),),
        ),
    )
    result = preflight(draft)
    assert result.ready
    assert result.expected_side_effects == (
        "更新已有文件",
        "归档旧版本",
        "同步页面版本号",
        "追加更新日志",
        "修改页面简介",
        "修改页面正文",
    )
    checks = {item.check_id: item for item in result.checks}
    assert checks["DUPLICATE_VERSION"].status == PreflightCheckStatus.WARNING
    assert "未翻译 5 条，待复核 3 条" in checks["COVERAGE"].reason
    assert "ADAPTATION" not in checks
    assert not preflight(replace(draft, scope=replace(draft.scope, source_ids=("b",)))).ready
    assert not preflight(
        replace(draft, selection=replace(draft.selection, page=replace(draft.selection.page, summary=None)))
    ).ready


def test_permissions_and_file_relationships_are_checked_separately(plan):
    draft = _update(plan)
    target = draft.selection
    for different in (
        replace(target, page=replace(target.page, can_publish=False)),
        replace(target, page=replace(target.page, game_domain="skyrim")),
        replace(target, file=replace(target.file, mod_id="other")),
        replace(target, versions=(FileVersion("other", "x", "1.0"),)),
        replace(target, file=None),
        replace(target, versions=()),
    ):
        assert not preflight(replace(draft, selection=different)).ready


def test_confirmation_is_bound_to_all_facts_and_rejects_late_collaborator_edits(plan):
    signed = confirm(_update(plan), accepted=True)
    account, selection, scope = signed.account, signed.selection, signed.scope
    recheck(signed, account=account, selection=selection, scope=scope)
    new = FileVersion(selection.file.file_id, "new", "2.0")
    changed = replace(selection, versions=(new, *selection.versions))
    with pytest.raises(NexusError, match=r"(?s)之前.*1\.0.*现在.*2\.0"):
        recheck(signed, account=account, selection=changed, scope=scope)
    edited_page = replace(selection, page=replace(selection.page, description="另一个人修改了正文"))
    with pytest.raises(NexusError, match="正文已变化") as error:
        recheck(signed, account=account, selection=edited_page, scope=scope)
    assert "另一个人" not in str(error.value)
    with pytest.raises(NexusError, match="权限"):
        recheck(
            signed,
            account=account,
            selection=replace(selection, page=replace(selection.page, can_publish=False)),
            scope=scope,
        )
    with pytest.raises(NexusError, match="账号"):
        recheck(signed, account=replace(account, account_id=18), selection=selection, scope=scope)
    for field in (
        {"generation": 2},
        {"project_id": "p"},
        {"project_revision": 1},
        {"translation_version": "v"},
        {"scheme_revision": "4"},
    ):
        with pytest.raises(NexusError):
            recheck(signed, account=account, selection=selection, scope=replace(scope, **field))
    edited = replace(signed, metadata=replace(signed.metadata, sync_version=True))
    with pytest.raises(NexusError, match="确认"):
        recheck(edited, account=account, selection=selection, scope=scope)


def test_stable_copy_detects_replacement_even_at_equal_size_and_timestamp(plan):
    import os

    original = Path(plan.archive.path)
    stamp = original.stat()
    data = original.read_bytes()
    signed = confirm(plan, accepted=True)
    with stable_archive(signed) as snapshot:
        assert Path(snapshot) != original
        original.write_bytes(data.replace(b"test", b"swap"))
        os.utime(original, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        assert Path(snapshot).read_bytes() == data
    assert not Path(snapshot).exists()
    assert original.stat().st_size == plan.archive.size
    with pytest.raises(NexusError, match="已变化"), stable_archive(signed):
        pytest.fail("Changed bytes must not reach the upload.")


def test_independent_changes_on_same_page_do_not_cancel_a_batch_but_name_conflicts_do(plan):
    other = ModFile(plan.selection.page.mod_id, "other", "Other")
    for draft in (plan, _update(plan)):
        signed = confirm(draft, accepted=True)
        changed = replace(draft.selection, files=(*draft.selection.files, other))
        recheck(signed, account=draft.account, selection=changed, scope=draft.scope)
    conflict = replace(plan.selection, files=(replace(other, name="TEST"),))
    with pytest.raises(NexusError, match="同名文件 TEST"):
        recheck(confirm(plan, accepted=True), account=plan.account, selection=conflict, scope=plan.scope)
