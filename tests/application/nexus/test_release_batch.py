# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Stage, confirm and run two independent translation scheme outputs."""

from dataclasses import replace

import pytest

from transbridge.application.nexus.batch import plan_batch, publish_batch
from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusAccount, NexusError, Selection
from transbridge.application.nexus.journal import JournalError, ReleaseIntent, ReleaseRecord, ReleaseStep
from transbridge.application.nexus.release_plan import (
    ReleaseArchive,
    ReleaseMetadata,
    ReleasePlan,
    ReleaseScope,
    confirm,
)


def _plan(scheme, file_id, **edits):
    page = ModPage(11, "42", "同一汉化页面", can_publish=True)
    target = ModFile("42", file_id, "translation") if file_id else None
    versions = (FileVersion(file_id, "old", "1.0"),) if target else ()
    return ReleasePlan(
        NexusAccount(1, "Alice"),
        Selection(page, target, versions),
        ReleaseArchive(f"{scheme}/CN.zip", 10, "f" * 64, ("Test.esp",)),
        ReleaseMetadata("Chinese", "2.0", **edits),
        ReleaseScope(2, "p", 8, "cn", scheme),
    )


def test_same_chain_new_name_and_shared_page_conflicts_precede_any_write():
    same = _plan("one", "101")
    with pytest.raises(NexusError, match="同一文件"):
        plan_batch((same, _plan("two", "101")))
    with pytest.raises(NexusError, match="新文件名"):
        plan_batch((_plan("one", None), _plan("two", None)))
    with pytest.raises(NexusError, match="同一页面"):
        plan_batch((_plan("one", "101", sync_version=True), _plan("two", "102", summary="新")))
    with pytest.raises(NexusError, match="日志重复"):
        plan_batch((_plan("one", "101", changelog="新"), _plan("two", "102", changelog=" 新 ")))
    with pytest.raises(NexusError, match="账号"):
        plan_batch((same, replace(_plan("two", "102"), account=NexusAccount(2, "Alice"))))
    with pytest.raises(NexusError, match="工程"):
        plan_batch((same, replace(_plan("two", "102"), scope=replace(same.scope, project_revision=9))))


def test_batch_requires_every_confirmation_before_publishing_first_file():
    first = confirm(_plan("one", "101"), accepted=True)
    second = confirm(_plan("two", "102"), accepted=True)
    with pytest.raises(NexusError, match="确认"):
        publish_batch((first, replace(second, metadata=first.metadata, archive=first.archive)), pytest.fail)


def test_shared_log_runs_last_once_and_independent_retry_preserves_prior_success():
    one = confirm(_plan("one", "1", changelog="change", sync_version=True), accepted=True)
    two = confirm(_plan("two", "2"), accepted=True)
    seen = []

    def publish(plan):
        seen.append((plan.scope.scheme_id, plan.metadata.changelog))
        if plan is two and len(seen) == 1:
            raise NexusError("目标已变化")
        intent = ReleaseIntent.from_plan(plan)
        return ReleaseRecord("logical", "run", intent, tuple(ReleaseStep(s, "done", 1) for s in intent.steps), 1, 1)

    failed, success = publish_batch((one, two), publish)
    assert failed.plan == two and failed.error == "目标已变化"
    assert success.record.status == "done"
    (retry,) = publish_batch((failed.plan,), publish)
    assert retry.record.status == "done"
    assert seen == [("two", ""), ("one", "change"), ("two", "")]
    seen.clear()
    result = publish_batch((one, two), publish, cancelled=lambda: bool(seen))
    assert len(result) == 1 and seen == [("two", "")]


def test_failed_storage_stops_all_new_writes():
    one = confirm(_plan("one", "1"), accepted=True)
    two = confirm(_plan("two", "2"), accepted=True)

    def offline(plan):
        assert plan is one
        raise JournalError("记录失败")

    first, second = publish_batch((one, two), offline)
    assert first.error == "记录失败" and "未提交" in second.error
