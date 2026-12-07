# 词典 UX 修复、用语统一与回归对齐

2026-12-07 · Epic `translation-memory` · S14–S18 后续修复 · [实施计划](../../../../plans/translation-memory/plan.md#词典-ux-模式重构计划s14s18已实现)

修复外部测试复现的 3 项交互与数据安全问题，收敛界面术语、禁用不完整导入提交、补齐国际化模板并同步全部相关历史回归测试。

## 变更明细

- **设置页切换语言/工程范围防误删同名主库**（`src/transbridge/ui/settings/dictionary_page.py`）：
  - 在 `DictionarySettingsPage` 增加请求代际号 `_load_generation`、`_loaded_library`、`_loaded_scope` 与 `_pending_refresh`；保留单槽 `ApiWorker` 模型不并发堆叠后台线程。
  - 切换范围（`_on_scope_changed`）时立即清空表格与选中行、禁用主库全部操作按钮并提示加载中；过期读取结果被丢弃，若旧任务仍在运行则在结束时自动触发新范围刷新。
  - `_activate_selected_main`、`_deactivate_main`、`_delete_selected_main` 与 `_append_selected_main` 通过 `_resolve_bound_library()` 绑定至当前表格对应的 `DictionaryLibrary` 分区，并在执行前再次比对范围，消除“显示 A 范围条数、误删 B 范围同名主库”的竞态。
- **「导入并设为启用主库」事务原子化**（`src/transbridge/translation_memory/library.py`、`src/transbridge/application/projects/dictionary_main_import.py`）：
  - `DictionaryLibrary.save()` 新增 `activate_main: bool = False`，在同一 `BEGIN IMMEDIATE` 写事务内完成词条写入、创建主库与启用标记切换。
  - `import_main_library_from_file()` 直接向 `library.save(..., activate_main=request.activate)` 透传取消检查点，提交前取消整笔回滚，避免留下未激活主库残留。
- **不支持的旧版词典弹窗提示与底栏状态收口**（`src/transbridge/translation_memory/library.py`、`src/transbridge/ui/tools/dictionary_lookup.py`、`src/transbridge/ui/settings/dictionary_page.py`）：
  - 新增 `UnsupportedDictionaryFormatError`（继承 `DictionaryLibraryError`），后台记录实际路径与 Schema 细节到日志，向上抛出简洁文案「检测到不支持的词典文件，无法读取。」（不向用户暴露 `Schema v4` 或文件路径）。
  - `CurrentDictionaryView.refresh_scope()` 接入 `worker.error` 与同步异常处理：清空结果并禁用复制按钮、在底部提示栏以 `SemanticState.ERROR` 展示报错，并按范围去重弹出 `QMessageBox.warning`（设置页 `_on_worker_error` 同步处理）；切回有效空分区后清空错误样式并显示「0 条结果」。
- **界面用语统一与交互打磨**（`src/transbridge/translation_memory/library.py`、`src/transbridge/application/projects/dictionary_main_import.py`、`src/transbridge/ui/settings/dictionary_page.py`、`src/transbridge/ui/settings/dictionary_import_dialog.py`、`src/transbridge/ui/shell/dictionary_settings.py`、`src/transbridge/ui/shell/dictionary_commands.py`、`src/transbridge/ui/tools/history_search/window.py`、`src/transbridge/ui/shell/tool_windows.py`、`src/transbridge/ui/shell/action_catalog.py`、`src/transbridge/ui/shell/context_help_topics.py`）：
  - 全界面统一使用「翻译词典 / 个人库 / 主库」，清理「字典库 / 主字典库 / 命名主库 / 主词典库 / 自动沉淀 / 主来源文件」混称。
  - 统一菜单栏与设置页两个自动开关文案（「保存工程时自动存入个人库」「打开文件或新建工程时自动套用词典」）及主库启停文案（「启用主库 / 停用主库」「已启用 / 未启用」「停用主库（仅用个人库）」）。
  - `MainLibraryImportDialog` 随目标语言预填 Strings 语言并在必填项（或插件缺少配对译文）未满足时实时禁用「开始导入」；手动「套用词典」结果弹窗改为分项换行；统一双视图窗口标题对齐为「词典与历史搜索」。
- **国际化模板补齐**（`src/transbridge/ui/i18n/messages.pot`）：
  - 补入新增菜单与设置入口 `msgid`（「词典与历史搜索…」「打开统一搜索窗口，检索当前词典及全部本地历史译文与术语」「翻译词典设置…」「管理翻译词典自动存入、套用与主库」）。

## 回归测试同步与新增

- **修复既有回归断言**：
  - `tests/integration/bootstrap/test_dictionary_profile_binding.py`：按精确匹配（`stage=1`）与跨插件文本回退（`stage=2`）更新阶段预期。
  - `tests/ui/operations/test_fomod_execution_feedback.py`：测试替身显式接收 `_fomod_engine_factory` 新增关键字参数。
  - `tests/ui/test_settings_keyboard_navigation.py`：传入隔离在 `tmp_path` 下的临时 `app_context`，使 Tab / Shift+Tab 实际遍历 `DictionarySettingsPage` 表单控件。
  - `tests/ui/test_translation_reset.py`：保留多选作用域与取消翻译断言，同步右键菜单项中的「查询词典…」。
  - 同步 `tests/test_dictionary_library.py`、`tests/test_fomod_sqlite_dictionary.py`、`tests/ui/test_dictionary_settings_menu.py`、`tests/ui/test_dictionary_commands.py`、`tests/ui/ux/test_current_user_journeys.py` 文案断言。
- **新增 3 项专项回归**：
  - `tests/ui/test_dictionary_settings_page.py`：复现中文（0 条）缓慢读取期间切到法语同名主库（1 条），验证按钮禁用、丢弃旧结果，以及删除弹窗显示 1 条并仅删除法语库。
  - `tests/application/projects/test_dictionary_main_import.py`：验证 `activate=True` 在写事务提交前取消时整笔回滚、无主库/词条残留。
  - `tests/test_translation_memory_gui.py`：验证 Schema v3 旧库打开查词视图时弹出「不支持的词典文件」提示并同步底栏状态，切换有效空分区后清空提示并显示「0 条结果」。

## 验证结果

- **27 个词典 / UI / FOMOD / 键盘导航 / 本地化 / 历史搜索测试模块（沙箱内，`QT_QPA_PLATFORM=offscreen`）**：`.\.venv\Scripts\python.exe -m pytest ...` **388 passed**（50.33s）；随后对微调格式的 `test_dictionary_main_import.py` 与 `test_dictionary_settings_page.py` 单独复跑 **12 passed**（2.38s）。
- **6 个工程存储（依赖 `os.link`）集成测试模块（`BypassSandbox: true`，`QT_QPA_PLATFORM=offscreen`）**：`.\.venv\Scripts\python.exe -m pytest ...` **83 passed**（16.39s）。
- **静态检查、格式化与空白检查**：
  - `.\.venv\Scripts\ruff.exe check src tests`：`All checks passed!`
  - `.\.venv\Scripts\ruff.exe format --check src tests`：`2892 files already formatted`
  - `git -c core.safecrlf=false diff --check`：通过（退出码 0）。
- **未运行项**：未运行全仓 `pytest`。

## 遗留项

无（未执行 `git commit` 与 `git push`）。
