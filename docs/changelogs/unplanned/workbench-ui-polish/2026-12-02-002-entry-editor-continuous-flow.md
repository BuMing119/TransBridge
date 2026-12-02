# 词条编辑器连续翻译与审核流（V2）及记录面板自适应高度优化

2026-12-02 · unplanned / workbench-ui-polish

针对标准模式词条编辑器（`EntryEditorDialog` / `DialogueEditorView`）顶部重复标题与关闭按钮占用空间、单字段 `ESP 记录` 上方表格出现大片空白、打开普通插件记录时隐藏了 `话题与对话` 页签以及逐条连续翻译／审核操作链路偏长的问题，保持既有双页签结构（仅保留 `ESP 记录` 与 `话题与对话`），补齐状态感知主按钮、下拉快捷改状态、`F1/F2/F3` 连续审核快捷键、自适应上半区高度与 `话题与对话` 按需懒加载。

## 文件变更

- 修改 [editing.py](../../../../src/transbridge/ui/dialogue/editing.py)：新增 `default_confirm_stage(stage, text)`（`未翻译/有疑问 + 非空文本 → 已翻译`，`已翻译/已检查 → 已审核`）；为 `EntryDraft.commit` 与 `commit_drafts` 新增可选 `target_stage` 参数以支持显式设定状态或未改文本直接推进审核状态，同时完整保留 `target_stage=None` 的既有语义。
- 修改 [models.py](../../../../src/transbridge/ui/dialogue/models.py) 与 [record_view.py](../../../../src/transbridge/ui/dialogue/record_view.py)：为 `DialogueTableModel` 状态列和 `RecordFieldsModel` 新增基于 `QApplication.palette()` 的状态前景色提示；将 `RecordFieldsModel` 扩展为 4 列（`字段 ID` / `原文` / `译文` / `状态`）并设置状态列按内容自适应宽度、收紧记录面板边距与间距。
- 修改 [control_visual_style.py](../../../../src/transbridge/ui/foundation/control_visual_style.py) 与 [visual_style.py](../../../../src/transbridge/ui/foundation/visual_style.py)：仅使用 `palette(...)` 调色板角色令牌（零十六进制色值）新增实心绿色审核按钮样式（以 `[tbStageAction="true"]` 限定作用域，避免影响保存提示）、分割下拉 Trigger 按钮 `[tbSplitTrigger="true"]`、行内辅助按钮 `[tbInlineAction="true"]`、只读原文输入区分样式 `QPlainTextEdit[tbReadOnlyField="true"]` 及顶部状态胶囊 `QLabel[tbStageBadge="true"]`。
- 修改 [view.py](../../../../src/transbridge/ui/dialogue/view.py)：
  - 精简顶栏，移除重复的「词条编辑」大标题与「关闭」按钮（保留窗口关闭与 `Esc` 路径及 `close_requested` 信号），展示当前来源、实时状态胶囊及「复制 Key」按钮。
  - 新增 `fit_record_height()`，在 `ESP 记录` 模式下按当前记录字段行数紧凑设置上半区高度（并在 `showEvent` 中二次贴合），同时保护 `dialogue` 模式的垂直与水平分割条比例不被覆盖；扩展 `set_context_available(..., tab_visible=...)` 以支持插件词条持续保留 `话题与对话` 页签。
  - 原文与译文区增加只读底色区分、`复制原文` / `代入原文`（`Ctrl+Shift+C`，支持撤销）及实时字符数对比（`原文 → 译文 字`），严格保持 `translation.placeholderText() == ""`。
  - 状态行加入默认勾选的「自动下一条」复选框；主确认按钮依据当前状态动态切换蓝色「应用并下一条 / 应用并返回 / 保存译文」与绿色「审核并下一条 / 审核并返回 / 审核通过」，右侧附带 `▾` 下拉菜单（`F1` 存为已翻译 / `F2` 审核通过 / `F3` 标为有疑问 / 仅保存不改状态不跳转）及局部作用域快捷键（`Ctrl+Enter`、`F1`、`F2`、`F3`、`Alt+↑`、`Alt+↓`、`Ctrl+Shift+C`）。
