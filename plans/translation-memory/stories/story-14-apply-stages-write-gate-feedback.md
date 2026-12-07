# Story 14：套用分级阶段、入库门槛收紧（Schema v4）与手动弹窗反馈

- **所属 Plan**: [translation-memory 计划](../plan.md#story-14套用分级阶段入库门槛收紧schema-v4与手动弹窗反馈)
- **状态**: 已实现（2026-12-07） · [交付记录](../../../docs/changelogs/translation-memory/story-14-to-18/2026-12-07-001-dictionary-ux-overhaul.md)
- **对应需求**: [D-1](../../../docs/requirements/dictionary-ux-overhaul.md#d-1词典套用的分级阶段语义路线-a)、[D-2](../../../docs/requirements/dictionary-ux-overhaul.md#d-2词典入库门槛schema-v4-与个人库更新契约)、[D-3](../../../docs/requirements/dictionary-ux-overhaul.md#d-3自动静默与手动弹窗的分层反馈)

## 目标与原始验收标准

打通“词典套用 → 复核/导出 → 排除有疑问入库（Schema v4 存储证明）→ 自动静默写日志 / 手动弹窗反馈”的核心闭环：
- [x] `StagePolicy._TM_WRITABLE` 改为 `{TRANSLATED, CHECKED, REVIEWED}`（排除 `QUESTIONABLE`），`StagePolicy._PUBLISH_TRANSLATION` 保持包含 `QUESTIONABLE`；`StagePolicy.allows_tm_write` 对 `stage=2` 返回 `False`。
- [x] `DictionaryLibrary` 升级至 Schema v4（`library_records` 新增 `entry_stage INTEGER NOT NULL CHECK (entry_stage IN (1, 3, 5))`）；废除并拒绝读取 Schema v1–v3 旧库。
- [x] `prepare_library_application`、`apply_open_file_dictionary`、`_apply_initial_dictionary` 与助手 `apply_dictionary` 统一实现：`via == "key"` 设为 `Stage.TRANSLATED (1)`，`via == "text"` 设为 `Stage.QUESTIONABLE (2)`；非 `stage=0` 或非空译文继续跳过。
- [x] `apply_open_file_dictionary` 与 `_apply_initial_dictionary` 两条自动套用路径保持界面静默，并向应用日志记录来源与 `applied / key_hits / text_hits / misses` 统计。
- [x] `DictionaryLibrary.save` / `save_revision`、`TranslationMemoryManager.save_from_collection`、`SavedDictionarySource`、`save_dictionary` 均跳过 `stage=2`；工程改译保存更新个人库，清空（取消翻译）或降级（标为有疑问）保存不删除个人库原有记录。
- [x] `DictionaryCommands`（菜单「存入词典 / 套用词典」）成功与失败均通过 `QMessageBox` 弹窗提示（含写入条数或填入/精确/文本/未命中统计与警告）；取消或主窗关闭时不弹窗。
- [x] 同步 `context_help_topics.py` 中 `dictionary` 词条关于套用阶段、入库范围与手动反馈的说明，并更新相关契约、应用、助手与 UI 回归测试。

## 前置依赖与受影响调用方

- **前置依赖**：无。
- **受影响调用方**：
  - `StagePolicy`：`translation_memory/library.py`（`_collect_records`）、`translation_memory/manager.py`（`save_from_collection` / `apply_to_collection`）、`translation_memory/service.py`、`application/io/` 与 `writer/` 所有发布适配器（`StageOperation.PUBLISH`）。
  - `DictionaryLibrary`：`dictionary_apply.py`、`dictionary_settings.py`、`dictionary_lookup.py`、`bootstrap/history_search.py`（`iter_library_history`）、`saved_dictionary.py`。
  - `prepare_library_application`：`open_translation_file.py::apply_open_file_dictionary`（被 `OpenFileCoordinator`、`ParseCoordinator`、助手 `_source_import.py` 调用）、`provisioning_sources.py::_apply_initial_dictionary`、`smart_assistant/tools/_dictionary_application.py::apply_dictionary`。
  - `DictionaryCommands`：菜单「翻译 → 存入词典 / 套用词典」及命令搜索 `IntentId.TRANSLATION_DICTIONARY_SAVE` / `IntentId.TRANSLATION_DICTIONARY_APPLY`。

## 数据流与关键状态转换

```text
词典命中 (Schema v4, entry_stage ∈ {1, 3, 5})
  ├─ via == "key"  ──► 写入译文 + Stage.TRANSLATED (1)   ──► 可直接导出；AI初译跳过；Ctrl+S 可入库
  └─ via == "text" ──► 写入译文 + Stage.QUESTIONABLE (2) ──► 可直接导出；AI初译跳过；Ctrl+S 不回写个人库
                                                                  │
                                                       人工复核改为 stage=1 ──► Ctrl+S 沉淀进个人库
```

## 关键接口与数据结构

1. **`src/transbridge/application/io/stage_policy.py`**：
   - `StagePolicy._TM_WRITABLE = frozenset({Stage.TRANSLATED, Stage.CHECKED, Stage.REVIEWED})`
   - `StagePolicy._PUBLISH_TRANSLATION = frozenset({Stage.TRANSLATED, Stage.QUESTIONABLE, Stage.CHECKED, Stage.REVIEWED})`（**禁止继续别名指向 `_TM_WRITABLE`**）。

2. **`src/transbridge/translation_memory/library.py` & `library_matching.py`（Schema v4 升级）**：
   - `_SCHEMA_VERSION = 4`；`_database(...)` 检查 `application_id != _APPLICATION_ID or version != _SCHEMA_VERSION` 时直接抛出 `DictionaryLibraryError(f"不支持的翻译字典库格式：{path}")`，**移除 v1–v3 迁移分支（旧库废除）**；
   - `_SCHEMA` 合并 `saved_source_checkpoints` 为建库初始 DDL，且 `library_records` 新增 `entry_stage INTEGER NOT NULL CHECK (entry_stage IN (1, 3, 5))`（共 16 列，`PRIMARY KEY` 不变）；
   - `_UPSERT_RECORD` 同步写入并比较 `entry_stage`；
   - `LibraryRecord` 新增末位字段 `entry_stage: int = 1`，`LibraryRecord.from_entry(...)` 显式读取并校验 `Stage.from_value(entry.stage)` 在 `{1, 3, 5}` 内；
   - `_active_records()`、`_collect_records()` 等读取/写入 SQL 同步包含 `entry_stage`。

3. **`src/transbridge/application/projects/dictionary_apply.py`**：
   - `prepare_library_application(..., mod_file_id, plugin_scope=None) -> DictionaryApplication`：`states[entry.identity] = (translation, Stage.TRANSLATED.value if via == "key" else Stage.QUESTIONABLE.value)`。

4. **`src/transbridge/application/io/open_translation_file.py` & `src/transbridge/application/projects/provisioning_sources.py`**：
   - `apply_open_file_dictionary(collection, library, mod_file_id, *, plugin_scope=None)`：根据 `plan.states` 同时替换 `translation` 与 `stage`（`replace(entry, translation=state[0], stage=state[1])`），并向模块 logger 输出 `INFO` 结构化日志（`mod_file_id`、`applied`、`key_hits`、`text_hits`、`misses`）；
   - `provisioning_sources.py::_apply_initial_dictionary`：消费 `plan.states` 后，向模块 logger 输出 `INFO` 结构化日志（来源位置、`applied`、`key_hits`、`text_hits`、`misses`）。

5. **`src/transbridge/ui/shell/dictionary_commands.py`**：
   - `DictionaryCommands` 连接 `worker.error` 与 `_result(result: ToolResult)`：在主线程未被取消且未关闭时通过 `QMessageBox` 弹窗反馈成功/警告/失败。

## 依赖有序的实现步骤

1. **拆分 `StagePolicy` 并升级 `DictionaryLibrary` 至 Schema v4**
   - 文件：`src/transbridge/application/io/stage_policy.py`、`src/transbridge/translation_memory/library.py`、`src/transbridge/translation_memory/library_matching.py`
   - 变更：
     - 将 `_TM_WRITABLE` 移出 `Stage.QUESTIONABLE`，独立定义 `_PUBLISH_TRANSLATION` 保留 `Stage.QUESTIONABLE`；
     - `_SCHEMA_VERSION` 升至 `4`，`library_records` 增加 `entry_stage INTEGER NOT NULL CHECK (entry_stage IN (1, 3, 5))`，并将 `saved_source_checkpoints` 并入初始 `_SCHEMA`；`_database()` 遇到 `version != 4` 的旧库直接抛出 `DictionaryLibraryError`。
   - 边界：核对 `tests/test_dictionary_library.py`、`tests/application/projects/test_dictionary_projection_storage.py` 等构造测试数据库的夹具（不再需要升级旧 v1–v3 库的断言改为验证拒绝 v1–v3）。
   - 验证：`uv run pytest tests/contracts/io/test_stage_policy.py tests/test_dictionary_library.py -q`

2. **统一套用阶段赋值与自动套用结构化日志**
   - 文件：`src/transbridge/application/projects/dictionary_apply.py`、`src/transbridge/application/io/open_translation_file.py`、`src/transbridge/application/projects/provisioning_sources.py`
   - 变更：
     - `prepare_library_application` 中：`target_stage = Stage.TRANSLATED.value if via == "key" else Stage.QUESTIONABLE.value`，写入 `states[entry.identity] = (translation, target_stage)`；
     - `apply_open_file_dictionary` 中：同时更新 `translation=state[0], stage=state[1]`，并记录 `logger.info("自动套用词典（%s）：填入 %d 条（精确 %d，文本 %d，未命中 %d）", ...)`；
     - `_apply_initial_dictionary` 中：记录 `logger.info("新建工程自动套用词典（%s）：填入 %d 条（精确 %d，文本 %d，未命中 %d）", ...)`。
   - 边界：`projection.translate(...)` 返回空/`None` 时整条跳过，计入 `misses` 且不改 stage；日志在 `applied == 0` 且库存在/被调用时同样可观测（或用 `DEBUG`/`INFO` 按命中记录，建议统一 `INFO` 便于验收）。
   - 验证：`uv run pytest tests/application/projects/test_dictionary_apply.py tests/contracts/io/test_open_translation_file.py tests/application/projects/test_provisioning.py tests/smart_assistant/tools/test_dictionary_upload_authority.py -q`

3. **对齐助手工具描述与 `dictionary` 帮助词条**
   - 文件：`src/transbridge/smart_assistant/tools/tool_migrator.py`、`src/transbridge/smart_assistant/prompts.py`、`src/transbridge/ui/shell/context_help_topics.py`
   - 变更：更新 `apply_dictionary` 与 `save_dictionary` 描述；同步 `context_help_topics.py` 中 `dictionary` 词条的套用阶段结果（精确→已翻译，文本→有疑问）、排除有疑问入库及手动弹窗说明（不改动 S16/S17 专属的设置页与双视图搜索段落）。
   - 验证：`uv run pytest tests/smart_assistant/test_english_prompt_surface.py tests/smart_assistant/test_tool_consolidation.py tests/ui/test_command_palette_help.py -q`

4. **实现 `DictionaryCommands` 手动成功/失败弹窗反馈**
   - 文件：`src/transbridge/ui/shell/dictionary_commands.py`
   - 变更：
     - 连接 `worker.error` 到失败处理槽（区分取消与真异常，避免 `ApiWorker` 异常静默丢失）；
     - `_result` 中：`not result.success` 时记警告日志并调用 `QMessageBox.warning(self._host, "词典操作失败", result.message)`；
     - 成功时：
       - 保存结果：刷新已打开词典窗口（若有变化），展示 `已存入个人词典 N 条。` 或 `没有新增或变更的词条。`（含 `warnings` 摘要）；
       - 套用结果：`applied > 0` 时展示 `已填入 N 条译文（精确匹配 X 条，文本匹配 Y 条，未命中 Z 条）。`，`applied == 0` 时提示未命中可填充的空白未翻译词条；
     - 保留 `self._closed` 与 `self._cancel.is_set()` 防护。
   - 边界：禁止在 `SavedDictionaryWriter`（`Ctrl+S` 后台自动保存）与自动套用中加任何弹窗。
   - 验证：`uv run pytest tests/ui/test_dictionary_commands.py tests/ui/test_project_save_dictionary.py -q`

5. **核验个人库“改译更新 / 清空与降级保留”与拒绝旧库回归**
   - 文件：`tests/test_dictionary_library.py`、`tests/ui/test_project_save_dictionary.py`、`tests/contracts/io/test_open_translation_file.py`
   - 变更：补充回归验证 `stage=2` 排除、落盘 `entry_stage ∈ {1, 3, 5}`、拒绝 Schema v1–v3 旧库、`Old -> New` 覆盖更新、清空/降级保留旧记录以及自动套用日志输出。

## 文件变更清单

- 修改：`src/transbridge/application/io/stage_policy.py`
- 修改：`src/transbridge/translation_memory/library.py`
- 修改：`src/transbridge/translation_memory/library_matching.py`
- 修改：`src/transbridge/application/projects/dictionary_apply.py`
- 修改：`src/transbridge/application/io/open_translation_file.py`
- 修改：`src/transbridge/application/projects/provisioning_sources.py`
- 修改：`src/transbridge/ui/shell/dictionary_commands.py`
- 修改：`src/transbridge/smart_assistant/tools/tool_migrator.py`
- 修改：`src/transbridge/smart_assistant/prompts.py`
- 修改：`src/transbridge/ui/shell/context_help_topics.py`（仅 `dictionary` 词条阶段与写入规则部分）
- 更新/补充测试：`tests/contracts/io/test_stage_policy.py`、`tests/test_dictionary_library.py`、`tests/application/projects/test_dictionary_apply.py`、`tests/application/projects/test_dictionary_projection_storage.py`、`tests/contracts/io/test_open_translation_file.py`、`tests/smart_assistant/tools/test_dictionary_upload_authority.py`、`tests/ui/test_dictionary_commands.py`、`tests/ui/test_project_save_dictionary.py`、`tests/ui/test_open_file_workflow.py`

## 边界条件与错误处理

- `DictionaryCommands` 在 Qt 离屏测试中触发 `QMessageBox` 时，测试需对 `QMessageBox.information` / `QMessageBox.warning` 打桩验证调用，防止阻塞模态循环。
- 打开旧版 Schema v1–v3 `libraries.sqlite3` 抛出 `DictionaryLibraryError` 时，自动套用路径捕获并记录日志不阻断打开插件/建项；显式手动操作则弹出失败提示。

## 测试策略与验证命令

```powershell
$env:QT_QPA_PLATFORM='offscreen'
uv run --offline --no-sync --no-cache pytest `
  tests/contracts/io/test_stage_policy.py `
  tests/test_dictionary_library.py `
  tests/application/projects/test_dictionary_apply.py `
  tests/application/projects/test_dictionary_projection_storage.py `
  tests/contracts/io/test_open_translation_file.py `
  tests/smart_assistant/tools/test_dictionary_upload_authority.py `
  tests/ui/test_dictionary_commands.py `
  tests/ui/test_project_save_dictionary.py `
  tests/ui/test_open_file_workflow.py -q
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
```

## 风险与回退

- **风险**：废除 Schema v1–v3 后，原有构造 v1–v3 测试库升级断言的单测需要同步改为验证拒绝旧库；`StagePolicy` 拆分需验证所有格式写回测试。**缓解**：本 Story 内一并更新对应契约测试并跑通全部 I/O 写回测试。
- **回退**：可通过回退对应提交还原，无持久化数据迁移遗留。
