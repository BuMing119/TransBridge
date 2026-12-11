# 主库配对导入校验与 FOMOD 词典快照

2026-12-11 · [翻译词典计划](../../../../plans/translation-memory/plan.md) · [S14 入库规则](../../../../plans/translation-memory/stories/story-14-apply-stages-write-gate-feedback.md) · [S15 主库导入](../../../../plans/translation-memory/stories/story-15-main-library-storage-and-import.md) · [S16 设置页](../../../../plans/translation-memory/stories/story-16-settings-dictionary-page-and-main-ui.md) · [S18 FOMOD](../../../../plans/translation-memory/stories/story-18-fomod-sqlite-dictionary-alignment.md)

## S14、S15　按配对文件的原文和状态筛选译文

同一条 ParaTranz 译文直接导入时会被拒绝，配对插件后却可能从 stage 0 变成 stage 1。另一个样本中，旧译文的键与新版插件一致，但原文已经改变。两种情况下，错误译文都能进入主库并被 FOMOD 自动写回。

- 修改 `src/transbridge/application/projects/dictionary_main_import.py`。仅在主库导入入口为 `prepare_open_file` 启用 `for_main_library`，普通工程迁移沿用原有规则。
- 修改 `src/transbridge/application/io/open_translation_file.py`。打开来源时将主库选项传给配对译文导入。
- 修改 `src/transbridge/application/io/translation_import.py`。`prepare_translation_import` 将该选项传给迁移解析，Strings 目录仍使用原有导入流程。
- 修改 `src/transbridge/application/io/migration_import.py`。`prepare_migration_import` 在迁移转换状态之前调用 `StagePolicy.allows_tm_write`，仅接受 stage 1、3、5 的非空译文。`_map_to_target` 对提供原文的记录核对原文，静默跳过不匹配项。已翻译插件和未提供原文的 DSD 记录保留原有定位规则。整批无合格译文时沿用原有阻断，不创建空库。
- 扩展 `tests/application/projects/test_dictionary_main_import.py`，覆盖混合状态、同键旧原文、整批被过滤及同一 DSD 文件中有无原文两种记录。

## S16　导入窗口使用工程的读取设置

- 修改 `src/transbridge/ui/settings/dictionary_import_dialog.py`。`MainLibraryImportDialog` 打开时通过 `context_text_encodings` 取得工程设置，无工程时使用全局默认值。新建主库的语言分区和文件读取参数使用同一份设置，追加时保留已选主库。Strings 语言默认跟随目标语言，允许手动覆盖，留空时回退到该目标语言。
- 修改 `src/transbridge/ui/settings/dictionary_page.py`。新建和追加入口在读取导入设置失败时显示具体错误，避免打开参数不完整的窗口。
- 扩展 `tests/ui/test_dictionary_settings_page.py`，覆盖日语 CP932 到法语的工程、新建和追加期间设置变化、Strings 手动覆盖与清空，以及无工程时采用全局设置。

## S18　同一次打包共用词典索引

- 修改 `src/transbridge/fomod/pipeline.py`。`_translate_plugins` 首次使用 SQLite 词典时加载一次快照，各插件仍独立绑定词条和插件名。任务结束后不复用该快照，下次运行会读取最新的启用主库。
- 修改 `src/transbridge/translation_memory/library_tm_adapter.py`。新增 `LibrarySnapshot.load`，一次读取个人库、启用主库及其名称并建立索引。`LibraryTranslationMemoryService` 既能接收快照，也兼容直接传入词典的调用。
- 修改 `src/transbridge/translation_memory/library_matching.py`。提取 `lookup_exact` 和共享的精确匹配逻辑。FOMOD 关闭纯文本索引，保留个人库优先规则。常规词典查询保留文本回退。
- 扩展 `tests/test_fomod_sqlite_dictionary.py`。首次读取 A 库后切换至 B 库，连续两次打包并回读两个插件。第一包全部使用 A 库，第二包全部使用 B 库，每次任务各读取一次。

## 验证

- `uv run --offline --no-sync --no-cache pytest tests/application/projects/test_dictionary_main_import.py tests/test_fomod_sqlite_dictionary.py tests/contracts/io/test_translation_import_policy.py -q --tb=line -p no:cacheprovider` 在首轮修复后通过 61 项。
- 使用临时插件和 ParaTranz JSON 再次验证导入与打包。单独提供同键旧原文、stage 0 或 stage 2 时均未建库。正常的 stage 1 译文可入库，并从输出插件回读成功。
- 与[术语草稿筛选栏修复](../../terminology-workbench-ux-overhaul/story-01-to-03/2026-12-11-003-draft-filter-wrapping.md)联合回归。首次 1,440 项中 1,439 项通过，1 项分页断言失败。相关五个测试文件复跑 61 项通过。补入无工程设置用例后，按下列命令复跑，**1,441 项全部通过**，8 条警告。各轮结果有重叠。

<details>
<summary>最终联合回归命令（PowerShell）</summary>

```powershell
uv run --offline --no-sync --no-cache pytest tests/contracts/io `
  tests/application/projects/test_dictionary_apply.py `
  tests/application/projects/test_dictionary_main_import.py `
  tests/application/projects/test_dictionary_projection_storage.py `
  tests/application/terminology_profiles/test_dictionary_projection.py `
  tests/config/test_dictionary_preferences.py tests/converter/test_bulk_translation_import.py `
  tests/converter/test_native_dsd_roundtrip.py tests/converter/test_original_match_dsd_roundtrip.py `
  tests/integration/bootstrap/test_dictionary_profile_binding.py tests/parser/test_plugin_dsd_indices.py `
  tests/smart_assistant/tools/test_dictionary_upload_authority.py tests/test_dictionary_library.py `
  tests/test_fomod.py tests/test_fomod_archive_policy.py tests/test_fomod_pipeline.py `
  tests/test_fomod_sqlite_dictionary.py tests/test_fomod_staging_publish.py `
  tests/test_fomod_tm_provenance.py tests/test_fomod_typed_pipeline.py `
  tests/test_fomod_xml_resource_fidelity.py tests/test_translation_memory.py `
  tests/test_translation_memory_gui.py tests/ui/operations/test_fomod_execution_feedback.py `
  tests/ui/test_dictionary_commands.py tests/ui/test_dictionary_save_changes.py `
  tests/ui/test_dictionary_settings_menu.py tests/ui/test_dictionary_settings_page.py `
  tests/ui/test_fomod_journey.py tests/ui/test_project_save_dictionary.py `
  tests/ui/test_selected_layout_shift.py tests/ui/test_structured_migration_import.py `
  tests/ui/test_translation_import_dialog.py tests/ui/test_workbench_translation_import.py `
  tests/ui/tools/test_dictionary_results.py tests/ui/tools/test_fomod_form_flow.py `
  tests/ui/tools/test_fomod_theme_migration.py tests/ui/tools/terminology `
  -q --tb=line -p no:cacheprovider -rs --disable-warnings
```

</details>

以下检查均通过。模块审计仍列出 61 条体量复审提示。

```powershell
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
uv run --offline --no-sync --no-cache python -B scripts/audit_modularity.py
uv run --offline --no-sync --no-cache python -B scripts/audit_ui_foundation.py --check
git -c core.safecrlf=false diff --check
```

## 范围与遗留

本次未更改发布覆盖策略、个人库优先规则或 SQLite 表结构。新规则只作用于后续导入，未清理已有词典数据。修复后未重跑全仓 pytest。分页复测情况见术语工作台记录。
