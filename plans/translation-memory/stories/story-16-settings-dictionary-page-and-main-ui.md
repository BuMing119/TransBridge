# Story 16：通用设置拆分（「术语库」+「翻译词典」页）与主库管理界面

- **所属 Plan**: [translation-memory 计划](../plan.md#story-16通用设置拆分术语库翻译词典页与主库管理界面)
- **状态**: 已实现（2026-12-07） · [交付记录](../../../docs/changelogs/translation-memory/story-14-to-18/2026-12-07-001-dictionary-ux-overhaul.md)
- **对应需求**: [D-4](../../../docs/requirements/dictionary-ux-overhaul.md#d-4通用设置拆分与具名主库外部导入管理)

## 目标与原始验收标准

将配置入口按用户心智收口为「术语库」与「翻译词典」两个清晰分类，并提供完整的具名主库外部导入、激活切换与删除界面：
- [x] `SettingsSection` 与 `SECTION_LABELS` 中将 `SettingsSection.TERMINOLOGY` 显示名由「术语与词典」改为「术语库」；新增 `SettingsSection.DICTIONARY`（「翻译词典」），放在「术语库」之后（兼容旧别名 `"dictionary"`）。
- [x] 新增 `DictionarySettingsPage`（独立模块 `src/transbridge/ui/settings/dictionary_page.py`）：只读显示当前游戏/源语言/目标语言分区；提供「保存工程时自动存入个人库」「打开文件或新建工程时自动套用词典」复选框；提供具名主库列表（含条数与当前激活标记）、切换激活 / 取消激活、新建或追加导入外部文件弹窗、删除主库（含二次确认）。
- [x] 主库导入弹窗支持选择「新建主库（输入名称）」或「追加到现有主库」、主文件浏览；当主文件为插件（`.esp/.esm/.esl`）时**强制要求**勾选并填写配对译文来源与格式（否则提示补齐并禁用提交），原生双语单文件无需强制配对；后台 `ApiWorker` 执行解析与入库，支持取消且不阻塞设置对话框。
- [x] 通用设置与菜单栏「设置 → 翻译词典」（`DictionarySettingsMenu`）状态双向同步；菜单新增「打开翻译词典设置…」快捷跳转动作（打开 `SettingsDialog("dictionary")`）；同步更新 `context_help_topics.py` 中 `general-settings` 词条描述。

## 前置依赖与受影响调用方

- **前置依赖**：[Story 15](story-15-main-library-storage-and-import.md)（`list_main_summaries`、`delete_main`、`import_main_library_from_file`、`DictionaryEvents`）。
- **受影响调用方**：
  - `SettingsDialog`（`ui/settings_dialog.py`）、`center_layout.py` 及打开设置的所有入口（`ToolWindows.show_ui_settings`、菜单、开始中心设置入口）。
  - `DictionarySettingsMenu`（`ui/shell/dictionary_settings.py`）：菜单栏「设置 → 翻译词典」。
  - `context_help_topics.py` 中的 `general-settings` 帮助词条。

## 数据流与交互边界

- **即时后台持久化 vs 统一「应用」按钮**：
  - 主库导入、删除、切换激活属于对 `libraries.sqlite3` 的独立后台操作（通过 `ApiWorker` 执行并带即时状态反馈，**不强制等用户点「应用」**，点「取消」也不回滚已明确导入/删除的主库操作，并在页内明确说明“主库操作立即生效”）；
  - 两个自动偏好开关复选框接入 `SettingsDialog.apply_draft()` 与 `dirty` 校验（点击「应用」保存并广播 `DictionaryEvents.preferences_changed`，保证与外观/AI/编码设置同一提交流程）。
- **插件成对导入前端引导**：
  - 用户选择主文件后，根据扩展名（`.esp / .esm / .esl`）或格式下拉判断是否插件：
    - 若为插件：强制锁定配对译文区为必须提供（自动勾选、提示“游戏插件仅含单语原文，请同时选择已汉化插件、Strings 目录或译文文件”），未填配对路径前「开始导入」禁用或校验拦截；
    - 若为 EET / XT XML / SST / ParaTranz JSON：直接允许单文件提交。

## 关键接口与数据结构

1. **`src/transbridge/ui/settings/sections.py`**：
   - `SettingsSection.DICTIONARY = "dictionary"`
   - `SettingsSection.parse` 增加 `"dict": cls.DICTIONARY`、`"translation_memory": cls.DICTIONARY`。
   - `SECTION_LABELS`：`(SettingsSection.TERMINOLOGY, "术语库")` 后紧跟 `(SettingsSection.DICTIONARY, "翻译词典")`。

2. **`src/transbridge/ui/settings_dialog.py` & `src/transbridge/ui/settings/center_layout.py` & `ToolWindows.show_ui_settings`**：
   - `SettingsDialog.__init__` 新增可选关键字参数 `dictionary_context: object | None = None`（由 `ToolWindows.show_ui_settings` 传入当前 `app_context`）；未传入时安全构建只读默认分区（`skyrimse / en -> zh`）与 `DictionaryPreferences()` 降级，确保无参构造测试不崩溃。
   - `SettingsDialog.apply_draft` 调用 `dictionary_page.save()` 并计入 `_sync_controls()` 的 `dirty` 条件。

3. **`src/transbridge/ui/settings/dictionary_page.py`（计划新增，< 350 行）**：
   - 继承 `SettingsPage`；
   - 控件与布局（`ComponentStyle`、`style_review_list`、`configure_accessible_widget`）：
     - 分区信息标签：显示当前 `游戏 / 源语言 → 目标语言` 与数据库目录；
     - 自动操作分组：`save_on_project_save_check`、`apply_on_plugin_open_check`；
     - 具名主库分组：`main_list`（展示 `主库名（N 条）[当前激活]`）+ 操作按钮：「设为主库」「取消激活」「导入 / 追加…」「删除主库」+ `StatusFeedback`；
   - 订阅 `DictionaryEvents.libraries_changed` / `preferences_changed`，全部 SQLite 读写与导入操作在 `ApiWorker` 执行，关闭对话框时取消后台读取并忽略迟到信号。

4. **`src/transbridge/ui/settings/dictionary_import_dialog.py`（计划新增，< 320 行）**：
   - 固定布局，不因勾选配对控件动态改变窗口高度：
     - 模式选择：「新建具名主库」（输入框） / 「追加到现有主库」（下拉框，无现有主库时禁用）；
     - 主文件选择与格式提示（自动识别 / 具体格式）；
     - 配对译文分组：路径浏览（支持选文件或 Strings 目录）+ 格式选择 + 字符串语言（用于 Strings 目录）；
     - 提交后窗口内展示进度条并支持「取消」按钮（触发 `CancellationToken` 中止 `import_main_library_from_file`），成功或失败均在弹窗内明确展示结果后再关闭或重试。

5. **`src/transbridge/ui/shell/dictionary_settings.py` & `src/transbridge/ui/shell/context_help_topics.py`**：
   - `DictionarySettingsMenu` 订阅 `DictionaryEvents.preferences_changed` 与 `libraries_changed`，在菜单底部新增「翻译词典设置…」动作跳转打开 `SettingsDialog("dictionary")`；
   - 更新 `context_help_topics.py` 中 `general-settings` 词条文本，将“术语词典”对齐为“术语库”与“翻译词典”。

## 依赖有序的实现步骤

1. **调整 `sections.py` 命名与新增 `SettingsSection.DICTIONARY`**
   - 文件：`src/transbridge/ui/settings/sections.py`
   - 验证：`uv run pytest tests/ui/test_ui_settings_dialog.py tests/ui/test_settings_keyboard_navigation.py -q`

2. **创建 `DictionaryImportDialog` 外部导入对话框**
   - 文件：`src/transbridge/ui/settings/dictionary_import_dialog.py`（计划新增）
   - 变更：实现双语单文件 vs 插件强制配对校验、后台 `ApiWorker` 导入执行与「取消」按钮透传 `CancellationToken`、固定高度布局与无障碍属性。

3. **创建 `DictionarySettingsPage` 并接入 `SettingsDialog` / `center_layout.py` / `ToolWindows`**
   - 文件：`src/transbridge/ui/settings/dictionary_page.py`（计划新增）、`src/transbridge/ui/settings/center_layout.py`、`src/transbridge/ui/settings_dialog.py`、`src/transbridge/ui/shell/tool_windows.py`
   - 变更：渲染分区、自动开关、主库列表、激活/取消激活、导入弹窗调用、删除二次确认 `QMessageBox`；保存开关变更并广播 `DictionaryEvents`。

4. **打通 `DictionarySettingsMenu` 双向同步与 `general-settings` 帮助词条**
   - 文件：`src/transbridge/ui/shell/dictionary_settings.py`、`src/transbridge/ui/shell/menu_builder.py`、`src/transbridge/ui/shell/intent_composition.py`、`src/transbridge/ui/shell/context_help_topics.py`

## 文件变更清单

- 修改：`src/transbridge/ui/settings/sections.py`
- 修改：`src/transbridge/ui/settings/center_layout.py`
- 修改：`src/transbridge/ui/settings_dialog.py`
- 修改：`src/transbridge/ui/shell/tool_windows.py`
- 修改：`src/transbridge/ui/shell/dictionary_settings.py`
- 修改：`src/transbridge/ui/shell/context_help_topics.py`（仅 `general-settings` 词条）
- 新增：`src/transbridge/ui/settings/dictionary_page.py`
- 新增：`src/transbridge/ui/settings/dictionary_import_dialog.py`
- 新增/修改测试：`tests/ui/test_dictionary_settings_page.py`（新增）、`tests/ui/test_dictionary_settings_menu.py`、`tests/ui/test_ui_settings_dialog.py`、`tests/ui/test_settings_component_presentation.py`、`tests/ui/test_settings_keyboard_navigation.py`、`tests/ui/test_settings_responsive_layout.py`、`tests/ui/test_command_palette_help.py`

## 边界条件与错误处理

- 在导入弹窗选择了 `.esp/.esm/.esl` 但未填写配对译文时，页面明确显示提示文案并禁止发起提交；后台抛出解析或并发删库错误时，恢复按钮状态并显示可读错误信息。
- 在开关设置或主库列表读取/删除失败时，日志记录技术细节，页内 `StatusFeedback` 呈现用户可读提示。

## 测试策略与验证命令

```powershell
$env:QT_QPA_PLATFORM='offscreen'
uv run --offline --no-sync --no-cache pytest `
  tests/ui/test_dictionary_settings_page.py `
  tests/ui/test_dictionary_settings_menu.py `
  tests/ui/test_ui_settings_dialog.py `
  tests/ui/test_settings_component_presentation.py `
  tests/ui/test_settings_keyboard_navigation.py `
  tests/ui/test_settings_responsive_layout.py `
  tests/ui/test_command_palette_help.py -q
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
```

## 风险与回退

- **风险**：现有设置视觉/导航测试可能断言旧标签 `"术语与词典"` 或固定的设置分类个数。**缓解**：本 Story 内一并排查并更新 `tests/ui/test_*settings*.py`。
- **回退**：新页面与弹窗为独立模块，可从 `center_layout.py` 与 `sections.py` 安全摘除。
