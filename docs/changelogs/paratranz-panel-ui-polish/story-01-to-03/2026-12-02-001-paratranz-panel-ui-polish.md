# ParaTranz 管理面板三阶段 UI 优化

2026-12-02 · paratranz-panel-ui-polish · story-01-to-03 · 001

分三阶段完成 ParaTranz 管理面板的视觉统一、信息架构瘦身与交互体验精修，使其与主壳现代浅/深色主题对齐，同时保留既有的页面索引、键盘焦点、布局稳定性与高 DPI 契约。

## 变更

### 阶段一：视觉统一、列宽重分配与布局缺陷修复
- 新增 [paratranz_panel_style.py](../../../../src/transbridge/ui/foundation/paratranz_panel_style.py) 并接入 [visual_style.py](../../../../src/transbridge/ui/foundation/visual_style.py)：补充纯 `palette(...)` 驱动、无字号硬编码的卡片分组框、KPI 磁贴、信息芯片、下划线一级导航、分段切换栏、子标签页、列表及多行/日期输入样式。
- 新增 [_ui_primitives.py](../../../../src/transbridge/ui/paratranz/_ui_primitives.py)：提供统一样式辅助（`style_paratranz_button`、`style_paratranz_input`、`style_paratranz_card_group`、`style_paratranz_table`、`right_align_item`、`make_inline_filter_group`、`format_paratranz_timestamp`、`format_export_duration`、`SegmentedOverviewProgressBar`、`StringsPagerBar`、`safe_bound_project_id`）。
- 统一全量表格隐藏左侧行号列（`verticalHeader().setVisible(False)`）、开启交替行底色、关闭硬网格线，并应用 `ComponentKind.TABLE`：
  - [files_tab.py](../../../../src/transbridge/ui/paratranz/files_tab.py)：进度条移至分割区底部消除空闲留白，详情卡收紧为 3 行网格并格式化创建/更新时间，数值列右对齐。
  - [strings_tab.py](../../../../src/transbridge/ui/paratranz/strings_tab.py) 与 [string_query_feedback.py](../../../../src/transbridge/ui/paratranz/string_query_feedback.py)：重分配列宽以释放 `原文` / `译文` 列空间，统一按钮与输入样式。
  - [terms_tab.py](../../../../src/transbridge/ui/paratranz/terms_tab.py) 与 [term_dialogs.py](../../../../src/transbridge/ui/paratranz/term_dialogs.py)：抽离 `TermFormDialog` / `TermHistoryDialog` 并由 `terms_tab.py` 保留导出，移除 `TermHistoryDialog` 的 `ResizeToContents` 改用稳定列宽。
  - [members_tab.py](../../../../src/transbridge/ui/paratranz/members_tab.py)、[contribution_tab.py](../../../../src/transbridge/ui/paratranz/contribution_tab.py)：统一按钮/输入框/表格/汇总卡片样式，数值列右对齐，格式化时间显示。
  - [export_tab.py](../../../../src/transbridge/ui/paratranz/export_tab.py)：修复全宽 `刷新导出信息` 按钮与操作区顶部固定留白，改为 3 列 KPI 指标卡 + 紧凑时间/耗时元信息（`2026-12-02 14:00:59`、`15.7 秒`），将 `下载导出包` 设为主按钮。
  - [issues_tab.py](../../../../src/transbridge/ui/paratranz/issues_tab.py)：将 `关闭讨论` / `重开讨论` 移至右侧标题栏，与底部 `发送回复` 主按钮隔离，统一输入只读底色与占位提示。
  - [history_tab.py](../../../../src/transbridge/ui/paratranz/history_tab.py)：释放 `修改前` / `修改后` 列宽，本地化操作类型与字段名称（如 `edit → 编辑`、`translation → 译文`），格式化时间戳。

### 阶段二：信息架构瘦身与统一分页
- 修改 [navigation.py](../../../../src/transbridge/ui/paratranz/navigation.py) 与 [widget.py](../../../../src/transbridge/ui/paratranz/widget.py)：重构顶部项目 Header（新增绑定匹配时的 `当前同步目标` 芯片徽章）、轻量下划线一级导航与分段二级导航，空态改用居中卡片并监听绑定变更信号刷新同步状态。
- 修改 [files_tab.py](../../../../src/transbridge/ui/paratranz/files_tab.py)、[history_tab.py](../../../../src/transbridge/ui/paratranz/history_tab.py)、[contribution_tab.py](../../../../src/transbridge/ui/paratranz/contribution_tab.py)：使用 `FilterFlowLayout` 收敛多行工具栏与筛选表单，宽屏单行紧凑展示、窄屏自动流式换行。
- 修改 [history_pager.py](../../../../src/transbridge/ui/paratranz/history_pager.py)、[strings_tab.py](../../../../src/transbridge/ui/paratranz/strings_tab.py)、[terms_tab.py](../../../../src/transbridge/ui/paratranz/terms_tab.py)：将词条分页下移至底部统一翻页栏（`StringsPagerBar`，含 `上一页` / `下一页` / `页码` / `每页`），`TermsTab` 统一 `上一页` / `下一页` 文案并新增右侧页码跳转（保持既有按钮 X 坐标稳定），`HistoryPager` 接入 `FilterFlowLayout` 与统一样式。

