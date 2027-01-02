from __future__ import annotations

import pytest

from tests.contracts.tasks.test_task_center_actions import _history_record, _Navigator, _RecoveryCatalog
from transbridge.application.tasks import (
    InMemoryTaskHistoryPort,
    OwnerRef,
    TaskCenterAction,
    TaskCenterActionError,
    TaskCenterActions,
    TaskHistoryNavigationRegistry,
    TaskNavigationIntent,
    TaskRecoveryAvailability,
    TaskRecoveryIntentRegistry,
    TaskRetryContext,
    TaskRetryError,
    TaskRetryIntentRegistry,
)
from transbridge.bootstrap.composition import build_runtime


class _Preparation(_Navigator):
    def prepare_retry(self, record, _actor):
        return TaskNavigationIntent("feature.prepare", (("run_id", record.run_id),))


def test_real_runtime_preparation_opens_desktop_feature_without_starting_a_run(tmp_path):
    runtime = build_runtime({"persistence_v2_root": tmp_path / "v2", "ui_config_path": tmp_path / "ui.json"})
    try:
        owner = OwnerRef("owner", "gui")
        record = _history_record(owner)
        runtime.use_cases.resolve("task_history").append(record)
        runtime.use_cases.resolve("task_history_navigators").register(record.job_type, _Preparation())
        actions = runtime.use_cases.resolve("task_center_actions")
        item = actions.list_history(owner, retry_context=None)[0]
        assert item.available_actions.retry and item.retry_requires_preparation
        prepared = actions.execute(item, TaskCenterAction.RETRY, owner, retry_context=None)
        assert prepared.job_ref is None and prepared.navigation.target == "feature.prepare"
        assert not runtime.tasks.list(owner)
    finally:
        runtime.close()


@pytest.mark.parametrize("entrypoint", ["smart-assistant", "assistant", "graph"])
def test_retired_entrypoints_allow_history_navigation_but_never_replay(entrypoint):
    owner = OwnerRef("owner", entrypoint, session_id="old-session")
    record = _history_record(owner)
    history = InMemoryTaskHistoryPort()
    history.append(record)
    candidate = TaskRecoveryAvailability(
        "checkpoint", record.run_id, record.owner, record.job_type, record.display_name, 1, True, "recoverable"
    )
    retries = TaskRetryIntentRegistry()
    retries.register(record.job_type, lambda *_: pytest.fail("replayed archived run"))
    recoveries = TaskRecoveryIntentRegistry()
    recoveries.register(record.job_type, lambda *_: pytest.fail("resumed archived checkpoint"))
    navigators = TaskHistoryNavigationRegistry()
    navigators.register(record.job_type, _Preparation())
    actions = TaskCenterActions(history, _RecoveryCatalog((candidate,)), retries, recoveries, navigators)
    context = TaskRetryContext(owner, "project:one", "fingerprint")

    for retry_context in (None, context):
        (item,) = actions.list_history(owner, retry_context=retry_context)
        assert item.available_actions.open_result and item.available_actions.open_log
        assert not item.available_actions.retry and not item.retry_requires_preparation
        with pytest.raises(TaskCenterActionError):
            actions.execute(item, TaskCenterAction.RETRY, owner, retry_context=retry_context)
    (checkpoint,) = actions.list_recovery(owner)
    assert not checkpoint.available_actions.recover
    with pytest.raises(TaskCenterActionError):
        actions.execute(checkpoint, TaskCenterAction.RECOVER, owner, retry_context=None)

    with pytest.raises(TaskCenterActionError):
        actions.validate_preparation(record, owner)
    with pytest.raises(TaskRetryError, match="已停用"):
        retries.retry(record, context)
    with pytest.raises(TaskCenterActionError, match="已停用"):
        recoveries.recover(candidate, owner)
