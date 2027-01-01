"""Publish a reviewed FOMOD through the real release workflow with both HTTP transports offline."""

from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import pytest

from tests.application.fomod.test_incremental_translation import _archive, _run
from tests.integration.nexus.test_publish_protocol import ADD, FINALISE, LOG, MOD, SyntheticNexus, _open
from transbridge.application.fomod.manifest import FomodManifest
from transbridge.application.fomod.review import ReviewOptions
from transbridge.application.nexus.contracts import NexusError, Selection
from transbridge.application.nexus.fomod import FomodCoverage, build_summary
from transbridge.application.nexus.release_plan import ReleaseMetadata, ReleasePlan, confirm, inspect_archive, preflight
from transbridge.persistence.nexus import ReleaseStore


def _reviewed_archive(root):
    source = _archive(root, "original", ["Private Iron Sword", "Keep this"], ("Blue.esp", "Red.esp"))
    with ZipFile(source, "a") as package:
        package.writestr("fomod/info.xml", "<fomod><Name>Private Treasury</Name></fomod>")
    review = _run(root, source, options=ReviewOptions(review_before_publish=True)).review
    assert review.status == "review" and build_summary(review) is None
    translations = {"Private Iron Sword": "铁剑", "Private Treasury": "宝库"}
    decisions = [
        row.decide("use", translations[row.original]) if row.original in translations else row.decide("keep")
        for row in review.rows
    ]
    result = _run(root, source, options=review.resume(decisions))
    assert result.review.status == "published"
    reviewed = replace(
        result.review,
        images={"preview.png": b"private-image-data"},
        notices=("无法读取预览图 private-preview.png",),
    )
    summary = build_summary(reviewed)
    assert summary is not None
    manifest = FomodManifest.from_dict(json.loads(Path(result.archive_path + ".manifest.json").read_text("utf-8")))
    return inspect_archive(result.archive_path, expected_sha256=manifest.artifact_sha256, fomod=summary)


@pytest.fixture
def reviewed_release(tmp_path):
    archive = _reviewed_archive(tmp_path)
    server = SyntheticNexus(tmp_path, add=True)
    server.archive = Path(archive.path)
    server.content = server.archive.read_bytes()
    # SyntheticNexus checks both the exact PUT bytes and the protocol's mandatory Content-MD5.
    server.digest = hashlib.md5(server.content, usedforsecurity=False).digest()
    service, catalog = _open(server)
    target = catalog.refresh(Selection(catalog.team().items[0].page))
    metadata = ReleaseMetadata(
        "Chinese", "1.1", "optional", description="中文补丁", changelog="补齐对白", summary="新版简介"
    )
    draft = ReleasePlan(catalog.account, target, archive, metadata)
    preview = preflight(draft)
    assert preview.ready
    (warning,) = [item for item in preview.checks if item.check_id == "FOMOD"]
    assert warning.reason == "部分预览图无法读取。"
    assert not server.writes and not server.db.exists()
    return server, service, confirm(draft, accepted=True)


def test_reviewed_package_keeps_coverage_local_across_restart(reviewed_release):
    server, service, plan = reviewed_release
    server.lost_response = LOG
    with patch.object(server, "request", wraps=server.request) as requests:
        interrupted = service.publish(plan)
        assert interrupted.status == "unknown", interrupted.steps
        assert server.writes == ["/uploads", "PUT", FINALISE, ADD, LOG]
        restarted, _ = _open(server)
        checked = restarted.verify(interrupted.release_id)
        assert checked.status == "pending" and server.writes[-1] == LOG
        done = restarted.resume(checked.release_id)
        assert done.status == "done", done.steps
        assert server.writes == ["/uploads", "PUT", FINALISE, ADD, LOG, MOD]

    saved = ReleaseStore(server.db).get(done.release_id).intent.plan()
    assert saved == plan and server.archive.read_bytes() == server.content
    summary = saved.archive.fomod
    assert summary is not None
    assert summary.plugins == FomodCoverage(total=4, translated=2, kept=2, untranslated=0, failed=0)
    assert summary.xml == FomodCoverage(total=1, translated=1, kept=0, untranslated=0, failed=0)
    with ZipFile(server.archive) as package:
        assert set(package.namelist()) == {"Red.esp", "Blue.esp", "fomod/info.xml", "fomod/ModuleConfig.xml"}
        assert "宝库" in package.read("fomod/info.xml").decode("utf-8")
        payload = b"".join(package.read(name) for name in package.namelist())
    # The API must receive neither the sanitized local summary nor raw fields from the review.
    assert requests.called
    sent = repr(requests.call_args_list)
    for token in ("fomod", "plugins", "untranslated", *summary.notices, server.archive.parent.name):
        assert token not in sent
    journal = server.db.read_bytes()
    for private in ("Private Iron Sword", "Private Treasury", "private-image-data", "private-preview.png"):
        assert private not in sent and private.encode() not in journal and private.encode() not in payload


def test_same_size_replacement_after_confirmation_writes_nothing(reviewed_release):
    server, service, plan = reviewed_release
    stamp = server.archive.stat()
    # Rename both ZIP directory entries without changing the length, timestamp or validity of the package.
    server.archive.write_bytes(server.content.replace(b"Blue.esp", b"Gold.esp"))
    os.utime(server.archive, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    changed = inspect_archive(server.archive)
    assert changed.size == plan.archive.size and "Gold.esp" in changed.members
    with pytest.raises(NexusError, match="已变化"):
        service.publish(plan)
    assert not server.writes and not server.db.exists()