### 阶段三：体验精修与高频工作流联动
- 新增 [project_item_delegate.py](../../../../src/transbridge/ui/paratranz/project_item_delegate.py) 并修改 [project_panel.py](../../../../src/transbridge/ui/paratranz/project_panel.py)：关闭项目列表横向滚动条，使用双行自适应委托渲染项目名、语言对/成员数副文与本地工程 `同步目标` 徽章，同时保持 `QListWidgetItem.text()` 与既有按钮文本不变。
- 抽离 [project_dialogs.py](../../../../src/transbridge/ui/paratranz/project_dialogs.py) 并重构 [overview_tab.py](../../../../src/transbridge/ui/paratranz/overview_tab.py)：顶部升级为 Hero 摘要卡片与流式元数据芯片，进度区复用 `paint_stage_track` 与 `TranslationProgressLegend` 呈现圆角多段进度条，下方 5 个等宽 KPI 卡片分离数值与单行占比确保基线对齐。
- 修改 [terms_tab.py](../../../../src/transbridge/ui/paratranz/terms_tab.py)：工具栏增加关键词搜索框（回车透传 `text=` 参数，清空自动重置刷新）与双击行快速编辑。
- 修改 [files_tab.py](../../../../src/transbridge/ui/paratranz/files_tab.py)、[strings_tab.py](../../../../src/transbridge/ui/paratranz/strings_tab.py)（将表格渲染辅助移至 [_strings_common.py](../../../../src/transbridge/ui/paratranz/_strings_common.py)）与 [widget.py](../../../../src/transbridge/ui/paratranz/widget.py)：支持双击文件行直接切换至词条页并按文件 ID 筛选（含异步文件列表未就绪时的挂起筛选）。

### 测试与计划文档
- 新增 [test_paratranz_panel_polish.py](../../../../tests/ui/test_paratranz_panel_polish.py)（10 项回归测试）并更新 [test_paratranz_secondary_state.py](../../../../tests/ui/test_paratranz_secondary_state.py) 的格式化导出时间断言。
- 创建实现计划 [plan.md](../../../../plans/paratranz-panel-ui-polish/plan.md) 并更新 [plans/INDEX.md](../../../../plans/INDEX.md)。

## 验证

在沙盒内以独立 `LOCALAPPDATA`（`scratch/localappdata`）与 Qt `offscreen` 平台执行以下检查（绕开 Windows 沙盒 `AppData\Local\TransBridge` 权限限制及 pytest collection 时 `faiss` DLL 与 `faulthandler` 的 `0xc0000008` 冲突使用 `-p no:faulthandler`）：

- 全部 ParaTranz UI 与视觉壳回归（含真实 1.25x / 1.5x / 2.0x DPI 缩放测试 `test_paratranz_management_dpi.py`、`test_paratranz_account_refresh.py`、`test_paratranz_panel_polish.py` 等 20 个测试文件），**371 passed**：
  ```powershell
  .venv\Scripts\python.exe -m pytest -p no:faulthandler $files tests/ui/test_modern_workbench_visual_shell.py -q
  ```
- 基础样式表测试 `tests/ui/foundation/test_visual_style.py`，**3 passed**：
  ```powershell
  .venv\Scripts\python.exe -m pytest -p no:faulthandler tests/ui/foundation/test_visual_style.py -q
  ```
- 全仓静态检查与格式检查，全部通过（2859 个文件已格式化）：
  ```powershell
  .venv\Scripts\ruff.exe check src tests
  .venv\Scripts\ruff.exe format --check src tests
  ```
- 使用 `scratch/render_paratranz_preview.py` 离屏渲染 `ParaTranzWidget` 7 个核心页面（概览、文件、词条、术语、导出、讨论、历史记录）PNG 并逐张目视复核，确认无重叠、无溢出且日期列无截断。

## 遗留项

- 按 `bm-dev/references/pyqt-skills.md` 约定需配合使用 `pyqt-widgets` 与 `pyqt-styling` 辅助技能，但当前工作区/沙盒环境中该两项技能不可用（未出现在可用技能列表且访问 `~/.codex/skills/` 权限受限），本次实现完全依据仓库既有 PyQt6 UI Foundation 规范与测试契约完成。
- 本次验证覆盖 ParaTranz UI 全套自动化测试、视觉壳测试及离屏渲染截图检查，未运行与本次改动无关的后端全仓测试，未在真实 ParaTranz 线上账号下做手工联机点击验收。
