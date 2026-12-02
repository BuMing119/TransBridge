# 统一词条编辑弹窗上下文字段表样式与工作台 7 状态行配色

2026-12-02 · unplanned / workbench-ui-polish

将独立「词条编辑」弹窗内的两张上下文浏览表（`话题与对话` 的 `DialogueTableModel` 与 `ESP 记录` 的 `RecordFieldsModel`）与主工作台词条表统一：去除最右侧独立的纯文字「状态」列，保留并统一第一列为「字段」；关闭隔行变色，直接复用工作台的浅/深双主题 7 状态色板（整行极浅染色、左侧 3px 实色状态条、1px 底部分隔线、`已隐藏` 弱化文字以及等宽半透明中性「字段」徽章），同时保留弹窗顶栏当前词条文字状态胶囊并补充 `已锁定`（`SemanticState.ERROR`）样式映射。

## 文件变更

- 新增 [table_delegate.py](../../../../src/transbridge/ui/dialogue/table_delegate.py)：实现 `ContextTableStageDelegate`，复用 [stage_row_palette.py](../../../../src/transbridge/ui/workbench/stage_row_palette.py) 的 `stage_palette_for_scheme`；根据 `option.palette.color(Base).lightness()` 自动适配浅/深色模式，保留 `DIAL` 行的等宽粗体，在第 0 列绘制居中中性「字段」徽章与左侧 3px 状态条（选中行依然保留），绘制 1px 行底分隔线，并为 `STAGE_HIDDEN` 应用弱化前景（不覆盖 `HighlightedText`）。
- 修改 [models.py](../../../../src/transbridge/ui/dialogue/models.py)：新增并导出 `STAGE_ROLE = Qt.ItemDataRole.UserRole + 1`，保留 `Qt.ItemDataRole.UserRole` 返回 `entry.identity`；将 `DialogueTableModel.HEADERS` 与 `RecordFieldsModel.HEADERS` 均收口为 `("字段", "原文", "译文")` 3 列，移除旧的 `_stage_foreground` 与第 4 列状态显示，并将文字状态保留在第 0 列的 `ToolTipRole` 与 `AccessibleDescriptionRole` 中。
- 修改 [view.py](../../../../src/transbridge/ui/dialogue/view.py) 与 [record_view.py](../../../../src/transbridge/ui/dialogue/record_view.py)：为 `DialogueEditorView.table` 与 `RecordFieldsView.table` 关闭 `alternatingRowColors`、收口 3 列调整策略并安装 `ContextTableStageDelegate`；在 `DialogueEditorView._update_stage_badge` 中保留顶栏状态胶囊并新增 `STAGE_LOCKED -> SemanticState.ERROR` 映射。
- 修改 [visual_style.py](../../../../src/transbridge/ui/foundation/visual_style.py)：新增 `QLabel[tbStageBadge="true"][tbSemanticState="error"]` 纯调色板样式规则（使用 `{error.canonical}`）。
- 修改 [test_record_fields_view.py](../../../../tests/ui/test_record_fields_view.py) 与 [test_dialogue_continuous_review.py](../../../../tests/ui/test_dialogue_continuous_review.py)：同步 3 列「字段」表头与 `STAGE_ROLE` / Tooltip / 无障碍状态断言，并新增覆写两张表在浅色/深色主题下的离屏像素渲染测试（含选中行状态条、隐藏行弱化文本与顶栏 `已锁定` 胶囊校验）。

## 验证

```powershell
.venv\Scripts\python.exe -m pytest tests/ui/test_record_fields_view.py tests/ui/test_dialogue_continuous_review.py tests/ui/test_dialogue_scenes.py tests/ui/test_dialogue_filter_context_loading.py tests/ui/test_dialogue_lazy_index.py tests/ui/test_dialogue_authority.py tests/ui/test_dialogue_worker_lifetime.py tests/ui/foundation/test_visual_style.py tests/ui/workbench/test_workbench_ui_polish.py -q
.venv\Scripts\python.exe -m pytest tests/ui/test_dialogue_quest_search.py tests/ui/test_dialogue_reopen.py tests/ui/test_dialogue_editor.py -k "not test_paged_full_directory_delivery_preserves_search_and_commits_a_valid_topic and not test_dialogue_apply_preserves_paged_collection_and_publishes_once and not test_main_window_double_click_opens_child_window_without_adding_navigation" -q
.venv\Scripts\python.exe -m ruff check src tests
.venv\Scripts\python.exe -m ruff format --check src tests
```

- 聚焦对话框与工作台回归套件（9 个文件共 73 项）：全部通过（`73 passed`），包含浅/深色双表像素渲染断言、`820px` 紧凑布局与样式表无 hex 校验。
- 排除沙箱权限受限用例后的 `test_dialogue_quest_search.py`、`test_dialogue_reopen.py`、`test_dialogue_editor.py`（46 selected / 3 deselected）：全部通过（`46 passed`）。
- `ruff check src tests` 与 `ruff format --check src tests`（2860 个文件）：全部通过。
- 未完成项与环境说明：
  - 可选 PyQt 辅助技能 `pyqt-widgets` 与 `pyqt-styling` 在当前环境不可访问，未加载使用，已按仓库现有 `ThemeService` 与 `stage_row_palette` 模式实现。
  - `tests/ui/test_dialogue_quest_search.py::test_paged_full_directory_delivery_preserves_search_and_commits_a_valid_topic`、`tests/ui/test_dialogue_reopen.py::test_dialogue_apply_preserves_paged_collection_and_publishes_once`、`tests/ui/test_dialogue_editor.py::test_main_window_double_click_opens_child_window_without_adding_navigation` 与 `tests/ui/test_dialogue_paged_first_use.py`（6 项）在沙箱内因读取工作区外的 `C:\Users\admin\AppData\Local\TransBridge\storage-location.json` 触发 `PermissionError`，未在沙箱外执行。
  - UI 测试运行于 Qt `offscreen` 平台，实机桌面窗口的视觉观感仍建议本地启动软件确认。
