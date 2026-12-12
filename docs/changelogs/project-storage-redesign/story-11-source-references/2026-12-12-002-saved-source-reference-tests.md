# H4 工程重开与来源路径引用的回归测试

2026-12-12 · [project-storage-redesign / S11](../../../../plans/project-storage-redesign/plan.md) · [FR32.3](../../../requirements/project-storage-redesign.md) · [ADR-054](../../../adr/054-project-storage-and-independent-tasks.md)

## 变更

修改 [test_saved_project_sources.py](../../../../tests/persistence/v2/test_saved_project_sources.py) 中的 `test_restart_and_variant_switch_use_saved_hydration_without_live_reads`。原文件被改写或删除时，重开工程和切换版本均已成功，但旧断言要求整个 SQLite 文件不含来源路径，与 FR32.3 要求保留路径引用冲突。

- 重开时直接检查来源登记的 `location` 为空、`reference_location` 保留原路径，避免 Windows 路径在 `repr` 中转义导致漏检。
- 切换版本后通过 `ProjectStore.sources()` 核对 `reference_path`，替代扫描数据库字节。保留对原文件解析次数为零、词条一致和两个版本均存在的检查。

生产代码和工程格式未变，无需迁移。

## 验证

```powershell
uv run --offline --no-sync --no-cache pytest tests/persistence/v2/test_saved_project_sources.py -q --tb=short
uv run --offline --no-sync --no-cache pytest tests/persistence/v2/test_saved_project_sources.py tests/persistence/project_store/test_source_extraction.py tests/persistence/project_store/test_source_references.py tests/integration/bootstrap/test_project_source_reference_lifecycle.py tests/integration/bootstrap/test_pending_source_references.py -q --tb=short
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
git diff --check
```

聚焦测试从 2 项失败、1 项通过变为 3 项通过。含上述用例的相关回归共 19 项通过，出现 3 条 SWIG 弃用警告。Ruff 检查、3177 个文件的格式检查及差异检查通过。此次仅调整测试，未运行全仓 pytest。

## 遗留项

无。