- 修改 [controller.py](../../../../src/transbridge/ui/dialogue/controller.py)：接入 `confirm_requested`、`stage_apply_requested`、`save_only_requested`；未改文本审核通过时跳过同步弹窗；`F1` 遇到空白译文给出非模态提示并拒绝覆盖；插件词条默认保持 `话题与对话` 页签可见，在用户点击切换至 `话题与对话` 时提取并触发 `_start_index_delivery` 按需构建任务与对话索引。
- 修改 [test_dialogue_editor.py](../../../../tests/ui/test_dialogue_editor.py)：修复前次工作台隐藏空标签列后 `test_double_click_any_entry_cell_opens_once_even_after_table_refresh[...-2]` 因 `COL_MARK` 隐藏导致的点击坐标为空问题。
- 修改 [test_record_fields_view.py](../../../../tests/ui/test_record_fields_view.py) 与新增 [test_dialogue_continuous_review.py](../../../../tests/ui/test_dialogue_continuous_review.py)：更新 4 列记录表断言，新增状态感知确认流（未翻译→已翻译→已审核、无更改审核不弹同步框）、`自动下一条` 开关、快捷键与空译文拦截、普通插件记录保留并懒加载 `话题与对话` 页签、单字段记录紧凑高度及 `820×580` 14pt 浅/深色主题响应式回归测试。

## 验证

```powershell
.venv\Scripts\python.exe -m pytest tests/ui/test_dialogue_continuous_review.py tests/ui/test_record_fields_view.py tests/ui/test_dialogue_input_visuals.py tests/ui/test_dialogue_editing_flow.py tests/ui/test_dialogue_editor.py tests/ui/test_dialogue_lazy_index.py tests/ui/test_dialogue_authority.py tests/ui/test_dialogue_consistency.py tests/ui/test_dialogue_draft_focus.py tests/ui/test_dialogue_filter_context_loading.py tests/ui/test_dialogue_quest_search.py tests/ui/test_dialogue_reopen.py tests/ui/test_dialogue_scenes.py tests/ui/test_dialogue_worker_lifetime.py -k "not main_window_double_click and not paged_full_directory and not preserves_paged_collection" -q
.venv\Scripts\python.exe -m ruff format src/transbridge/ui/dialogue/editing.py src/transbridge/ui/dialogue/view.py
.venv\Scripts\python.exe -m ruff check src/transbridge/ui/dialogue/editing.py src/transbridge/ui/dialogue/models.py src/transbridge/ui/dialogue/record_view.py src/transbridge/ui/dialogue/view.py src/transbridge/ui/dialogue/controller.py src/transbridge/ui/foundation/visual_style.py src/transbridge/ui/foundation/control_visual_style.py tests/ui/test_dialogue_editor.py tests/ui/test_record_fields_view.py tests/ui/test_dialogue_continuous_review.py
.venv\Scripts\python.exe -m ruff format --check src/transbridge/ui/dialogue/editing.py src/transbridge/ui/dialogue/models.py src/transbridge/ui/dialogue/record_view.py src/transbridge/ui/dialogue/view.py src/transbridge/ui/dialogue/controller.py src/transbridge/ui/foundation/visual_style.py src/transbridge/ui/foundation/control_visual_style.py tests/ui/test_dialogue_editor.py tests/ui/test_record_fields_view.py tests/ui/test_dialogue_continuous_review.py
.venv\Scripts\python.exe -m pytest tests/ui/test_dialogue_continuous_review.py tests/ui/test_record_fields_view.py tests/ui/test_dialogue_input_visuals.py tests/ui/test_dialogue_editing_flow.py -q
```

- 完整对话与词条编辑 UI 套件（排除沙盒外部路径受限的 3 项，共 130 项）：`130 passed, 3 deselected`。
- 格式化后聚焦回归套件（4 个测试文件共 26 项）：`26 passed`。
- `ruff check` 与 `ruff format --check`（覆盖上述 10 个改动与新增文件）：全部通过（`All checks passed!`，`10 files already formatted`）。
- 复核 `git diff src/transbridge/ui/foundation/visual_style.py src/transbridge/ui/foundation/control_visual_style.py` 确认未引入任何硬编码十六进制色值。
- 说明：`test_main_window_double_click_opens_child_window_without_adding_navigation`、`test_paged_full_directory_delivery...` 与 `test_dialogue_apply_preserves_paged_collection...` 在当前沙盒中因读取工作区外的 `C:\Users\admin\AppData\Local\TransBridge\storage-location.json` 触发 `PermissionError` 而跳过（`-k` 过滤）。

## 遗留项

- 上述 UI 回归测试均运行在 Qt `offscreen` 平台下，尚未在真实桌面窗口中对字体、DPI 缩放及实时交互观感进行人工目视核对。
- 上述依赖 `storage-location.json` 的 3 项窗口持久化集成测试因沙盒目录权限限制未在当前环境执行。
