# 将 ParaTranz 管理面板全面对齐工作台 UI 与交互范式

2026-12-03 · paratranz-panel-ui-polish / story-01-to-03

将整个 ParaTranz 管理面板的页面骨架、条件选中操作条、平铺表格质感与云端词条表深度对齐工作台的 UI 语言与交互模式：顶部导航条收纳进与工作台一致的白底信息卡、二级页面选项卡改为轻量胶囊样式、移除外层 `QTabWidget` 冗余边框消除「卡中套卡」；收敛文件/词条/术语/成员页面默认工具栏，将依赖选中的批量/条目操作统一移入复用工作台样式的条件选择操作条；全量取消 ParaTranz 表格隔行斑马纹并使用 `tbTableSurface` 白色表框，同时为词条列表引入工作台 7 状态行着彩、左侧 3px 状态条、去除 `[:80]` 截断、等宽中间省略键名、斜体浅色 `（无译文）` 占位及表头右键可选列开关。

## 文件变更

- 修改 [paratranz_panel_style.py](../../../../src/transbridge/ui/foundation/paratranz_panel_style.py)：新增 `tbParaTranzHeaderCard` 顶栏信息卡、`tbParaTranzContentHost` 透明内容宿主（去外层框线）及轻量胶囊形态 `tbParaTranzNav="secondary"` 规则（严格纯 `palette(...)` 语义色，不含硬编码 hex）。
- 修改 [_ui_primitives.py](../../../../src/transbridge/ui/paratranz/_ui_primitives.py)：将 `style_paratranz_table` 改为关闭隔行变色（`setAlternatingRowColors(False)`），新增 `wrap_paratranz_table_surface`（复用 `QFrame#tbTableSurface`）、`make_paratranz_button` 与条件显示控件 `ParaTranzSelectionBar`（复用 `tbSelectionActionsBar` 样式与 `FilterFlowLayout` 自适应换行及「取消选择」按钮）。
- 修改 [navigation.py](../../../../src/transbridge/ui/paratranz/navigation.py) 与 [widget.py](../../../../src/transbridge/ui/paratranz/widget.py)：将 `ParaTranzNavigation` 升级为顶栏白底卡片（`tbParaTranzHeaderCard`），移除 `ParaTranzWidget._tabs` 的 `ComponentKind.CARD` 并切换为 `tbParaTranzContentHost`。
- 新增 [strings_table_delegate.py](../../../../src/transbridge/ui/paratranz/strings_table_delegate.py) 并修改 [_strings_common.py](../../../../src/transbridge/ui/paratranz/_strings_common.py)、[strings_tab.py](../../../../src/transbridge/ui/paratranz/strings_tab.py)：
  - 词条表由 7 列收敛为 6 列（`键名 / 原文 / 译文 / 所属文件 / 操作者 / 更新时间`），移除文本「状态」列并将阶段文本保留在 `ToolTipRole` 与 `AccessibleDescriptionRole` 中。
  - 新增 `ParaTranzStringsDelegate` 复用工作台 `stage_palette_for_scheme`，绘制浅/深色 7 状态平铺行底、选中保留的左侧 3px 状态竖条、1px 行分隔底线、`STAGE_HIDDEN` 弱化文字、等宽 `ElideMiddle` 键名与斜体弱化 `（无译文）` 占位；支持通过 `apply_domain_brushes` 实时切换浅/深色状态配色。
  - 移除原文与译文 `[:80]` 硬编码截断，将「创建词条」与 `StringQueryFeedback` 合并至紧凑操作状态行，将「批量设置状态 / 批量删除」收入 `ParaTranzSelectionBar`，并支持右键表头开关 `所属文件 / 操作者 / 更新时间` 列及按单文件筛选时自动隐藏「所属文件」。
- 修改 [files_tab.py](../../../../src/transbridge/ui/paratranz/files_tab.py)、[terms_tab.py](../../../../src/transbridge/ui/paratranz/terms_tab.py)、[members_tab.py](../../../../src/transbridge/ui/paratranz/members_tab.py)、[overview_tab.py](../../../../src/transbridge/ui/paratranz/overview_tab.py)、[export_tab.py](../../../../src/transbridge/ui/paratranz/export_tab.py)、[history_tab.py](../../../../src/transbridge/ui/paratranz/history_tab.py)、[contribution_tab.py](../../../../src/transbridge/ui/paratranz/contribution_tab.py) 与 [issues_tab.py](../../../../src/transbridge/ui/paratranz/issues_tab.py)：收敛默认工具栏、引入 `ParaTranzSelectionBar` 承载选中操作、用 `wrap_paratranz_table_surface` 包裹数据表并清除去除外层框后的多余边距。
- 修改 [test_paratranz_panel_polish.py](../../../../tests/ui/test_paratranz_panel_polish.py) 与 [test_paratranz_theme_migration.py](../../../../tests/ui/test_paratranz_theme_migration.py)：更新全表格无斑马纹与 6 列状态刷刷新断言，新增顶栏卡片/无双层框线、四页条件选择条显隐及 `StringsTab` 6 列 7 状态像素渲染、防截断、空译文占位与单文件自动藏列回归测试。

## 验证

```powershell
.venv\Scripts\python.exe -m pytest tests\ui\foundation\test_visual_style.py tests\ui\test_paratranz_panel_polish.py tests\ui\test_paratranz_navigation_flow.py tests\ui\test_paratranz_theme_migration.py tests\ui\test_paratranz_readable_controls.py tests\ui\test_paratranz_batch_stage_actions.py tests\ui\test_paratranz_interaction_consistency.py tests\ui\test_paratranz_layout_stability.py tests\ui\test_paratranz_project_panel_layout.py tests\ui\test_paratranz_secondary_state.py tests\ui\test_paratranz_query_context.py tests\ui\test_paratranz_delete_confirmation.py tests\ui\test_paratranz_permission_refresh.py tests\ui\test_paratranz_account_refresh.py tests\ui\test_paratranz_auth_notice.py tests\ui\test_paratranz_draft_focus.py tests\ui\test_paratranz_profile_contribution_state.py -q
.venv\Scripts\python.exe -m ruff check src tests
.venv\Scripts\python.exe -m ruff format --check src tests
```

- 17 组未受沙箱 AppData 限制的视觉样式与 ParaTranz UI 回归套件（共 287 项）：全部通过（`287 passed`）。
- `ruff check src tests` 与 `ruff format --check src tests`（2861 个文件）：全部通过。
- 未完成项与环境说明：
  - `tests/ui/test_paratranz_management_context.py`（56 项）与 `tests/ui/test_paratranz_management_dpi.py` 在沙箱内初始化默认 `ParatranzConfig` 时均因访问工作区外的 `C:\Users\admin\AppData\Local\TransBridge\storage-location.json` 触发 `PermissionError` 失败，未在沙箱外执行。
  - 可选 PyQt 辅助技能 `pyqt-widgets` 与 `pyqt-styling` 在当前环境不可访问，未加载使用。
  - 界面像素测试运行于 Qt `offscreen` 平台，建议在本地桌面窗口中实际打开 ParaTranz 面板确认各标签页视觉观感。
