# 工作台布局瘦身、下拉控件语义、表格可读性与条件批量操作栏优化

2026-12-02 · unplanned / workbench-ui-polish

针对标准模式翻译工作台（`WorkbenchWidget` / `Step2PreviewWidget`）存在的顶部控件层级过多、下拉按钮缺少指示且外观接近文本输入框、ParaTranz 绑定条单独占行、`#` 序号列被截断为 `1...`、状态筛选胶囊文本裁切、「已翻译」状态胶囊与「未翻译」同色以及缺少勾选后批量操作栏等问题，完成视觉与布局瘦身改造。

## 文件变更

- 修改 [elided_combo_box.py](../../../../src/transbridge/ui/foundation/components/elided_combo_box.py)：在 `ElidedComboBox.paintEvent()` 中为下拉选择框绘制抗锯齿向下箭头 `▾`（随启用/悬停/聚焦切换调色板角色）。
- 修改 [tabler_icons.py](../../../../src/transbridge/ui/foundation/tabler_icons.py) 与 [navigation_rail.py](../../../../src/transbridge/ui/shell/navigation_rail.py)：新增 `chevron-down` 图标路径，并将顶栏账号入口右侧极浅的三点图标替换为清晰的向下箭头 `▾`。
- 修改 [visual_style.py](../../../../src/transbridge/ui/foundation/visual_style.py) 与 [control_visual_style.py](../../../../src/transbridge/ui/foundation/control_visual_style.py)：仅使用 `palette(...)` 角色令牌新增或调整样式——隐藏与自绘箭头冲突的原生 `::down-arrow`、加宽 `tbSummaryItem` 胶囊内边距、新增 `tbHeaderSelector`（去除仿输入框黑框与硬聚焦环）、`tbSemanticState="warning"` 保存提醒样式、`tbRemoteTargetPill` 紧凑徽章、`tbCountBadge` 多文件计数徽章、`tbSelectionActionsBar` 批量操作栏与 `tbCardProgress`/`tbTableProgress` 3px 进度条。
- 修改 [_project_bar.py](../../../../src/transbridge/ui/workbench/_project_bar.py)：为工程菜单按钮启用 `tbHeaderSelector` 属性并添加向下箭头图标，收敛控件间距并保持 600/750/980px 下各元素位于容器内。
- 修改 [remote_target_view.py](../../../../src/transbridge/ui/workbench/remote_target_view.py)：新增可选 `compact=True` 模式，以状态圆点 + 名称 + `▾` 胶囊按钮形式提供绑定更换与解绑菜单，同时完整保留默认非紧凑模式行为。
- 修改 [project_configuration_view.py](../../../../src/transbridge/ui/workbench/project_configuration_view.py)：新增可选 `embed_remote_target=False` 模式，在配置折叠且无译名方案提示时自动隐藏自身以释放垂直高度。
- 修改 [widget.py](../../../../src/transbridge/ui/workbench/widget.py)：将紧凑版 `RemoteTargetView` 并入顶部第一行，移除冗余“当前内容”前缀标签并补充多文件计数徽章（如 `1/2`），在上下文卡片底边增加 3px 整体翻译进度条，并将 `ProjectConfigurationView` 设为仅展开/提示时占位。
- 修改 [workflow_actions_view.py](../../../../src/transbridge/ui/workbench/workflow_actions_view.py) 与 [filters_view.py](../../../../src/transbridge/ui/workbench/filters_view.py)：`StatisticsSummaryView` 按粗体宽度预留胶囊最小宽度以消除 `全部 13317` 右侧裁切，新增完成率百分比提示与 `summary_changed` 信号；`FiltersView` 支持 `leading_widget` 将状态筛选胶囊与搜索栏合并为同一行。
- 新增 [selection_actions_bar.py](../../../../src/transbridge/ui/workbench/selection_actions_bar.py)：实现条件显示的 `SelectionActionsBar`（未勾选词条时隐藏不占空间，勾选后展示已选数量及 AI 翻译所选、标为已翻译、标为有疑问、打标签、取消选择操作）。
- 修改 [step2.py](../../../../src/transbridge/ui/workbench/step2.py) 与 [workflow_mixin.py](../../../../src/transbridge/ui/workbench/workflow_mixin.py)：将 `StatisticsSummaryView` 嵌入 `FiltersView` 同一行、将 3px 渲染进度条贴合于表格顶边、接入 `SelectionActionsBar` 批量改状态与批量打标签、在无标签时自动隐藏表格标签列、仅在有禁用原因且未选中词条时显示 `status_view`，并在底部计数栏右侧补充快捷键提示（`双击编辑 · F2 行内编辑 · Ctrl+S 保存`）。
- 修改 [translation_model.py](../../../../src/transbridge/ui/workbench/translation_model.py)、[translation_table_delegate.py](../../../../src/transbridge/ui/workbench/translation_table_delegate.py) 与 [translation_table.py](../../../../src/transbridge/ui/workbench/translation_table.py)：将 `#` 序号列右对齐并随总行数动态加宽（默认 64px，保留用户手动调整）；在未有标签时默认隐藏标签列，并支持表头右键菜单切换可选列显示；修复 `STAGE_TRANSLATED` 被覆盖为未翻译配色的问题（改用柔和绿色区分已翻译与未翻译）；`Key` 列使用等宽字体、中间省略（`ElideMiddle`）与中性灰；空译文斜体提示且已译文本保持正常高对比正文字色；状态胶囊水平居中并带细描边。
- 修改 [test_workbench_context_layout.py](../../../../tests/ui/test_workbench_context_layout.py) 与新增 [test_workbench_ui_polish.py](../../../../tests/ui/workbench/test_workbench_ui_polish.py)：更新折叠配置面板可见性断言，补齐序号列宽/右对齐、摘要胶囊防裁切与完成率、状态胶囊配色/中间省略/空译文斜体、标签列自动显隐、条件批量操作栏、紧凑 ParaTranz 徽章与 3px 进度条及 `ElidedComboBox` 离屏绘制回归测试。

