# ParaTranz 管理面板三阶段 UI 优化计划

- **状态**：已确认
- **关联需求 / 文档**：ParaTranz 管理模式视觉统一与交互体验优化（三阶段）
- **开发模式**：`bm-dev`（主会话顺序推进 S01 → S02 → S03 → QA → `bm-chronicle`）

## 目标与非目标

### 目标
1. **阶段一（视觉统一与布局缺陷修复）**：将 ParaTranz 面板全量按钮、输入框、表格、卡片容器统一接入 `foundation` 主题体系（纯 `palette(...)` 驱动、禁止硬编码控件 `font-size`），隐藏表格冗余行号列，重分配词条页与历史页核心列宽，修复导出页全宽按钮与空白占位，隔离讨论页关闭操作与发送回复按钮，并本地化历史记录字段/时间显示。
2. **阶段二（信息架构瘦身与统一分页）**：精简顶部 `ParaTranzNavigation` 层级与同步状态提示，使用 `FilterFlowLayout` 合并文件/历史/贡献页面的冗余多行工具栏与筛选栏，将词条页分页移至底部并统一 `HistoryPager`、`StringsTab` 与 `TermsTab` 的底部翻页体验。
3. **阶段三（体验精修与工作流联动）**：左侧项目列表接入双行自适应卡片委托与本地工程同步目标徽章（消除横向滚动条），概览页升级为 Hero 卡片 + 多段进度条（复用 `paint_stage_track` + `TranslationProgressLegend`）+ 等高 KPI 卡片，术语页增加关键词搜索与双击编辑，文件页支持双击直接跳转词条页按文件筛选。

### 非目标
- 不修改 ParaTranz HTTP API 客户端逻辑、权限模型及后端业务规则。
- 不改变既有公共信号、页签索引顺序（`ParaTranzWidget._tabs` 9 页索引）及自动化测试依赖的核心控件属性名/行为契约。

## 关键约束与既有契约

1. **QSS 字体与调色板约束**：禁止在 QSS 中为 `QPushButton`、`QTabBar`、`QLineEdit`、`QComboBox`、`QSpinBox`、`QTableView` 硬编码 `font-size`；颜色使用 `palette(...)`，兼容浅色/深色主题切换与 1.25x/1.5x/2.0x DPI 缩放。
2. **稳定几何与测试契约**：
   - `ParaTranzWidget._tabs` 保留 9 个原始页面索引；`ParaTranzNavigation.groups` / `pages` 保留 `QTabBar` 及 `project_label`（`ElidedLabel`）。
   - `ProjectListPanel` 保留精确按钮文本 `{"刷新", "新建", "设为同步目标"}`、`item.text()` 纯项目名、`_status` 精确状态文案及 `minimumSizeHint().width() <= 200`。
   - `FilesTab._det_id.parentWidget()` 保持为 `QGroupBox`；`_show_progress` 不改变 `_table` 顶部 Y 坐标。
   - `ExportTab._set_busy` 不改变 `_trigger_btn` 的 Y 坐标。
   - `IssuesTab._set_title` 不改变 `_content_view.geometry().y()`。
   - `StringsTab` 不引入含 `"双击"` 文本的 `QLabel`。
   - `TermsTab` `_prev_btn` / `_next_btn` X 坐标在页码文本变化时保持固定；`ContributionTab._lbl_total_scores` X 坐标保持固定。
   - 所有数据表禁止使用 `QHeaderView.ResizeMode.ResizeToContents`，保持 `configure_stable_table_columns` 稳定列宽。
3. **文件体积约束**：新增公共基元模块与委托模块，确保修改后的生产文件保持内聚（不超过 500 行）。

## Story 列表

### Story 1：视觉统一、列宽重分配与导出/布局缺陷修复
- **文件落点**：
  - 新增 `src/transbridge/ui/foundation/paratranz_panel_style.py`
  - 修改 `src/transbridge/ui/foundation/visual_style.py`
  - 新增 `src/transbridge/ui/paratranz/_ui_primitives.py`
  - 修改 `files_tab.py`、`strings_tab.py`、`string_query_feedback.py`、`terms_tab.py`、`members_tab.py`、`contribution_tab.py`、`export_tab.py`、`issues_tab.py`、`history_tab.py`
- **验收标准**：
  - 所有 ParaTranz 页面按钮、输入框、表格、分组框/卡片容器与主壳视觉统一，表格隐藏行号列且无 `ResizeToContents`。
  - `StringsTab` 与 `HistoryTab` 的原文/译文与修改前/后列获主要宽度。
  - `ExportTab` 刷新按钮不再拉伸全宽，操作区顶部无固定空白，时间与耗时可读格式化。
  - `IssuesTab` 关闭按钮位于顶部标题行，不与发送回复按钮邻近。
  - `HistoryTab` 操作类型与字段显示本地化中文，时间戳无 `T`。

### Story 2：信息架构瘦身与统一分页
- **文件落点**：
  - 修改 `navigation.py`、`widget.py`、`files_tab.py`、`strings_tab.py`、`terms_tab.py`、`history_tab.py`、`history_pager.py`、`contribution_tab.py`
- **验收标准**：
  - `ParaTranzNavigation` 顶部展示清晰项目标题、可选“当前同步目标”徽章与轻量一/二级导航栏。
  - `FilesTab`、`HistoryTab`、`ContributionTab` 使用 `FilterFlowLayout` 收敛多行控件，在宽屏下单行紧凑展示，在窄屏与 14pt 字体下不溢出。
  - `StringsTab` 分页移至底部并具备 `上一页`/`下一页`、页码与每页条数；`TermsTab` 具备底部页码跳转且翻页按钮 X 坐标稳定；`HistoryPager` 接入统一样式。

### Story 3：体验精修与高频工作流联动
- **文件落点**：
  - 新增 `src/transbridge/ui/paratranz/project_item_delegate.py`
  - 修改 `project_panel.py`、`overview_tab.py`、`terms_tab.py`、`files_tab.py`、`strings_tab.py`、`widget.py`
- **验收标准**：
  - `ProjectListPanel` 隐藏横向滚动条，采用双行委托展示项目名、语言对、成员数与当前同步目标徽章。
  - `OverviewTab` 呈现 Hero 摘要卡片、圆角多段进度条（含图例）与对齐的 KPI 卡片。
  - `TermsTab` 支持工具栏关键词搜索（透传 `text=` 参数）与双击行直接编辑。
  - `FilesTab` 双击文件行切换至 `StringsTab` 并按该文件 ID 筛选词条。

## 验证策略
- 运行全部 ParaTranz UI 测试（含 `test_paratranz_management_dpi.py`、`test_paratranz_navigation_flow.py`、`test_paratranz_layout_stability.py`、`test_paratranz_project_panel_layout.py`、`test_paratranz_readable_controls.py`、`test_paratranz_interaction_consistency.py`、`test_paratranz_secondary_state.py` 及新增回归 `tests/ui/test_paratranz_panel_polish.py`）。
- 运行视觉壳回归测试 `tests/ui/test_modern_workbench_visual_shell.py`。
- 运行 `.venv\Scripts\ruff.exe check src tests` 与 `.venv\Scripts\ruff.exe format --check src tests`。
- 使用 `scratch/` 离屏渲染脚本对改造后页面生成 PNG 截图进行视觉检查，确认后清理任何临时产物。
