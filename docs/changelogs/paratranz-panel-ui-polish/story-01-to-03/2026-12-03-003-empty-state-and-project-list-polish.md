# 修复 ParaTranz 面板空态卡片裁切、项目列表对比度及侧栏布局

2026-12-03 · paratranz-panel-ui-polish / story-01-to-03

修复 ParaTranz 管理面板在未选择项目与浏览项目列表时发现的五处视觉与布局问题：修复右侧空态卡片因 `QFrame` 缺少固定宽约束及 `QLabel.sizeHint()` / `QLayout.heightForWidth()` 按外层宽度计算导致的上下裁切；未选择项目时隐藏顶部「概览 / 翻译 / 协作 / 记录」导航条（并补齐禁用选中项 QSS 规则）；扩大左侧项目列表行高、修复选中态浅底白字低对比度 Bug 并将 `[同步目标]` 徽章下移至副标题行尾；调整左栏「刷新 / 新建」等宽布局、弱化禁用态「设为同步目标」按钮并补充左右分栏分隔线。

## 文件变更

- 修改 [project_item_delegate.py](../../../../src/transbridge/ui/paratranz/project_item_delegate.py)：在 `ProjectItemDelegate` 中将副标题字号下限提高到 `9.0pt`、行高调整为 `max(54, title_h + sub_h + 22)`；选中行改用 `palette(link)` 左侧 3px 圆角指示条与 `palette(link)` 标题前景色（副标题保持 `palette(shadow)`，解决浅蓝选中底配纯白字发虚的问题）；第 1 行全宽展示项目名，`[同步目标]` 胶囊挪至第 2 行右侧，未选中行底部增加 1px 淡分隔线。
- 修改 [widget.py](../../../../src/transbridge/ui/paratranz/widget.py)：在 `ParaTranzWidget` 中新增 `_EmptyCardLayout`（将 `heightForWidth` 宽度钳位到卡片最大宽度）与 `_WrappedMessageLabel`（按实际或最小宽度上报折行高度），为 `_empty_card` 设置 `420px` 固定宽与居中容器，拆出 `_empty_title` 标题，从根因消除 `9pt`/`14pt` 空态文字上下裁切；在 `_sync_project` 中随项目选中态显示/隐藏 `_navigation`；通过 `_focus_project_list` 聚焦列表并滚动至当前同步目标；为 `QSplitter` 添加 `tbParaTranzSplitter` 与 `5px` 分隔手柄。
- 修改 [project_panel.py](../../../../src/transbridge/ui/paratranz/project_panel.py)：调整左栏边距与间距，将「刷新」(`_refresh_btn`) 与「新建」(`_new_btn`) 设为等宽双列布局，为 `_bind_btn` 添加 `tbParaTranzBindBtn` 属性，并新增 `scroll_to_bound_project`。
- 修改 [paratranz_panel_style.py](../../../../src/transbridge/ui/foundation/paratranz_panel_style.py)：新增 `QTabBar[tbParaTranzNav="primary"]::tab:selected:disabled` 禁用去高亮规则，加高 `tbParaTranzSegmented` 分段选项卡内边距，移除列表项与 Delegate 冲突的重复内边距，新增 `QPushButton[tbParaTranzBindBtn="true"]:disabled` 禁用弱化样式及 `QSplitter[tbParaTranzSplitter="true"]::handle` 1px 竖向分隔线（全量使用 `palette(...)` 语义色）。
- 修改 [test_paratranz_panel_polish.py](../../../../tests/ui/test_paratranz_panel_polish.py) 与 [test_paratranz_navigation_flow.py](../../../../tests/ui/test_paratranz_navigation_flow.py)：新增空态卡片防裁切与无项目隐藏导航测试、项目列表行高/选中对比度像素校验及等宽工具栏测试，并更新 `test_narrow_root_keeps_group_controls_and_empty_state_inside_content` 在隐藏导航时对空态卡片 `9pt`/`14pt` 完整高度的断言。

## 验证

```powershell
.venv\Scripts\python.exe -m pytest tests/ui/test_paratranz_panel_polish.py tests/ui/test_paratranz_navigation_flow.py tests/ui/test_paratranz_project_panel_layout.py tests/ui/test_paratranz_theme_migration.py tests/ui/test_paratranz_interaction_consistency.py tests/ui/test_paratranz_layout_stability.py tests/ui/test_paratranz_readable_controls.py tests/ui/test_paratranz_secondary_state.py tests/ui/foundation/test_visual_style.py -q
.venv\Scripts\python.exe -m ruff check src tests
.venv\Scripts\python.exe -m ruff format --check src tests
```

- ParaTranz UI、导航流、主题迁移、布局与可读性回归套件（9 个文件共 175 项）：全部通过（`175 passed`），包含浅/深色及 `9pt`/`14pt` 空态卡片无裁切验证、项目列表选中指示条与文字对比度像素校验、以及样式表无硬编码 hex 校验。
- `ruff check src tests` 与 `ruff format --check src tests`（2860 个文件）：全部通过。
- 未完成项与环境说明：
  - 可选 PyQt 辅助技能 `pyqt-widgets` 与 `pyqt-styling` 在当前环境不可访问，未加载使用，本次沿用仓库现有 `ThemeService` 与纯调色板 QSS 模式实现。
  - `tests/ui/test_paratranz_management_dpi.py`（3 项）此前运行在沙箱内因读取工作区外的 `C:\Users\admin\AppData\Local\TransBridge\storage-location.json` 触发 `PermissionError` 失败，未在沙箱外执行。
  - 界面测试运行于 Qt `offscreen` 平台，建议在本地桌面窗口实际打开 ParaTranz 管理页确认最终视觉效果。
