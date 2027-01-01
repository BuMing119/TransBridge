# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Template expansion and aggregate-only changelog drafts."""

from dataclasses import replace

import pytest

from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusAccount, NexusError, Selection
from transbridge.application.nexus.journal import ReleaseIntent, ReleaseRecord, ReleaseStep
from transbridge.application.nexus.release_plan import ReleaseArchive, ReleaseMetadata, ReleasePlan, ReleaseScope
from transbridge.application.nexus.release_text import (
    MigrationCounts,
    changelog_draft,
    description_diff,
    render_description,
)
from transbridge.application.projects.nexus_binding import NexusAdaptation
from transbridge.application.projects.source_update_models import BatchSourceUpdatePreview, SourceUpdateDifference

PAGE = ModPage(1, "3", "汉化", "Alice", description="[b]旧版[/b]")
FIELDS = ReleaseMetadata("CN", "2.0", description="简体中文")


def test_bbcode_rendering_allows_only_declared_variables_and_shows_original():
    text = render_description("[b]$mod[/b] ${name}.$version / $author / $description $$", PAGE, FIELDS)
    assert text == "[b]汉化[/b] CN.2.0 / Alice / 简体中文 $"
    diff = description_diff(PAGE, text)
    assert "-[b]旧版[/b]" in diff and f"+{text}" in diff
    assert description_diff(PAGE, PAGE.description) == ""
    for template in ("", "  ", "$unknown", "${author.secret}", "$"):
        with pytest.raises(NexusError):
            render_description(template, PAGE, FIELDS)
    with pytest.raises(NexusError, match="无法读取"):
        description_diff(replace(PAGE, description=None), text)


def test_only_the_committed_scope_contributes_migration_counts_and_no_paths():
    plan = ReleasePlan(
        NexusAccount(1, "Alice"),
        Selection(PAGE),
        ReleaseArchive("hidden.zip", 1, "f" * 64, ("A.esp", "B.esp")),
        FIELDS,
        ReleaseScope(project_id="p", source_ids=("a", "b"), review=1, adapted_versions=(("a", "12"), ("b", "12"))),
    )
    row = SourceUpdateDifference("secret", "private", "private", 2, 1, 10, 4, 1, 1)
    preview = BatchSourceUpdatePreview("token", 3, (row, row), NexusAdaptation(1, "3", "2", "12", "1.1", ("a", "b")))
    migration = MigrationCounts.committed("p", ("b", "a"), preview)
    text = changelog_draft(plan, migration)
    assert "新增 4" in text and "修改 8" in text and "移除 2" in text and "1 条待复核" in text
    assert "未翻译" not in text and "已完成" not in text
    assert all(word not in text for word in ("secret", "private", "hidden", "token"))
    assert text == changelog_draft(plan, migration)
    assert "原版更新" not in changelog_draft(plan)
    assert "原版更新" not in changelog_draft(plan, replace(migration, project_id="other"))
    assert "原版更新" not in changelog_draft(plan, replace(migration, source_ids=("a",)))
    assert "原版更新" not in changelog_draft(plan, replace(migration, version_id="13"))


def test_archive_change_requires_a_confirmed_record_for_the_same_target_and_scheme():
    page = replace(PAGE, can_publish=True)
    plan = ReleasePlan(
        NexusAccount(1, "Alice"),
        Selection(page, ModFile("3", "4", "file"), (FileVersion("4", "5", "1.0"),)),
        ReleaseArchive("hidden.zip", 10, "a" * 64, ("Test.esp", "New.bsa")),
        FIELDS,
        ReleaseScope(project_id="p", scheme_id="A"),
    )
    previous = replace(
        plan,
        selection=Selection(page),
        metadata=replace(FIELDS, version="1.0"),
        archive=ReleaseArchive("private.zip", 10, "b" * 64, ("Test.esp", "Old.bsa")),
    )
    entry = ReleaseRecord(
        "id",
        "run",
        ReleaseIntent.from_plan(previous),
        (ReleaseStep("file", "done", 2),),
        1,
        2,
        file_id="4",
        version_id="5",
    )
    text = changelog_draft(plan, records=(entry,))
    assert "1.0" in text and "包内新增 1" in text and "移除 1" in text
    assert "private" not in text and "Old.bsa" not in text
    for invalid in (
        replace(entry, steps=(ReleaseStep("file", "unknown", 2),)),
        replace(entry, version_id="6"),
        replace(entry, intent=ReleaseIntent.from_plan(replace(previous, scope=replace(plan.scope, scheme_id="B")))),
        replace(entry, intent=ReleaseIntent.from_plan(replace(previous, account=NexusAccount(3, "Alice")))),
    ):
        assert "包内新增" not in changelog_draft(plan, records=(invalid,))


def test_human_diff_omits_file_headers_and_keeps_user_punctuation():
    page = replace(PAGE, description="---版本说明\n@@ 标题")
    diff = description_diff(page, "+++新增功能\n@@ 标题")
    assert diff.splitlines() == ["----版本说明", "++++新增功能", " @@ 标题"]
