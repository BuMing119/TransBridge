# H2 工程改名与来源保存一致性

2026-12-12 · [authoritative-project-mutation-closure / S03 来源增删与重开](../../../../plans/authoritative-project-mutation-closure/plan.md) · [SQLite 增量保存约定](../../../../plans/project-storage-redesign/stories/story-03-working-copy-save.md)

## 复现与修复

移除有 3 条词条的唯一来源后改名，旧流程把空来源清单和工作修订写入工程设置，来源表仍保留原数据。后续保存以为工程已经写完，跳过来源同步。重开时显示 0 个来源、3 条词条，且没有未保存标志。

改名现在立即保存名称。来源增删和译文继续留在工作副本，显式保存时由现有 SQLite 事务一起提交。改名失败保留原名，后续保存失败保留已经改好的名称和上次完整保存的来源，待保存改动可以重试。

## 文件变更

- 修改 [active_edit_rules.py](../../../../src/transbridge/application/projects/active_edit_rules.py#L151) 的工程更新准备逻辑。新增 `prepare_project_update`，仅在工程有未保存修改时读取不含版本词条的持久化工程，核对身份和修订，将本次新增、修改或移除的元数据字段应用到该基线。持久化修订只前进一次，写入时仍校验原修订。
- 修改 [lifecycle.py](../../../../src/transbridge/application/projects/lifecycle.py#L664) 的 `commit_project_update`。以实际提交的工程修订更新持久化基准及分页读令牌，保留工作副本修订。保存尚未完成内存确认时返回 `ACTIVE_SAVE_IN_PROGRESS`，避免旧保存回执使分页读取失效。该文件超过 700 行，本次只调整原有提交入口，候选构造放在既有编辑规则模块，生命周期文件净减 7 行。
- 新增 [test_h2_project_rename.py](../../../../tests/persistence/project_store/test_h2_project_rename.py)。7 例覆盖保存重开、改名与来源写入分别失败后的回滚和重试、跨窗口工程与译文冲突、连续变更本地绑定和名称时保留来源替换，以及分页工程仅有未存译文时改名、保存确认期间拒绝改名和确认后重试。

## 验证

首次沙箱运行在临时工程硬链接创建处遇到 WinError 5。获准在沙箱外沿用离线环境重跑后，修复前 4 例中 3 例失败，1 例跨窗口冲突保护通过。分页测试在加入保存中保护前单独复现 `ProjectStorageConflict`。最终专项 7 例通过，以下联合回归 46 例全部通过（含专项），仅有 3 条 SWIG 弃用警告。3 个 Python 文件的 Ruff 检查与格式检查通过，Git 差异检查通过。

```powershell
$env:QT_QPA_PLATFORM='offscreen'
$env:PYTHONDONTWRITEBYTECODE='1'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/persistence/project_store/test_h2_project_rename.py --tb=short
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/persistence/project_store/test_h2_project_rename.py -k paged --tb=short
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider `
    tests/persistence/project_store/test_h2_project_rename.py `
    tests/persistence/v2/test_project_management.py::test_authoritative_rename_updates_project_and_catalog_without_changing_identity `
    tests/persistence/v2/test_project_management.py::test_rename_write_failure_rolls_back_project_and_catalog `
    tests/persistence/v2/test_project_management.py::test_rename_rejects_another_projects_normalized_name `
    tests/persistence/v2/test_project_provisioning.py::test_plugin_pair_roundtrip_and_removal_keeps_source_files `
    tests/persistence/v2/test_workflow_closure_audit.py::test_creating_variant_from_stale_window_preserves_persisted_project_rename `
    tests/persistence/v2/test_workflow_closure_audit.py::test_prepared_variant_switch_preserves_project_update_published_before_commit `
    tests/persistence/v2/test_workflow_closure_audit.py::test_variant_creation_rechecks_revision_at_publication_after_catalog_preflight `
    tests/application/projects/test_lifecycle.py::test_project_update_commits_only_project_and_preserves_dirty_variant `
    tests/application/projects/test_lifecycle.py::test_project_update_failure_rolls_back_without_projection_or_active_change `
    tests/application/projects/test_lifecycle.py::test_save_uses_immutable_revision_capture_and_keeps_later_mutation_dirty `
    tests/application/projects/test_lifecycle.py::test_project_only_dirty_state_saves_without_requiring_an_active_variant `
    tests/application/projects/test_save_projection_cost.py `
    tests/application/projects/test_assistant_binding_undo.py `
    tests/application/projects/test_source_removal.py `
    tests/integration/bootstrap/test_project_result_receipts.py::test_task_merge_on_paged_project_keeps_unselected_ranges_deferred --tb=short
uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/application/projects/active_edit_rules.py src/transbridge/application/projects/lifecycle.py tests/persistence/project_store/test_h2_project_rename.py
uv run --offline --no-sync --no-cache ruff format --check --no-cache src/transbridge/application/projects/active_edit_rules.py src/transbridge/application/projects/lifecycle.py tests/persistence/project_store/test_h2_project_rename.py
git diff --check -- src/transbridge/application/projects/active_edit_rules.py src/transbridge/application/projects/lifecycle.py tests/persistence/project_store/test_h2_project_rename.py
```

## 边界与遗留

未改数据库格式、快照或已有工程数据。未运行全库测试与全库 Ruff，未访问真实服务。修复防止新写入产生上述不一致，已受影响的历史工程不会自动重写。
