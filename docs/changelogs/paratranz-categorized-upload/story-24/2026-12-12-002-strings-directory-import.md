# S24 修正 Strings 目录导入时的跨表重号

2026-12-12 · [paratranz-categorized-upload 计划 S24](../../../../plans/paratranz-categorized-upload/plan.md) · [FR1.3](../../../requirements.md) · [上次读取与写回修复](2026-10-25-001-bsa-localized-write.md)

## 影响

Dragonborn 的场景名称和法术说明都用编号 148。导入汉化包时，原有代码合并三张表后只按编号取值，导致说明覆盖名称。即使汉化包只收录了说明，场景名称也会被填上说明。

现在只要原文或译文中的编号跨表重复，就在对应表内匹配。缺少表或条目时跳过，保留原文、已有译文和状态。两边都只有一张表包含该编号时，继续按编号匹配，包括多个字段共用同一条原文的情况。

## 文件变更

以下代码路径相对于 `src/transbridge/`。

- 修改 `parser/strings_file/plugin_lookup.py`。用 `from_tables` 同时保留分表数据和旧的 `get(id)` 视图。插件读取和译文导入共用 `get_for_table`，沿用写入器的字段分表规则。
- 修改 `parser/plugin_parser.py` 和 `converter/plugin_entry_metadata.py`。解析时通过 `source_table_hint` 为重号及实际表与默认分表不同的条目记录表后缀和重号标志，复用工程已支持的 `plugin.string_table`。
- 修改 `converter/dsd_metadata.py` 和 `application/io/dsd_projection.py`。将 `DSD_LOCATOR_METADATA` 的定义移至转换层，保留旧导入路径，供重开工程时恢复字段。
- 修改 `converter/translation_import_matching.py`。优先使用原表信息。旧条目按已保存的插件字段和上下文识别跨表引用，已有译文的行也参与判断。修改 `converter/translation_entry_collection.py` 中批量导入方法的说明，沿用原有批量提交机制。
- 修改 `application/io/legacy_migration.py`。按后缀保留三张译文表，沿用原有解码、错误及取消处理。修改 `application/io/translation_import.py` 和 `ui/coordinators/migration_coordinator.py`，两种导入入口都传递来源快照，重开工程缺少原路径时可用保存的插件名查找译文。
- 新增 `tests/contracts/io/test_strings_directory_import.py`，覆盖三表同号、缺项、保护已有译文、旧定位信息、仅保留一行和唯一编号的兼容行为。
- 修改 `tests/contracts/io/test_migration_import.py`，将原来无条件跨表取值的预期拆为同表引用与跨表重号两组。修改 `tests/persistence/v2/test_project_creation_file_options.py`，验证保存并移除测试插件后重开工程，只有一个可见引用时仍能识别重号。

## 验证

在仓库根目录使用现有 uv 环境，Qt 使用 offscreen。扩展回归在系统临时目录运行，以避开沙箱对测试数据库发布和长路径的限制。

```powershell
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider --tb=short tests/contracts/io/test_strings_directory_import.py tests/converter/test_bulk_translation_import.py tests/parser/test_localized_variant_identity.py tests/contracts/io/test_translation_import_policy.py tests/contracts/io/test_migration_import.py
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider --tb=short tests/contracts/io tests/converter tests/parser tests/integration/publish tests/persistence/v2/test_project_creation_file_options.py tests/persistence/project_store/test_source_extraction.py tests/ui/test_binary_eet_sources.py tests/ui/test_legacy_migration_safety.py tests/ui/test_parse_migrations.py tests/ui/test_structured_migration_import.py tests/ui/test_translation_import_dialog.py tests/ui/test_workbench_translation_import.py tests/ui/test_project_source_hydration.py tests/test_dictionary_library.py -m 'not llm' --tb=line -q -rs
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
git -c core.safecrlf=false diff --check
```

定向测试 114 项通过。扩展回归 1,719 项通过、3 项跳过，其中两项缺少可选 EET 样本，一项缺少 Windows 符号链接权限。Ruff 检查、3,184 个文件的格式检查与 Git 差异检查均通过。未运行全仓测试或打包。

使用 `uv run --offline --no-sync --no-cache python -B -` 在内存中将两套汉化分别导入 Dragonborn.esm 的 10,907 条原文。With Light 的 148 号场景显示“快速测试单元”，法术说明单独匹配。蒹葭中文只导入法术说明，场景保留英文原文。两套汉化的其余 10,905 条均与旧的数字匹配结果一致。没有写入游戏、汉化包或用户工程。

## 兼容边界

不需要迁移工程，不追溯修改已保存的译文。若旧工程没有保存表信息，又只剩下一个跨表重号引用，仅凭这一行和单表译文无法还原重号事实，仍沿用唯一编号兼容逻辑。