## 验证

```powershell
.venv\Scripts\python.exe -m pytest tests/ui/workbench/test_workbench_ui_polish.py tests/ui/test_workbench_context_layout.py tests/ui/test_modern_workbench_visual_shell.py tests/ui/test_remote_target_layout.py tests/ui/test_layout_stability.py tests/ui/test_workbench_story07.py tests/ui/test_accessibility_contracts.py tests/ui/test_save_completion_state.py tests/smart_assistant/test_workbench_label_catalog.py -q
.venv\Scripts\python.exe -m pytest tests/ui/workbench/ --ignore=tests/ui/workbench/test_profile_variant_save.py tests/ui/test_interaction_filters.py tests/ui/test_label_manager_interactions.py tests/ui/test_entry_refresh.py -q
.venv\Scripts\python.exe -m ruff check <本次修改与新增的 19 个文件>
.venv\Scripts\python.exe -m ruff format --check <本次修改与新增的 19 个文件>
```

- 聚焦回归套件（9 个测试文件共 83 项）：全部通过（`83 passed`）。
- 工作台扩展回归套件（排除依赖工作区外 `storage-location.json` 的 `test_profile_variant_save.py` 后共 118 项）：全部通过（`118 passed`）。
- `ruff check` 与 `ruff format --check`（覆盖本次修改与新增的 19 个文件）：全部通过（`All checks passed!`，`19 files already formatted`）。
- 复核 `git diff src/transbridge/ui/foundation/visual_style.py src/transbridge/ui/foundation/control_visual_style.py` 确认未引入任何硬编码十六进制颜色（全部使用 `palette(...)`）。
- 说明：`tests/ui/workbench/test_profile_variant_save.py` 与 `tests/smart_assistant/test_workbench_app_state.py` 在当前沙盒中因读取工作区外的 `C:\Users\admin\AppData\Local\TransBridge\storage-location.json` 触发 `PermissionError` 而未能完成运行；`tests/ui/foundation/test_visual_style.py` 存在基线中其他样式文件的既有一处 `#2563eb` 失败（本次未改动该无关文件）。

## 遗留项

- 上述 UI 测试均在 Qt `offscreen` 平台下运行，尚未在真实桌面窗口中对实际字号、DPI 缩放及深浅主题切换进行人工目视核对。
- `tests/ui/workbench/test_profile_variant_save.py` 与 `tests/smart_assistant/test_workbench_app_state.py` 因沙盒外部路径权限限制未在本次环境完整跑通。
