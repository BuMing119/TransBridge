# H3 恢复配对来源登记和关系

2026-12-12 · [project-storage-redesign / S08 版本、快照、来源更新与项目包](../../../../plans/project-storage-redesign/plan.md#s08版本快照来源更新与项目包) · [H3 首次修复](2026-12-12-003-h3-snapshot-source-consistency.md)

## 复现与修复

原版和已合入基线的汉化插件共用一份来源修订。创建快照后移除汉化登记并保存，再恢复旧快照，原流程仅按修订 ID 判断，报告成功却只恢复译文。重开工程仍有 1 个登记、0 条关系。

现在该场景会在同一事务中备份当前内容并恢复来源登记、配对关系和译文。保存重开后可见原有的 2 个登记和 1 条关系。恢复自动备份可回到移除后的 1 个登记、0 条关系。两次恢复都保留当前工程名称、远端绑定和更新后的来源引用路径。

## 文件变更

- 修改 [models.py](../../../../src/transbridge/application/projects/models.py)。提取 `ActiveProject.project_dirty`，由工程脏状态、快照创建和恢复共用工程修订判断。
- 修改 [snapshots.py](../../../../src/transbridge/application/projects/snapshots.py)。`ProjectSnapshotCommands.restore` 在来源变更尚未保存时提示先保存，防止仅移除配对登记时误走普通译文恢复。
- 修改 [historical_restore.py](../../../../src/transbridge/persistence/project_store/historical_restore.py)。`HistoricalSourceRestore.required` 在实际来源修订一致时再比较规范化后的登记、关系和诊断。复用 `translation_registry` 排除操作路径，按来源和关系标识规范排序。恢复仅合入这些来源字段。旧编码重读快照只在切换实际来源修订时恢复对应的输入输出编码。
- 扩展 [test_project_snapshot_sources_h3.py](../../../../tests/persistence/v2/test_project_snapshot_sources_h3.py)。补充配对登记恢复与备份往返、未保存移除、写入失败回滚和重试、单独关系或诊断变化、登记乱序、旧登记缺失及旧编码快照场景。H3 专项共 19 项。

## 验证

补修前 5 项配对及兼容测试中 3 项失败，2 项通过。进一步验证旧编码对时，单独恢复关系或诊断的 2 项测试复现了覆盖当前编码的问题。修复后 41 项定向回归全部通过，含 H2 的 7 项和离屏 GUI 恢复的 2 项，仅有 3 条 SWIG 弃用警告。H3 涉及的 5 个 Python 文件均通过 Ruff 及格式检查，Git 差异检查通过。

```powershell
$env:QT_QPA_PLATFORM='offscreen'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONIOENCODING='utf-8'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/persistence/v2/test_project_snapshot_sources_h3.py -k "folded or equivalent" --show-capture=no
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/persistence/v2/test_project_snapshot_sources_h3.py -k "registry_only or legacy_restore" --show-capture=no
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider `
    tests/persistence/v2/test_project_snapshot_sources_h3.py `
    tests/persistence/v2/test_project_snapshots.py `
    tests/persistence/project_store/test_h2_project_rename.py `
    tests/application/projects/test_lifecycle.py::test_snapshot_captures_unsaved_variant_without_requiring_a_formal_save `
    tests/application/projects/test_batch_download_sources.py::test_recovery_snapshot_write_failure_keeps_unsaved_state_and_allows_same_window_retry `
    tests/application/projects/test_project_text_encoding.py::test_explicit_source_updates_redecode_all_variants_and_preserve_translations `
    tests/application/projects/test_source_update_plugin.py::test_overwritten_localized_strings_compare_saved_companion_despite_unchanged_plugin_hash `
    tests/integration/bootstrap/test_project_storage_composition.py::test_source_replacement_preserves_variant_independence_and_historical_order `
    tests/persistence/v2/test_source_update_archive.py `
    tests/integration/gui/test_historical_source_restore_recovery.py `
    tests/application/projects/test_source_update_plugin.py::test_folded_plugin_pair_keeps_registration_scope_and_reopens_after_namespace_change
uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/application/projects/models.py src/transbridge/persistence/project_store/history.py tests/persistence/v2/test_project_snapshot_sources_h3.py src/transbridge/persistence/project_store/historical_restore.py src/transbridge/application/projects/snapshots.py
uv run --offline --no-sync --no-cache ruff format --check --no-cache --diff src/transbridge/application/projects/models.py src/transbridge/persistence/project_store/history.py tests/persistence/v2/test_project_snapshot_sources_h3.py src/transbridge/persistence/project_store/historical_restore.py src/transbridge/application/projects/snapshots.py
git --no-optional-locks diff --check -- src/transbridge/application/projects/models.py src/transbridge/persistence/project_store/history.py tests/persistence/v2/test_project_snapshot_sources_h3.py src/transbridge/persistence/project_store/historical_restore.py src/transbridge/application/projects/snapshots.py
```

## 兼容性与遗留项

未改变工程格式。旧快照未记录来源登记且实际来源修订相同时，仍可只恢复译文。若要切换到有来源的历史修订却缺少登记，恢复会停止并保留现场。按分工未运行全仓测试或全仓 Ruff。
