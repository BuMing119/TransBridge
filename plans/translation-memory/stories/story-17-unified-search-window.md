# Story 17：统一只读搜索窗口（当前词典 + 全部历史与术语）与工作台入口

- **所属 Plan**: [translation-memory 计划](../plan.md#story-17统一只读搜索窗口当前词典-全部历史与术语与工作台入口)
- **状态**: 已实现（2026-12-07） · [交付记录](../../../docs/changelogs/translation-memory/story-14-to-18/2026-12-07-001-dictionary-ux-overhaul.md)
- **对应需求**: [D-5](../../../docs/requirements/dictionary-ux-overhaul.md#d-5统一只读搜索窗口与工作台入口收敛)

## 目标与原始验收标准

将分裂的两个只读搜索窗口整合为一个统一窗口（内部切换「当前词典」实时直读与「全部历史与术语」全异步懒加载索引），并补齐主工作台词条表格的右键查词入口：
- [x] 合并 `DictionaryLookupDialog` 与 `HistorySearchWindow` 为同一窗口，顶部提供「当前词典」与「全部历史与术语」视图切换；保留多窗口独立实例与 Windows 任务栏独立按钮能力。
- [x] 「当前词典」视图直读 `DictionaryLibrary.library_entries()`，显示「原文 / 译文 / 所属库（个人库或主库名）/ 来源文件」四列，提供按所属库筛选下拉、不区分大小写字面匹配与高亮、长句换行、双击/按钮复制译文；保存词典、切换项目语言或变更主库时自动刷新。
- [x] 全异步懒加载：窗口 `__init__` 与切页槽**不在 UI 线程同步调用 `index.status()`**；仅当从历史入口打开或首次切到「全部历史与术语」视图时，在后台线程池异步探测 `index.status()` 再决定直接查询或触发 `refresh_index()`；历史 SQLite 读库阻塞期间窗口仍可切回「当前词典」或安全关闭。FR29 既有行为完整保留。
- [x] 「翻译」菜单合并为单一统一搜索入口（命令搜索同时保留「词典查询」「搜索历史翻译与术语」别名）；主工作台词条表格右键菜单（`build_entry_menu`）与对话编辑器右键菜单均提供「查询词典…」，打开统一窗口的「当前词典」视图并预填检索词；同步更新 `context_help_topics.py` 中 `dictionary`（检索入口部分）与 `history-search` 词条。

## 前置依赖与受影响调用方

- **前置依赖**：[Story 15](story-15-main-library-storage-and-import.md)（`DictionaryLibrary.library_entries()` 返回 `library_name` 与 `DictionaryEvents` 变更信号）。
- **受影响调用方**：
  - `src/transbridge/ui/tools/dictionary_results.py`、`src/transbridge/ui/tools/dictionary_lookup.py`
  - `src/transbridge/ui/tools/history_search/window.py`
  - `src/transbridge/ui/shell/tool_windows.py`、`menu_builder.py`、`action_catalog.py`、`intent_composition.py`、`context_help_topics.py`
  - `src/transbridge/ui/workbench/entry_menu.py`、`src/transbridge/ui/workbench/step2.py`、`src/transbridge/ui/dialogue/view.py`

## 数据流与全异步懒加载时序

```text
入口触发
  ├─ 右键「查询词典…」/ 命令「词典查询…」 ──► UnifiedSearchWindow(initial_view="dictionary", query=...)
  └─ 菜单「翻译 → 词典与历史搜索…」        ──► UnifiedSearchWindow(initial_view="dictionary" 或 "history")
                                                  │
        ┌─────────────────────────────────────────┴─────────────────────────────────────────┐
        ▼                                                                                   ▼
[Tab 1: 当前词典 (CurrentDictionaryView)]                                     [Tab 2: 全部历史与术语 (HistorySearchView)]
• __init__ 仅启动当前词典后台读取                                             • 切入本页（或以此页打开）且尚未探测时：
• 不调用任何 history index.status()                                              1. UI 显示“正在检查搜索索引…”
• 监听 collection/project/encoding/DictionaryEvents 自动刷新                     2. QThreadPool 后台执行 index.status()
                                                                                 3. 回调主线程（带 generation/closed 守卫）：
                                                                                    - ready=True  -> _reload_scopes() + _start_query()
                                                                                    - ready=False -> refresh_index()
                                                                                 4. 若读库阻塞，用户仍可切回 Tab 1 或直接关闭窗口
```

> 关键设计约束（尊重 `AGENTS.md` 文件规模门禁）：
> - 将原 `HistorySearchWindow`（443 行）的历史搜索主体拆为 `src/transbridge/ui/tools/history_search/history_view.py`（`HistorySearchView(QWidget)`，`< 450` 行）；
> - `src/transbridge/ui/tools/history_search/window.py` 瘦身为双视图外壳 `HistorySearchWindow`（`< 220` 行），组合 `CurrentDictionaryView` 与 `HistorySearchView`，负责顶部切换器（`QTabWidget` 或分段切换按钮 + `QStackedWidget`）、任务栏 `AppUserModelID` 与统一关闭清理；
> - `src/transbridge/ui/workbench/step2.py`（866 行）禁止膨胀，仅在调用 `build_entry_menu` 时传入窄回调。

## 关键接口与数据结构

1. **`src/transbridge/ui/tools/dictionary_results.py`**：
   - 行数据类型升级为 `tuple[str, str, str, str]`：`(original, translation, library_label, source_mod)`；
   - `_HEADERS = ("原文", "译文", "所属库", "来源文件")`；仅对第 0、1 列（原文、译文）执行高亮；
   - 新增 `selected_row() -> tuple[str, str, str, str] | None` 供双击/复制按钮使用；调整四列宽度分配。

2. **`src/transbridge/ui/tools/dictionary_lookup.py`**：
   - 抽离 `CurrentDictionaryView(QWidget)`（`DictionaryLookupDialog` 可保留为包一层 `CurrentDictionaryView` 的兼容壳，便于既有导入）；
   - 读取 `library.library_entries()`，将 `library_name == ""` 映射为 `"个人库"`；
   - 增加所属库筛选下拉 `self._library_combo`（`全部词库` / `个人库` / 各具名主库），增加「复制译文」按钮与表格双击复制；
   - 订阅 `DictionaryEvents.libraries_changed` 与 `ctx` 的 `project_changed`/`text_encodings_changed` 信号自动刷新，提供 `close_view()` / `refresh_scope()` / `focus_query(text)`。

3. **`src/transbridge/ui/tools/history_search/history_view.py`（计划新增）与 `window.py`**：
   - `HistorySearchView` 在 `activate()` 时才执行**异步状态探测**（`self._pool.start(_QueryRunnable(probe_gen, self._index.status, ...))`）：
     - **`__init__` 严禁同步调用 `self._index.status()`**；
     - 探测回调回到主线程后，先校验 `not self._closed and generation == self._probe_generation`，再根据 `status.ready` 决定立即拉取 `scopes()`/`query()` 还是调用 `refresh_index()`（注意：`scopes()` 同样须在线程池读取，避免阻塞 UI 线程）；
     - 探测或刷新期间，用户切回「当前词典」Tab 或关闭窗口立即安全丢弃结果并置位 `_cancelled`。

4. **菜单与工作台入口收敛**：
   - `action_catalog.py` & `menu_builder.py`：
     - 「翻译」菜单合并为一个入口（标签 `词典与历史搜索…`），命令搜索保留「词典查询」「搜索历史翻译与术语」两个概念的别名命中；
   - `ToolWindows`：
     - `open_dictionary(query)`：若有已打开且未关闭的搜索窗口携带「当前词典」视图，优先激活并切换到「当前词典」+ `focus_query(query)`；否则新建统一窗口打开到 `initial_view="dictionary"` 并预填 `query`；
     - `open_history_search()`：每次新建独立的统一窗口（保留多实例与独立 Windows 任务栏按钮），打开到 `initial_view="history"`（或在无默认页偏好时打开到历史页以保持 FR29.9 习惯）；
     - `refresh_open_dictionary()`：通知所有仍打开的统一窗口刷新其 `CurrentDictionaryView`。
   - `ui/workbench/entry_menu.py` & `ui/workbench/step2.py`：
     - `build_entry_menu` 新增可选参数 `on_lookup_dictionary: Callable[[], None] | None = None`、`lookup_dictionary_enabled: bool = False`（仅单行且有原文时启用「查询词典…」）；
     - `step2.py` 仅传入 3 行窄回调触发查词（打开统一窗口「当前词典」视图并预填 `entry.original`）。
   - `ui/shell/context_help_topics.py`：
     - 更新 `dictionary`（查词与工作台右键入口部分）和 `history-search` 词条为统一双视图搜索窗口说明。

## 依赖有序的实现步骤

1. **升级 `DictionaryResultsTable` 为四列并支持选行复制**
   - 文件：`src/transbridge/ui/tools/dictionary_results.py`
   - 验证：`uv run pytest tests/ui/tools/test_dictionary_results.py -q`

2. **抽离 `CurrentDictionaryView` 并保留 `DictionaryLookupDialog` 兼容壳**
   - 文件：`src/transbridge/ui/tools/dictionary_lookup.py`
   - 变更：四列展示、所属库筛选、复制译文与 `DictionaryEvents` 自动刷新。
   - 验证：`uv run pytest tests/test_translation_memory_gui.py -q`

3. **拆分 `HistorySearchView` 并改造统一双视图窗口（全异步状态探测 + 懒刷新）**
   - 文件：`src/transbridge/ui/tools/history_search/history_view.py`（计划新增）、`src/transbridge/ui/tools/history_search/window.py`
   - 边界：测试专门模拟 `index.status()` 阻塞（例如 `threading.Event.wait` 或耗时 stub），验证以「当前词典」开窗完全不调用 `status()`，切到「全部历史与术语」且 `status()` 阻塞期间窗口仍能切回「当前词典」和正常关闭。
   - 验证：`uv run pytest tests/ui/tools/test_history_search_window.py tests/ui/tools/test_history_search_interactions.py -q`

4. **收敛菜单、接入主表格右键查词与更新帮助词条**
   - 文件：`src/transbridge/ui/shell/action_catalog.py`、`src/transbridge/ui/shell/menu_builder.py`、`src/transbridge/ui/shell/tool_windows.py`、`src/transbridge/ui/shell/intent_composition.py`、`src/transbridge/ui/workbench/entry_menu.py`、`src/transbridge/ui/workbench/step2.py`、`src/transbridge/ui/shell/context_help_topics.py`
   - 验证：`uv run pytest tests/ui/test_main_window_shell.py tests/ui/test_dialogue_editor.py tests/ui/test_command_palette_help.py -q`

## 文件变更清单

- 修改：`src/transbridge/ui/tools/dictionary_results.py`
- 修改：`src/transbridge/ui/tools/dictionary_lookup.py`
- 新增：`src/transbridge/ui/tools/history_search/history_view.py`
- 修改：`src/transbridge/ui/tools/history_search/window.py`
- 修改：`src/transbridge/ui/shell/tool_windows.py`
- 修改：`src/transbridge/ui/shell/menu_builder.py`
- 修改：`src/transbridge/ui/shell/action_catalog.py`
- 修改：`src/transbridge/ui/shell/intent_composition.py`
- 修改：`src/transbridge/ui/shell/context_help_topics.py`（仅 `dictionary` 查询部分与 `history-search` 词条）
- 修改：`src/transbridge/ui/workbench/entry_menu.py`
- 修改：`src/transbridge/ui/workbench/step2.py`（仅极窄右键回调接线）
- 更新/新增测试：`tests/ui/tools/test_dictionary_results.py`、`tests/test_translation_memory_gui.py`、`tests/ui/tools/test_history_search_window.py`、`tests/ui/tools/test_history_search_interactions.py`、`tests/ui/test_main_window_shell.py`、`tests/ui/test_dialogue_editor.py`、`tests/ui/test_command_palette_help.py`

## 边界条件与错误处理

- 无运行中 `history_search` 运行时（如部分单测直接构造窗口）时，「全部历史与术语」页给出明确不可用提示，「当前词典」页保持完全可用。
- `index.scopes()` 与 `index.status()` 均不得在 Qt 主线程调用，统一走 `QThreadPool` 并受 generation 与 `_cancelled` 守卫。
- 多选工作台表格行时，右键「查询词典…」禁用（仅单选非空原文时可用），避免歧义。

## 测试策略与验证命令

```powershell
$env:QT_QPA_PLATFORM='offscreen'
uv run --offline --no-sync --no-cache pytest `
  tests/ui/tools/test_dictionary_results.py `
  tests/test_translation_memory_gui.py `
  tests/ui/tools/test_history_search_window.py `
  tests/ui/tools/test_history_search_interactions.py `
  tests/ui/test_main_window_shell.py `
  tests/ui/test_dialogue_editor.py `
  tests/ui/test_command_palette_help.py `
  tests/ui/test_long_text_window_layout.py -q
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
```

## 风险与回退

- **风险**：拆出 `history_view.py` 时，部分测试直接访问 `HistorySearchWindow` 上的控件属性（如 `search_edit`、`results`、`scope_combo`、`kind_combo`、`refresh_button`、`status_label`）。**缓解**：在 `HistorySearchWindow` 外壳上保留同名属性代理指向 `history_view` 对应控件，零破坏现有测试接口。
- **回退**：视图组合模式使两个子视图相互隔离，回退入口路由即可恢复分离窗口。
