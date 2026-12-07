# 项目术语工作台内容优先 UX 重构、样式统一与零布局偏移（S01–S03）

- **日期**：2026-12-07
- **Feature**：[terminology-workbench-ux-overhaul](../../../plans/terminology-workbench-ux-overhaul/plan.md)
- **状态**：S01～S03 已完成并通过 QA

## 背景与目标

原「项目术语」工作台（`TerminologyWindow`）首屏由中转动作卡和底层提取配置占据，`查看与编辑术语…` 与 `处理冲突` 需再弹二级窗口，同时存在双 Primary 主按钮竞争、下拉框不带省略控制、`OperationNotice` 多行折行引发垂直跳动及主窗视觉风格未与共享任务壳对齐等问题。本轮实施 S01～S03，将工作台重构为内容优先、单窗直接可操作且与 `ui-layout-stability`、`ui-foundation-framework` 对齐的一体化工作区。

## 核心改动

### 1. S01：内容优先主工作区与轻量化提取弹窗
- **主工作区承载核心视图**（`src/transbridge/ui/tools/terminology/object_views.py`、`effective_view.py`、`draft_view.py`、`window.py`、`workflow_controller.py`、`conflict_review_controller.py`）：
  - `TermsView` 在主工作区 `#terminologyWorkspaceCard` 中直接托管 `EffectiveTermsView`、`DraftView`、`ConflictsView`、`SourceBrowser` 与构建进度页 `TerminologyBuildProgressCard`，移除 `editor_dialog` 与 `conflict_dialog` 嵌套弹窗。
  - 新增 `src/transbridge/ui/tools/terminology/empty_onboarding.py`：提供 `TerminologyEmptyState`（尚无术语时的居中引导空态，直接提供「从项目提取术语…」与「导入术语…」）和 `TerminologyBuildProgressCard`（提取期间原地替换主工作区并在取消/完成后自动恢复原视图）。
  - 离开 `ConflictsView` 切换页面或关闭 `TerminologyWindow` 时统一受 `ConflictReviewController.allow_leave` 保护。
- **提取配置与缓存维护收拢**（`src/transbridge/ui/tools/terminology/extract_dialog.py`、`build_view.py`、`schemes_view.py`、`extraction_cache_actions.py`、`export_controller.py`）：
  - 新增 `TerminologyExtractDialog` 承载 `BuildView`、`ExtractionOptionsView` 与提取缓存操作；打开时静默执行 `run_preflight(repair=False, refresh_assets=False)`，点击提取后自动关闭弹窗并将构建状态交由主窗跟踪。
  - 全量导出与提取缓存清理入口收拢至 `TerminologySchemesView` 的 `更多…` 菜单；移除 `TerminologyExportController` 底部多余横条（保留隐藏 compat 按钮供既有测试与信号复用）。

### 2. S02：视觉风格统一与零布局偏移
- **统一表面与控件皮肤**（`src/transbridge/ui/foundation/visual_style.py`、`workbench_shell.py`、`schemes_view.py`、`extraction_options.py`、`term_filters.py`、`conflicts_view.py`、`source_browser.py`）：
  - `terminologyWorkbenchSurface` 与 `terminologyObjectPages` 使用标准 `palette(window)` 灰底；核心工作区使用 `#terminologyWorkspaceCard` 圆角卡片与 `#shellModeSelector` 分段切换。
  - `更多…` 菜单按钮启用 `tbTerminologyMenuButton` 内边距与指示器偏移规则；`导入术语…` 降为次按钮，主窗同一时刻仅保留一个 Primary 主动作。
  - 筛选栏、方案栏、提取配置与冲突风险选择器统一采用 `ElidedComboBox` + `ComponentKind.INPUT`。
- **零垂直布局偏移与屏幕适配**（`operation_notice.py`、`workflow_bar.py`、`task_dialog.py`、`window.py`）：
  - `OperationNotice` 固定为 `38px` 单行反馈槽（`_NoticeLabel(StatusLabel)` 保持 `.text()` 返回完整文本），超长消息自动省略并启用右侧 `详情…` 按钮查看完整只读详情；`TerminologyWorkflowBar` 固定 `32px` 单行省略槽（`_WorkflowDetailLabel`）。
  - `TerminologyTaskDialog` 采用固定 `#tbDialogHeaderBar` + `QScrollArea` + 固定 `#tbDialogFooterBar`（`完成并返回` 固定于底栏不随滚动消失）。
  - 在 `task_dialog.py` 提取共享辅助函数 `fit_window_to_screen`，并在 `TerminologyWindow.__init__` 默认尺寸阶段按屏幕可用区域限幅，避免小屏/离屏环境下溢出同时保留调用方显式 `resize(...)` 行为。

### 3. S03：回归测试与布局稳定性验证
- 新增 `tests/ui/tools/terminology/test_terminology_ux_layout_stability.py`（8 个用例）：覆盖浅色/深色主题与 `920×620` / `1180×760` 窗口下工作流状态、标签页及长短提示反馈的 `0 px` 垂直布局偏移，以及提取弹窗自动预检、主窗构建进度恢复、任务弹窗底栏固定与单一 Primary 主按钮约束。
- 对齐 `tests/ui/tools/terminology/` 下 12 个依赖旧弹窗或未显示主窗的测试文件，保持底层并发取消、分页过滤与未保存保护断言完整。

## 变更文件统计

- `git diff --stat`：32 个已跟踪文件修改（`+547 / -332` 行），另新增 3 个实现/测试文件（`empty_onboarding.py`、`extract_dialog.py`、`test_terminology_ux_layout_stability.py`）与 1 个方案文件（`plans/terminology-workbench-ux-overhaul/plan.md`）。

## 验证记录

1. **重点回归与零布局偏移专项（沙盒内）**：
   - `.\.venv\Scripts\python.exe -m pytest tests/ui/tools/terminology/test_terminology_ux_layout_stability.py -v --tb=short` -> `8 passed`。
   - `.\.venv\Scripts\python.exe -m pytest tests/ui/tools/terminology/test_browsing_failures.py tests/ui/tools/terminology/test_conflict_evidence_panel.py tests/ui/tools/terminology/test_conflict_judgment_presentation.py tests/ui/tools/terminology/test_terminology_ux_layout_stability.py -q --tb=short` -> `23 passed`。
2. **术语工作台与控件视觉一致性全量测试（`BypassSandbox: true`，原因：Windows AppContainer 沙盒内 `publish_project` 的 `os.link` NTFS 硬链接触发 `WinError 5` 拒绝访问）**：
   - `.\.venv\Scripts\python.exe -m pytest tests/ui/tools/terminology tests/ui/foundation/test_control_visual_consistency.py -q --tb=short -m "not integration and not llm"` -> `360 passed, 0 failed`（耗时 58.88s）。
3. **静态检查与代码格式（沙盒内）**：
   - `.\.venv\Scripts\ruff.exe check src tests` -> `All checks passed!`
   - `.\.venv\Scripts\ruff.exe format --check src tests` -> `2896 files already formatted`
   - `git -c core.safecrlf=false diff --check` -> 退出码 0（无空白或行尾错误）。
4. **未覆盖范围与限制说明**：
   - 本次 UI 验证均基于 Qt 离屏（offscreen）平台自动测试；未手工启动可见桌面窗口在多 DPI / 实机高分屏下逐帧目视检查；也未运行 `-m integration` 或 `-m llm` 外部联调测试。
