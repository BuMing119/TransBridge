# 修复词条分页跳转、默认切换我参与的项目并统一词条详情弹窗

2026-12-03 · paratranz-panel-ui-polish / story-01-to-03

完成三项围绕 ParaTranz 管理面板交互闭环与界面统一的改进：修复词条底部分页无法输入页码跳转的问题并移除暴露在界面上的「每页条数」下拉框；将左侧项目列表默认视图切换为「我参与的」、在列表加载后自动选中并打开本地工程绑定的同步目标（不劫持用户已主动浏览的其他项目），并移除空态页无实质切换作用的「选择左侧项目」主按钮；将独立「词条详情」弹窗全面对齐工作台「词条编辑」与 ParaTranz 组件规范。

## 文件变更

- 修改 [_ui_primitives.py](../../../../src/transbridge/ui/paratranz/_ui_primitives.py)、[_strings_common.py](../../../../src/transbridge/ui/paratranz/_strings_common.py)、[strings_tab.py](../../../../src/transbridge/ui/paratranz/strings_tab.py) 与 [terms_tab.py](../../../../src/transbridge/ui/paratranz/terms_tab.py)：
  - 移除 `StringsPagerBar` 中的 `page_size_combo` 与「每页」标签组，`StringsTab` 固定内部 `_PAGE_SIZE = 50`（不再向界面暴露）；为 `page_spin` 启用 `setKeyboardTracking(False)`、绑定回车键与新增「跳转」按钮（触发 `interpretText()` 提交最新输入），保留完整响应对象以解析 `pageCount` 与 `rowCount` 并更新 `第 X / Y 页 · 共 N 条` 状态与最后一页禁用态。
  - 为 `TermsTab._jump_to_page` 补充 `interpretText()`，避免手动输入页码后未失焦直接回车读到旧值。
- 修改 [project_panel.py](../../../../src/transbridge/ui/paratranz/project_panel.py) 与 [widget.py](../../../../src/transbridge/ui/paratranz/widget.py)：
  - `ProjectListPanel` 默认选中「我参与的」标签页（索引 1），并在 `_on_projects_loaded` 结束后通过 `_auto_select_bound_project()` 自动选中并打开已绑定的同步目标（仅在当前未浏览项目且搜索框为空时生效）。
  - `ParaTranzWidget` 移除空态卡片中的 `_choose_project`（`选择左侧项目`）按钮与 `_focus_project_list`，保留清晰文案指引。
- 新增 [string_detail_panels.py](../../../../src/transbridge/ui/paratranz/string_detail_panels.py)，修改 [string_detail_dialog.py](../../../../src/transbridge/ui/paratranz/string_detail_dialog.py)、[string_navigation.py](../../../../src/transbridge/ui/paratranz/string_navigation.py) 与 [paratranz_panel_style.py](../../../../src/transbridge/ui/foundation/paratranz_panel_style.py)：
  - 拆分导航与编辑面板构建器，使 [string_detail_dialog.py](../../../../src/transbridge/ui/paratranz/string_detail_dialog.py) 由 605 行收敛至 480 行；筛选卡、分割线、按钮、输入框与下拉框全量接入 `style_paratranz_button`、`style_paratranz_input`、`tbParaTranzCard`、`tbParaTranzSplitter`（补充垂直/水平分隔线）与 `PRIMARY` 保存按钮。
  - 新增纯调色板 `tbParaTranzNavList` 样式并关闭导航列表横向滚动条；`NavItemDelegate` 在 `apply_domain_brushes()` 内预编译工作台 7 状态行底色、3px 左侧状态条、`STAGE_HIDDEN` 弱化色、1px 行底线与等宽 `ElideMiddle` 键名（保持 `paint()` 内零 `QColor/QBrush/QPen` 构造）。
  - 右侧编辑区改为顶部信息卡（等宽 `Key` + `tbStageBadge` 状态胶囊 + `复制 Key` + 弱化上下文）与垂直可调分栏（`原文（只读）` 附 `复制原文` / `代入原文` 按钮，`译文` 附 `X → Y 字` 实时字数统计），底部提供 `上一条 / 下一条`、实时联动徽章的 `状态` 下拉框与主按钮 `保存`。
- 更新 [test_paratranz_panel_polish.py](../../../../tests/ui/test_paratranz_panel_polish.py)、[test_paratranz_navigation_flow.py](../../../../tests/ui/test_paratranz_navigation_flow.py)、[test_paratranz_query_context.py](../../../../tests/ui/test_paratranz_query_context.py) 与 [test_paratranz_string_query_recovery.py](../../../../tests/ui/test_paratranz_string_query_recovery.py)：覆盖无「每页」UI 约束、回车/点击跳转分页、默认切「我参与的」与自动打开同步目标、去冗余按钮及词条详情弹窗控件与 7 状态导航绘制断言。

## 验证

```powershell
.venv\Scripts\python.exe -m pytest tests\ui\foundation\test_visual_style.py tests\ui\test_paratranz_panel_polish.py tests\ui\test_paratranz_navigation_flow.py tests\ui\test_paratranz_theme_migration.py tests\ui\test_paratranz_readable_controls.py tests\ui\test_paratranz_project_panel_layout.py tests\ui\test_paratranz_interaction_consistency.py tests\ui\test_paratranz_project_binding_validation.py tests\ui\test_paratranz_async_lifecycle_regressions.py tests\ui\test_string_detail_navigation.py tests\smart_assistant\tools\test_archive_catalog_parity.py tests\ui\test_worker_shutdown_registry.py -q
.venv\Scripts\python.exe -m ruff check src tests
.venv\Scripts\python.exe -m ruff format --check src tests
```

- 12 组样式、导航、项目列表、生命周期与词条详情回归套件（共 190 项）：全部通过（`190 passed`）。
- `ruff check src tests` 与 `ruff format --check src tests`（2862 个文件）：全部通过。
- 说明：界面像素校验运行于 Qt `offscreen` 平台，建议在桌面端实际打开 ParaTranz 管理页（观察默认切「我参与的」与自动打开同步目标）及双击词条打开「词条详情」做最终目视确认。
