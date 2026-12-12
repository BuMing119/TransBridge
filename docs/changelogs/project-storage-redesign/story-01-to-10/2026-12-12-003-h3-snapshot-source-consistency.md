# H3 工程快照恢复与来源一致性

2026-12-12 · [project-storage-redesign / S08 版本、快照、来源更新与项目包](../../../../plans/project-storage-redesign/plan.md#s08版本快照来源更新与项目包)

## 复现与修复

移除唯一来源后，工作副本已清空条目。此时创建的快照仍从数据库复制原来源，写入的译文状态却为零条。保存工程后恢复该快照，原来源和三条空译文都被写回数据库。

现在，未保存的来源变更会提示先保存工程。仅修改译文、标签或阶段仍可直接创建快照，工程保留未保存状态。来源已在其他窗口更新时，旧窗口会收到重新打开工程的提示。

## 文件变更

- 修改 [models.py](../../../../src/transbridge/application/projects/models.py) 的 `LifecycleSnapshot.capture`。通过工程修订识别待保存的来源变更，覆盖移除配对汉化登记但条目和指纹未变的情况。为命名快照携带预期工程修订，保留自动备份的调用方式。
- 修改 [history.py](../../../../src/transbridge/persistence/project_store/history.py) 的 `write_snapshot`。在同一写事务内复核工程修订、来源命名空间和指纹。按每批 64 条匹配完整条目键并写入，核对实际条目数，包含分页未加载项和删除标记。失败时事务回滚。历史读取不再为缺失状态填入默认译文，`load_snapshot` 同时拒绝缺少对应来源引用的状态。
- 新增 [test_project_snapshot_sources_h3.py](../../../../tests/persistence/v2/test_project_snapshot_sources_h3.py)。11 例覆盖来源增删、移除后改名、原快照与空快照恢复、配对来源、同指纹换源、条目及指纹不匹配、异常历史数据、分页未保存译文和删除标记。失败时核对工作副本、历史列表和数据库原始字节。

## 验证

首次沙箱运行在测试工程创建硬链接时遇到 WinError 5。获准在沙箱外使用离线环境复测，修复前首批 9 例均失败。最终 29 项定向回归全部通过，含 H3 的 11 项及 H2 的 7 项，仅有 3 条 SWIG 弃用警告。3 个 Python 文件的 Ruff 检查与格式检查通过，Git 差异检查通过。

205 条记录的分页用例在修复前触发 206 条涉及 `source_entry` 的 SQL，修复后通过少于 20 条的断言。SQLite 内存库的 `EXPLAIN QUERY PLAN` 确认批量定位使用完整条目键索引，计数按当前来源使用覆盖索引。

```powershell
$env:QT_QPA_PLATFORM='offscreen'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONIOENCODING='utf-8'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/persistence/v2/test_project_snapshot_sources_h3.py --show-capture=no
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider `
    tests/persistence/v2/test_project_snapshot_sources_h3.py `
    tests/persistence/v2/test_project_snapshots.py `
    tests/persistence/project_store/test_h2_project_rename.py `
    tests/application/projects/test_lifecycle.py::test_snapshot_captures_unsaved_variant_without_requiring_a_formal_save `
    tests/application/projects/test_batch_download_sources.py::test_recovery_snapshot_write_failure_keeps_unsaved_state_and_allows_same_window_retry `
    tests/application/projects/test_project_text_encoding.py::test_explicit_source_updates_redecode_all_variants_and_preserve_translations `
    tests/application/projects/test_source_update_plugin.py::test_overwritten_localized_strings_compare_saved_companion_despite_unchanged_plugin_hash `
    tests/integration/bootstrap/test_project_storage_composition.py::test_source_replacement_preserves_variant_independence_and_historical_order `
    tests/persistence/v2/test_source_update_archive.py
uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/application/projects/models.py src/transbridge/persistence/project_store/history.py tests/persistence/v2/test_project_snapshot_sources_h3.py
uv run --offline --no-sync --no-cache ruff format --check --no-cache --diff src/transbridge/application/projects/models.py src/transbridge/persistence/project_store/history.py tests/persistence/v2/test_project_snapshot_sources_h3.py
git --no-optional-locks diff --check -- src/transbridge/application/projects/models.py src/transbridge/persistence/project_store/history.py tests/persistence/v2/test_project_snapshot_sources_h3.py
```

## 兼容性与遗留项

工程格式未变，无需迁移。旧快照缺失的译文无法可靠推断，保留原记录并拒绝恢复。按本次分工未运行全仓测试和全仓 Ruff。
