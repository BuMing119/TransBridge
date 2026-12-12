# H3 恢复前核对快照登记与来源修订

2026-12-12 · [project-storage-redesign / S08 版本、快照、来源更新与项目包](../../../../plans/project-storage-redesign/plan.md#s08版本快照来源更新与项目包) · [配对来源恢复记录](2026-12-12-004-h3-folded-source-restore.md)

## 变更

- 修改 [historical_restore.py](../../../../src/transbridge/persistence/project_store/historical_restore.py)。`_restore_registry` 在写入恢复前备份之前，复用 `authoritative_baseline_sources` 归并登记，按 `source_content_identity` 核对实际来源数量、命名空间和指纹。共享命名空间可能让旧读取逻辑推断出配对，恢复写入时还需确认被归并的登记与明确记录的折叠关系一致。`required` 对完全缺省登记且实际来源相同的旧快照保留纯译文恢复。
- 扩展 [test_project_snapshot_sources_h3.py](../../../../tests/persistence/v2/test_project_snapshot_sources_h3.py)。新增 1 个参数化用例，覆盖显式空登记、移除配对关系、命名空间不符及指纹不符。四种场景均检查恢复被拒绝、活动工作副本和快照列表保持原状、数据库字节不变。

## 验证

修复前新增 4 例均复现错误成功。仅核对归并结果时，删除关系的用例仍失败。补上显式关系校验后，H3 专项 23 例及其他相关 22 例全部通过，只有 3 条 SWIG 弃用警告。H3 的 5 个 Python 文件均通过 Ruff 及格式检查，Git 差异检查通过。

```powershell
$env:QT_QPA_PLATFORM='offscreen'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONIOENCODING='utf-8'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/persistence/v2/test_project_snapshot_sources_h3.py -k registry_must_match --show-capture=no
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

工程格式未变，不自动改写矛盾的旧快照。未运行全仓测试或全仓 Ruff。
