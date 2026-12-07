# 词典 UX 模式重构：分级套用、Schema v4 入库收紧、主库外部导入、设置拆分、统一搜索与 FOMOD 对齐

2026-12-07 · Epic `translation-memory` · S14–S18 · [实施计划](../../../../plans/translation-memory/plan.md#词典-ux-模式重构计划s14s18已完成待收口) · [重构需求](../../../requirements/dictionary-ux-overhaul.md)

打通翻译词典“沉淀—复用—复核—导出—主库管理—查词检索—FOMOD 复用”闭环。

> **破坏性存储变更（Schema v4）**：`libraries.sqlite3` 升级至 Schema v4（`library_records` 新增 `entry_stage INTEGER NOT NULL CHECK (entry_stage IN (1, 3, 5))`）。按已确认边界废除 Schema v1–v3 旧版词典库，拒绝读取且不提供自动迁移，提示重新生成。

## 变更明细

### Story 14：套用分级阶段、入库门槛收紧（Schema v4）与手动弹窗反馈

- **阶段策略拆分**（`src/transbridge/application/io/stage_policy.py`）：`StagePolicy._TM_WRITABLE` 收紧为 `{TRANSLATED (1), CHECKED (3), REVIEWED (5)}`，排除 `QUESTIONABLE (2)`；`StagePolicy._PUBLISH_TRANSLATION` 保持包含 `QUESTIONABLE (2)`，保留“有疑问”译文的预览与导出能力。
- **SQLite Schema v4 与入库过滤**（`src/transbridge/translation_memory/library.py`、`src/transbridge/application/projects/provisioning_sources.py`）：`DictionaryLibrary` 升级至 Schema v4，落盘校验并持久化 `entry_stage ∈ {1, 3, 5}`；Schema v1–v3 旧库显式抛出 `DictionaryLibraryError` 拒绝读取。保存与增量入库统一跳过 `stage=2`，工程改译保存覆盖个人库，清空/降级不删除原有个人库记录。
- **分级套用与静默统计日志**（`src/transbridge/translation_memory/library_matching.py`、`src/transbridge/application/projects/dictionary_apply.py`、`src/transbridge/application/io/open_translation_file.py`、`src/transbridge/application/projects/provisioning_sources.py`、`src/transbridge/smart_assistant/tools/tool_migrator.py`）：按记录精确定位命中（`via == "key"`）填入 `Stage.TRANSLATED (1)`，纯文本兜底命中（`via == "text"`）填入 `Stage.QUESTIONABLE (2)`；仅填充 `stage == 0` 且空译文条目。自动打开与新建工程两条路径保持界面静默，并输出含来源与 `applied / key_hits / text_hits / misses` 的结构化 `INFO` 日志。
- **手动弹窗反馈与说明同步**（`src/transbridge/ui/shell/dictionary_commands.py`、`src/transbridge/smart_assistant/prompts.py`、`src/transbridge/ui/shell/context_help_topics.py`）：菜单「存入词典 / 套用词典」无论成功或失败均在主线程通过 `QMessageBox` 弹窗提示（取消与窗口关闭保护下不弹窗），并同步智能助手提示与 `dictionary` 帮助词条。

### Story 15：具名主库原子删改、所属库浏览契约与外部文件导入

- **存储管理与事务校验**（`src/transbridge/translation_memory/library.py`）：新增 `MainLibrarySummary`、`list_main_summaries()`、`delete_main(name)`（同时清理激活标记）与 `library_entries()`（返回含 `library_name` 的结构化视图，区分 `""` 个人库与具名主库）；`save(..., require_main=True)` 在同一 `BEGIN IMMEDIATE` 写事务内校验目标主库存在，防止解析期间主库被删除后误重建。
- **外部导入用例与取消透传**（新增 `src/transbridge/application/projects/dictionary_main_import.py`，更新 `src/transbridge/application/io/open_translation_file.py`、`translation_import.py`、`migration_import.py`、`xml_translation_import.py`、`legacy_migration.py`）：实现 `MainLibraryImportRequest`、`MainLibraryImportResult` 与 `import_main_library_from_file`；支持原生双语单文件直接读取及 `.esp/.esm/.esl` 插件强制成对配对（基准插件 + 译文来源），按分区语言与 `DEFAULT_STAGE_POLICY` 仅导入有效译文；打通配对解析链路的 `cancellation` 取消透传。
- **进程内变更广播**（新增 `src/transbridge/ui/shell/dictionary_events.py`）：新增 `DictionaryEvents`（`preferences_changed`、`libraries_changed`）及 `dictionary_events()` 单例访问器。

### Story 16：通用设置拆分（「术语库」+「翻译词典」页）与主库管理界面

- **设置分类调整**（`src/transbridge/ui/settings/sections.py`、`src/transbridge/ui/settings/center_layout.py`、`src/transbridge/ui/settings_dialog.py`）：将 `SettingsSection.TERMINOLOGY` 显示名由「术语与词典」调整为「术语库」，在其后新增 `SettingsSection.DICTIONARY`（「翻译词典」）。
- **独立词典设置页与外部导入对话框**（新增 `src/transbridge/ui/settings/dictionary_page.py`、`src/transbridge/ui/settings/dictionary_import_dialog.py`）：实现 `DictionarySettingsPage` 与 `MainLibraryImportDialog`，提供只读分区信息、自动保存/自动套用开关、具名主库列表（条数与激活标记）、切换激活/取消激活、删除二次确认、外部新建/追加导入（插件格式强制配对校验 + `ApiWorker` 后台可取消执行）。
- **菜单同步与快捷跳转**（`src/transbridge/ui/shell/dictionary_settings.py`、`tool_windows.py`、`action_catalog.py`、`menu_builder.py`、`intent_composition.py`、`context_help_topics.py`）：设置页与菜单栏「设置 → 翻译词典」通过 `DictionaryEvents` 双向同步，新增「打开翻译词典设置…」快捷跳转动作，并更新 `general-settings` 帮助词条。

### Story 17：统一只读搜索窗口与工作台查词入口

- **四列词典视图与独立部件**（`src/transbridge/ui/tools/dictionary_results.py`、`src/transbridge/ui/tools/dictionary_lookup.py`）：`DictionaryResultsTable` 新增「所属库」列并支持复制选中译文；将 `DictionaryLookupDialog` 核心能力抽离为可嵌入的 `CurrentDictionaryView`（直读 `library_entries()`、所属库筛选、不区分大小写字面高亮、长句换行、`DictionaryEvents` 订阅刷新）。
- **统一双视图窗口与全异步懒加载**（`src/transbridge/ui/tools/history_search/window.py`、新增 `src/transbridge/ui/tools/history_search/history_view.py`）：拆出 `HistorySearchView` 并由 `HistorySearchWindow` 统一承载「当前词典」与「全部历史与术语」顶部切换；窗口 `__init__` 与切页槽不在 UI 线程同步调用 `index.status()`，改为按需在后台 `QThreadPool` 异步探测 `index.status()` 与 `scopes()`，保持切换「当前词典」与关闭窗口非阻塞。
- **入口收敛与主表格右键查词**（`src/transbridge/ui/shell/action_catalog.py`、`menu_builder.py`、`tool_windows.py`、`context_help_topics.py`、`src/transbridge/ui/workbench/entry_menu.py`、`step2.py`、`src/transbridge/ui/main_window.py`）：「翻译」菜单收敛为统一搜索入口并保留命令搜索别名；主工作台词条表格右键菜单（`build_entry_menu`）与对话编辑器统一呼出「当前词典」视图并预填检索词；更新 `dictionary` 与 `history-search` 帮助词条。

### Story 18：FOMOD 流水线对齐 Schema v4 SQLite 词典精确匹配

- **只读适配层**（新增 `src/transbridge/translation_memory/library_tm_adapter.py`）：新增 `LibraryTranslationMemoryService` 与 `normalize_library_locale`，读取目标分区 Schema v4 SQLite 个人库与当前激活主库，仅返回**同记录定位（`locator`）且原文一致**的 `TmMatchStatus.EXACT` 候选（个人库优先于激活主库，`dictionary:personal` / `dictionary:main:<name>` provenance）；跨记录/跨插件纯文本命中与原文变更不自动套用，遇到 Schema v1–v3 旧库显式报错。
- **FOMOD 定位信息与配置注入**（`src/transbridge/fomod/plugin_publishing.py`、`src/transbridge/fomod/pipeline.py`、`src/transbridge/ui/operations/production.py`、`src/transbridge/ui/tools/fomod/fomod_panel.py`、`src/transbridge/ui/shell/context_help_topics.py`）：`prepare_plugin_source` 附加 `DSD_LOCATOR_METADATA`；正式桌面入口 `build_operation_plan_facade` / `_fomod_engine_factory` 与备用 `FomodPanel._PipelineWorker` 均向 `FomodPipeline` 注入配置中的 `translation_memory_root` 与源/目标语言分区（保留显式 `tm_manager` 注入回归路径），并同步 `fomod` 帮助词条。

## 回归与新增测试文件

- 更新测试：`tests/contracts/io/test_stage_policy.py`、`tests/contracts/io/test_open_translation_file.py`、`tests/test_dictionary_library.py`、`tests/application/projects/test_dictionary_apply.py`、`tests/application/projects/test_dictionary_projection_storage.py`、`tests/smart_assistant/tools/test_dictionary_upload_authority.py`、`tests/test_translation_memory_gui.py`、`tests/ui/test_dictionary_commands.py`、`tests/ui/test_dictionary_settings_menu.py`、`tests/ui/test_project_save_dictionary.py`、`tests/ui/test_command_palette_help.py`、`tests/ui/test_long_text_window_layout.py`、`tests/ui/test_main_window_shell.py`、`tests/ui/tools/test_dictionary_results.py`、`tests/ui/tools/test_history_search_window.py`。
- 新增测试：`tests/application/projects/test_dictionary_main_import.py`、`tests/ui/test_dictionary_settings_page.py`、`tests/test_fomod_sqlite_dictionary.py`。

## 验证结果

在代码与测试最终定稿后，按以下三组执行验证（桌面 UI 用例在 `QT_QPA_PLATFORM=offscreen` 下运行；其中使用 `os.link` 创建工程目录的 `test_project_save_dictionary.py` 与 `test_dictionary_upload_authority.py` 在 Windows 沙箱下受 `WinError 5` 拒绝创建硬链接，因而以脱离沙箱方式复验；未运行全仓 `pytest`）：

- **23 个词典 / UI / FOMOD / 历史搜索测试模块（沙箱内）**：`.\.venv\Scripts\python.exe -m pytest ...` **325 passed**（20.10s），覆盖 `tests/contracts/io/test_stage_policy.py`、`tests/test_dictionary_library.py`、`tests/application/projects/test_dictionary_apply.py`、`tests/application/projects/test_dictionary_projection_storage.py`、`tests/application/projects/test_dictionary_main_import.py`、`tests/contracts/io/test_open_translation_file.py`、`tests/test_translation_memory_gui.py`、`tests/ui/test_dictionary_commands.py`、`tests/ui/test_dictionary_settings_menu.py`、`tests/ui/test_dictionary_settings_page.py`、`tests/ui/test_ui_settings_dialog.py`、`tests/ui/tools/test_dictionary_results.py`、`tests/ui/tools/test_history_search_window.py`、`tests/ui/test_main_window_shell.py`、`tests/ui/test_command_palette_help.py`、`tests/ui/test_long_text_window_layout.py`、`tests/ui/ux/test_current_user_journeys.py`、`tests/test_fomod_sqlite_dictionary.py`、`tests/test_fomod_pipeline.py`、`tests/test_fomod_typed_pipeline.py`、`tests/test_fomod_tm_provenance.py`、`tests/application/fomod/`、`tests/persistence/test_history_search.py`。
- **工程保存词典 UI 测试（`BypassSandbox: true`）**：`.\.venv\Scripts\python.exe -m pytest tests/ui/test_project_save_dictionary.py -q` **7 passed**（6.30s；测试夹具已同步对模态 `QMessageBox.information` / `warning` 打桩，避免离屏模式阻塞）。
- **助手工具权限测试（`BypassSandbox: true`）**：`.\.venv\Scripts\python.exe -m pytest tests/smart_assistant/tools/test_dictionary_upload_authority.py -q` **26 passed**（1.95s）。
- **代码静态检查与格式检查**：
  - `.\.venv\Scripts\ruff.exe check src tests`：通过（`All checks passed!`）。
  - `.\.venv\Scripts\ruff.exe format --check src tests`：通过（`2892 files already formatted`）。
- **工作区空白检查**：`git -c core.safecrlf=false diff --check`：通过。

## 遗留项

无（本阶段未执行 `git commit` 与 `git push`）。
