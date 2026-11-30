# 插件翻译词条强制跳过空白原文

2026-11-30 · [file-io-dialogs S04 / S05](../../../../plans/file-io-dialogs/plan.md)

创建工程、打开文件、助手登记来源以及转换脚本统一使用插件解析器的固定规则。空字符串、空格、制表符或换行组成的原文均跳过，有正文的词条保留原始空白。已有译文是否为空不参与筛选。

## 实现

- `parser/plugin_parser.py` 和新增的 `parser/plugin/_field_locators.py` 按物理字段建立定位、判定同键歧义，再返回非空白词条。仅涉及空字段的冲突不影响登记。解析器的 `language` 及后续参数改为仅限关键字，防止旧位置参数被误解。
- `converter/translation_entry_collection.py` 的插件导入与译文更新移除过滤参数。`converter/translation_entry.py` 清理过期的转换函数引用。`writer/plugin_source.py` 和 `writer/plugin_writer.py` 保留物理字段用于核对定位和保真写回，同时跳过历史空行。
- `application/io/open_file_options.py`、`open_translation_file.py` 与 `legacy_adapters.py` 移除可选过滤。适配器按完整定位集合计算来源身份，在有空白槽位且发生对话投影时保存有效词条的显示编号。`paratranz_classification.py`、`converter/translation_entry_collection_export.py` 及项目的 `source_fields.py` 让工作台和分类脚本可以保留同一套编号。
- `application/io/operation_write.py`、`plugin_write.py`、`plugin_transfer.py`、`plugin_transfer_matching.py` 及 `application/projects/write_inputs.py` 在重新绑定、渲染和跨插件套用时跳过历史空行。未改动的空字段保留插件中的原值。
- `application/projects/prepared_source_results.py`、`persistence/project_provisioning.py`、`saved_project_sources.py` 和 `project_content_migration.py` 清除已退役设置对新登记及快照匹配的影响。SQLite 工程包仍能识别历史字段。已保存的工程行无需批量删除或迁移。
- `ui/shell/project_creation_form.py`、`start_center.py`、`start_center_controller.py`、`ui/workbench/open_file_dialog.py`、`_parse_config_dialog.py`、`source_input_view.py`、`step1.py` 以及 `ui/coordinators/guided_project_coordinator.py`、`parse_coordinator.py` 移除相应控件、信号、草稿状态和单文件或批量参数。
- `smart_assistant/tools/tool_parser.py` 与 `_source_import.py` 移除助手工具参数。传入旧参数时沿用未知参数错误。`fomod/plugin_publishing.py`、脚本 `plugin_to_json.py`、`plugin_eet_to_json.py`、`convert_plugin_to_jsons.py`、`export_esp_preview.py`、`migrate_old_json.py`、`skyrim_translation_recovery/project.py` 和 `demo_workbench_layout.py` 同步移除旧开关或调用。
- 更新需求、解析器与界面说明、分类导出说明，以及建项、工作台与对话编号计划。更新相关解析、工程、写回、归档、脚本、助手及 Qt 回归。打开文件窗口的既有格式断言同步补入已支持的三种独立 Strings 格式。

## 验证

- 用仓库的 `tests/parser/data/sample.esp` 调用 `PluginParser.parse_plugin`、工程创建、保存和重新打开。物理字段 8,745 个，其中 1,253 个为空白，解析与重开工程均得到 7,492 个有效词条。
- 使用 Qt 离屏渲染创建工程页，在 960 × 720 窗口中确认旧开关已移除，底部创建按钮可见。
- 转换脚本的迁移回归还覆盖一个旧调用错误。`migrate_old_json.py` 现从插件的原生词条定位读取索引，跳过相邻的空白回复后仍能迁移编号为 2 的译文。
- 合并回归共 2,264 项通过，4 项跳过。两项依赖可选的本地 EET 样本，两项需要 Windows 符号链接权限。以下为 PowerShell 复验命令。

```powershell
uv run --offline --no-sync --no-cache pytest `
    tests/parser tests/writer tests/converter tests/scripts tests/integration/publish tests/contracts/io `
    tests/application/projects tests/application/fomod tests/application/test_dialogue_loading.py `
    tests/paratranz/test_dialogue_order_file_retry.py tests/persistence/project_store/test_archive.py `
    tests/persistence/project_store/test_source_extraction.py tests/persistence/test_source_artifact_store.py `
    tests/smart_assistant/tools/test_file_import_parity.py `
    tests/smart_assistant/tools/test_source_import_authority.py `
    tests/smart_assistant/tools/test_safe_write_back.py tests/ui/test_project_creation_form.py `
    tests/ui/test_start_center_draft_focus.py tests/ui/test_start_center_multi_plugin.py `
    tests/ui/test_open_file_dialog.py tests/ui/test_open_file_workflow.py tests/ui/test_guided_file_options.py `
    tests/ui/test_parse_hydration_authority.py tests/ui/test_notification_recovery.py `
    tests/ui/test_parse_migrations.py tests/ui/test_binary_eet_sources.py `
    tests/ui/test_workbench_dialogue_reading_order.py tests/ui/test_main_window_coordinators.py `
    -q -rs
```

- 最终写回专项 `uv run --offline --no-sync --no-cache pytest tests/parser/test_original_match_plugin.py tests/writer/test_plugin_writer.py -q` 通过 22 项。迁移专项 `uv run --offline --no-sync --no-cache pytest tests/scripts/test_migrate_old_json.py -q` 通过 1 项。
- `uv run --offline --no-sync --no-cache ruff check src tests`、`uv run --offline --no-sync --no-cache ruff format --check src tests` 及 `git diff --check` 均通过。两个命令行脚本的 `--help` 已复核。未运行全仓 pytest。
