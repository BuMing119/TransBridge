# 项目术语工作台内容优先 UX 重构与样式统一计划

- **Feature slug**：`terminology-workbench-ux-overhaul`
- **状态**：已完成（S01～S03 全部实现并完成 QA，见[增量记录](../../docs/changelogs/terminology-workbench-ux-overhaul/story-01-to-03/2026-12-07-001-content-first-terminology-workbench.md)）
- **日期**：2026-12-07
- **关联能力**：[ui-layout-stability](../ui-layout-stability/plan.md)、[ui-foundation-framework](../ui-foundation-framework/plan.md)、[project-terminology-build-versioning-reporting](../project-terminology-build-versioning-reporting/plan.md)

## 目标

将「项目术语」工作台（`TerminologyWindow`）从“空壳按钮中转页 + 多层套娃弹窗”重构为**内容优先、直接可操作的单窗工作区**，并与 TransBridge 共享任务窗口视觉体系及 `ui-layout-stability` 零布局偏移规范完全统一：

1. 打开「项目术语」主窗后直接呈现核心工作区：
   - 尚无任何术语时呈现干净的居中引导空态（`从项目提取术语…` / `导入术语…`），不在首屏堆砌底层配置与缓存维护按钮。
   - 已有术语或存在草稿时，主工作区直接展示全宽表格与分段切换（`生效术语` / `待处理冲突` / `草稿编辑`，按需切换到`方案映射`），不再要求点击「查看与编辑术语…」或「处理冲突」再弹二级窗口。
   - 提取进行中直接在主工作区显示居中进度卡片并支持安全停止。
2. 将提取方式、模型信息、来源检查与提取缓存维护收敛至轻量化弹窗 `TerminologyExtractDialog`（由「提取术语…」/「重新提取术语…」打开，自动触发非侵入式来源检查，提交提取后自动收起弹窗并在主窗跟踪进度）。
3. 统一使用 `#tbDialogHeaderBar` / `palette(window)` 灰底 + `tbTaskSurface` 圆角白卡 / `#shellModeSelector` 分段切换 / `ElidedComboBox` / 单行常驻 `StatusFeedback` 式 `OperationNotice`（`详情…` 弹窗）/ `#tbDialogFooterBar` 视觉规范；消除双 Primary 主按钮竞争，确保状态切换、Tab 切换、主题切换与错误提示下核心控件垂直位移为 `0 px`。

## Story 拆解

### S01：内容优先主工作区与提取配置弹窗
- **验收标准**：
  - 主工作区直接承载 `EffectiveTermsView`（空态显示引导卡）、`DraftView`、`ConflictsView`、`SourceBrowser` 与构建进度卡片，移除 `editor_dialog` 与 `conflict_dialog` 嵌套弹窗。
  - 新增 `TerminologyExtractDialog` 承载 `BuildView`、`ExtractionOptionsView` 与 `ExtractionCacheActions`，打开时自动静默执行 `run_preflight(repair=False)`，点击「提取术语」提交后自动关闭弹窗回到主窗进度视图。
  - 冲突页切回其他视图或关闭窗口时继续受 `ConflictReviewController.allow_leave` 保护。
- **文件落点**：
  - 新增 `src/transbridge/ui/tools/terminology/empty_onboarding.py`
  - 新增 `src/transbridge/ui/tools/terminology/extract_dialog.py`
  - 更新 `object_views.py`、`effective_view.py`、`draft_view.py`、`window.py`、`workflow_controller.py`、`conflict_review_controller.py`、`asset_presentation.py`、`export_controller.py`

### S02：视觉风格统一与零布局偏移（`ui-layout-stability`）
- **验收标准**：
  - `terminologyWorkbenchSurface` / `terminologyObjectPages` 使用 `palette(window)` 灰底，核心工作区使用 `#terminologyWorkspaceCard` 圆角白卡；`更多…` 菜单按钮修正指示器间距；`导入术语…` 降级为次按钮，全屏同一时刻仅保留一个 Primary 主动作。
  - `TermFilterBar`、`ConflictsView`、`SourceBrowser`、`ExtractionOptionsView`、`TerminologySchemesView` 统一切换为 `ElidedComboBox` + `ComponentKind.INPUT`。
  - `OperationNotice` 固定为单行等高槽（`StatusLabel` + `详情…` 只读详情弹窗），`TerminologyWorkflowBar` 固定单行省略说明；`TerminologyTaskDialog` 使用固定 `#tbDialogHeaderBar` + `#tbDialogFooterBar`（`完成并返回` 固定于底栏）。
  - 同一窗口在不同工作流状态、视图切换与长短反馈文案下，关键区域垂直坐标保持 `0 px` 偏移。
- **文件落点**：
  - `src/transbridge/ui/foundation/visual_style.py`
  - `src/transbridge/ui/tools/terminology/workbench_shell.py`、`schemes_view.py`、`extraction_options.py`、`extraction_cache_actions.py`、`build_view.py`、`term_filters.py`、`conflicts_view.py`、`source_browser.py`、`workflow_bar.py`、`operation_notice.py`、`task_dialog.py`

### S03：回归测试对齐与布局稳定性专项验证
- **验收标准**：
  - 对齐 `tests/ui/tools/terminology/` 中依赖旧弹窗/旧控件结构的测试断言，保留原有业务与并发边界覆盖。
  - 新增 `tests/ui/tools/terminology/test_terminology_ux_layout_stability.py`，在浅色/深色主题、宽窄窗口（`920×620` / `1180×760`）、多状态/多视图切换和长短反馈下验证 `0 px` 布局偏移、无遮挡裁切、未保存冲突保护与任务子弹窗结构。
  - 全量 `tests/ui/tools/terminology`、`test_control_visual_consistency.py`、`ruff check`、`ruff format --check` 与 `git diff --check` 全部通过。

## 完成与验证摘要

- 2026-12-07：S01～S03 全部完成；`tests/ui/tools/terminology` + `tests/ui/foundation/test_control_visual_consistency.py`（`-m "not integration and not llm"`）**360 passed**，`ruff check` / `ruff format --check` / `git diff --check` 全部通过。详情见[增量记录](../../docs/changelogs/terminology-workbench-ux-overhaul/story-01-to-03/2026-12-07-001-content-first-terminology-workbench.md)。
