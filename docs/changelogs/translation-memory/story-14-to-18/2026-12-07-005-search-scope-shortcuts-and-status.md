# 搜索窗口范围联动、Ctrl+Tab 快捷键恢复与历史状态枚举全量中文化

2026-12-07 · Epic `translation-memory` · S14–S18 UI 后续修复 · [实施计划](../../../../plans/translation-memory/plan.md#词典-ux-模式重构计划s14s18已实现)

修复统一搜索窗口在切换语言分区时顶部范围标签未刷新、替换为胶囊分段切换后丢失 `Ctrl+Tab` 快捷键，以及历史表格状态列遗漏 `HIDDEN`、`adopted` 等枚举值的问题。

## 变更明细

- **顶部范围标签与实际查询词典同步**（`src/transbridge/ui/tools/dictionary_lookup.py`、`src/transbridge/ui/tools/history_search/window.py`）：
  - 在 `CurrentDictionaryView` 新增 `scope_changed` 信号与 `current_scope_text` 只读属性；每次 `refresh_scope()` 解析当前 `DictionaryLibrary` 后发射最新范围文本，异常时清空。
  - `HistorySearchWindow` 订阅 `scope_changed` 并在绑定时同步初始值，切回「全部历史与术语」标签时自动隐藏该标签。
- **双视图窗口恢复 `Ctrl+Tab` / `Ctrl+Shift+Tab` 切换**（`src/transbridge/ui/tools/history_search/window.py`）：
  - 在双视图模式下注册窗口级 `QShortcut`（`Qt.ShortcutContext.WindowShortcut`，去重绑定 `Ctrl+Tab` / `NextChild` 与 `Ctrl+Shift+Tab` / `Ctrl+Shift+Backtab` / `PreviousChild`），切换 `self.tabs` 后通过现有 `_on_tab_changed` 联动胶囊选中态、范围标签与合并底栏。
- **按记录类型全量翻译历史状态枚举**（`src/transbridge/ui/tools/history_search/presentation.py`）：
  - 译文阶段直接复用 `Stage` + `STAGE_LABELS` 映射全部 7 个状态（补齐 `HIDDEN` →「已隐藏」）；术语决策基于 `DecisionStatus` 映射全部 4 个状态（`adopted` →「已采纳」、`manual_confirmed` →「人工确认」、`review_required` →「待复核」、`unresolved` →「未解决」）。
  - `localize_status(..., kind=...)` 与 `_status_label(hit)` 按 `hit.kind` 分流；`format_source_detail()` 仅对 `stage` / `status` 字段做状态翻译，保留来源名称与其他详情原文。

## 新增回归测试与验证

- **新增 3 项回归验证**（`tests/ui/tools/test_history_search_window.py`）：
  - `test_scope_badge_updates_when_language_partition_changes`：中文库切到法语库后验证表格显示 `Bonjour` 且顶部范围同步更新为 `en → fr`。
  - `test_ctrl_tab_shortcuts_switch_dual_views_from_focused_input`：焦点在搜索输入框内通过 `Ctrl+Tab` / `Ctrl+Shift+Tab` 双向切页，并验证胶囊按钮与底栏同步切换。
  - `test_history_status_localizes_stage_and_term_decision_enums`：用真实 `Stage.HIDDEN`、`DecisionStatus.ADOPTED`、`DecisionStatus.MANUAL_CONFIRMED` 验证表格显示「已隐藏」「已采纳」「人工确认」，且非状态字段 `note=adopted` 保持原文。
- **8 个搜索窗口与历史测试模块（沙箱内，`QT_QPA_PLATFORM=offscreen`）**：`65 passed`。
- **静态检查与格式化**：`.\.venv\Scripts\ruff.exe check src tests`（`All checks passed!`）、`.\.venv\Scripts\ruff.exe format --check src tests`（`2893 files already formatted`）。
- **未运行项**：未重跑与本轮无关的词典设置页/后端导入/FOMOD 套件及全仓 `pytest`（其中既有的 `test_narrow_terminology_surfaces.py` 769 vs 760 宽屏断言已在提交基线 `7b50b6f9` 确认与本轮改动无关，未纳入本轮修改）。

## 遗留项

无（未执行 `git commit` 与 `git push`）。
