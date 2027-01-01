"""Only the installer accepted in the FOMOD result view may carry its review into a release."""

from dataclasses import replace
from zipfile import ZipFile

import pytest

from tests.ui.nexus.test_release_dialog import _prepare, release as release_fixture
from transbridge.application.fomod.review import ReviewReport, ReviewRow
from transbridge.application.io.publish import OsPublishFilesystem
from transbridge.application.nexus.contracts import NexusAccount
from transbridge.application.nexus.fomod import build_summary

release = release_fixture


@pytest.fixture
def installer(tmp_path):
    path = tmp_path / "蓝山.zip"
    with ZipFile(path, "w") as data:
        data.writestr("fomod/ModuleConfig.xml", "<config><moduleName>蓝山</moduleName></config>")
    row = ReviewRow("1", "xml", "fomod/ModuleConfig.xml", "Mountain", "蓝山", "manual")
    summary = build_summary(ReviewReport(rows=(row,), status="published", scope="xml"))
    assert summary is not None
    return path, {"expected_sha256": OsPublishFilesystem().fingerprint(str(path)).sha256, "fomod": summary}


def test_only_the_latest_archive_selection_can_supply_review_information(release, installer):
    _prepare(release)
    path, options = installer
    page = release.page
    page.set_archive(path, **options)
    assert page._plan() is None and not page._review.isEnabled()
    page.set_archive(path)
    release.jobs.deliver(1)
    release.jobs.deliver()
    assert page._plan().archive.fomod is None
    page.set_archive(path, **options)
    release.jobs.deliver()
    assert page._plan().archive.fomod == options["fomod"]
    page.set_archive(release.archive)
    release.jobs.deliver()
    assert page._plan().archive.fomod is None and not release.service.writes


@pytest.mark.parametrize("already_checked", [True, False])
def test_signing_in_rechecks_the_offline_installer_without_inheriting_any_release_target(
    release, installer, already_checked
):
    path, options = installer
    page = release.page
    release.config.account = None
    page.reset()
    page.set_archive(path, **options)
    if already_checked:
        release.jobs.deliver()
    release.config.account = NexusAccount(2, "Author")
    release.scope = replace(release.scope, generation=2)
    page.reset()
    if not already_checked:
        release.jobs.deliver()
    assert page._archive is None and page._plan() is None
    release.jobs.deliver()
    assert page._archive.fomod == options["fomod"] and page._origin.generation == 2
    assert page._selection is None and not page._review.isVisible()
    release.config.account = NexusAccount(3, "Other")
    release.scope = replace(release.scope, generation=3)
    page.reset()
    assert page._archive is None and not release.jobs.pending and not release.service.writes


def test_replacement_during_sign_in_drops_the_old_review_and_the_file(release, installer):
    path, options = installer
    page = release.page
    release.config.account = None
    page.reset()
    page.set_archive(path, **options)
    release.jobs.deliver()
    assert page._archive.fomod is not None
    path.write_bytes(release.archive.read_bytes())
    release.config.account = NexusAccount(2, "Author")
    page.reset()
    release.jobs.deliver()
    assert page._archive is None and not page._review.isEnabled()
    assert "FOMOD" in page._inputs.archive_info.text()
    assert not release.service.writes


def test_installer_cannot_inherit_a_project_export_or_a_missing_fingerprint(release, installer):
    _prepare(release)
    path, options = installer
    page = release.page
    page.set_archive(path, release.scope, **options)
    assert not release.jobs.pending and page._plan() is None
    assert "工程" in page._inputs.archive_info.text()
    page.set_archive(path, fomod=options["fomod"])
    release.jobs.deliver()
    assert page._plan() is None and not page._review.isEnabled()
    assert "FOMOD" in page._inputs.archive_info.text()
    assert not release.service.writes
