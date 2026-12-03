# 高频工具、设置与条件操作条（Batch 3）

2026-12-03 · `maintenance/ui-interaction-hardening`

本批覆盖审查报告 P1-02～04、P1-09～11、P1-15、P1-19、P1-26～29、P1-34、P1-37、P2-01、P2-03、P2-11～13、P2-15。下列源码路径相对于 `src/transbridge/ui/`。

## 改动

- **工作台。** `workbench/selection_actions_bar.py` 采用现有的 `FilterFlowLayout`，让计数与五个按钮随当前宽度换行。`foundation/control_visual_style.py` 为紧凑按钮设置实际间距和最小高度。`workbench/workflow_mixin.py` 在从操作条清除最后一个选区时将焦点交回表格，保留原来的批量操作、信号和标签菜单锚点。
- **任务中心与桌面外壳。** `shell/task_center.py` 的三个分类使用统一列表。操作区根据实际选区和任务能力显示按钮，并保留无障碍名称、相对 Tab 顺序与忙态限制。当前操作失效时焦点返回列表。`notification_view.py`、`task_navigation.py` 展示完整错误和任务诊断。`command_palette_qt.py`、`project_creation_form.py` 的列表支持省略和全文提示。`project_open_choice_dialog.py` 按当前调色板和像素比绘制图标。`about_dialog.py`、`close_progress.py`、`paratranz_auth.py` 的正文、进度与动作也接入主题组件。
- **设置与编码。** `foundation/preview.py` 复用实际主按钮、禁用按钮、输入、状态徽章和表格。在预览子树里以候选调色板解析同一套组件样式，使尚未应用的明暗切换能被真实绘制。`settings/center_layout.py`、`page_common.py`、`advanced_page.py`、`ai_defaults_page.py`、`ai_service_page.py`、`embedding_page.py`、`paratranz_page.py`、`terminology_page.py` 和 `task_results_page.py` 统一业务字段、按钮和窄窗排版。环境管理的密钥在切换 Embedding 模式后仍为只读。`storage_page.py`、`storage_restart.py`、`text_encoding_fields.py` 和 `project_text_encoding_dialog.py` 统一只读路径、迁移进度与保存动作。
- **AI 翻译工具。** `tools/ai_translator/task_history_dialog.py` 以当前选区显示可用操作。主动清空后，定时刷新、行重排、删除或重载记录均维持空选。`task_recovery_prompt.py`、`_llm_log_viewer.py` 统一恢复与只读日志。`task_sources_view.py` 支持省略路径并查看全文，保留拖放。`postprocess_view.py` 合并重复的分组边框。`embedding_model_dialog.py` 统一模型列表、指南和下载操作，把下载线程移至 `embedding_download_worker.py`。任务合入沿用 Batch 2 已实现的空选保护，本批回归覆盖历史入口及成果身份。
- **智能助手。** `tools/smart_assistant/attachment_dialog.py`、`change_preview_view.py`、`result_review.py`、`request_timeline_view.py` 统一附件、审阅、时间线和只读正文。`request_binding.py`、`request_list_view.py`、`submission_scope.py`、`conversation_presentation.py` 在范围、选区或主题变化时更新对应视图。`routing_recovery_binding.py` 与 `request_input_binding.py` 支持复制未接纳的多行输入及诊断。`quick_actions.py`、`theme_support.py` 让快捷动作跟随应用字号，空间不足时可通过键盘打开“更多”，技能菜单锚定当前可见的入口。
- **ParaTranz 分页。** `paratranz/terms_tab.py`、`contribution_tab.py` 的筛选和翻页操作可换行，日期框按字体度量留宽。`history_pager.py`、`history_tab.py` 区分输入、步进、刷新和程序回填。页码延迟追踪，提交前通过 `interpretText()` 取得完整值，输入多位数或点击相邻操作只发出对应请求。
- **文件处理。** `operations/write_scheme_fields.py`、`plan_dialog.py`、`execution_dialog.py` 保留一层写回方案分组，并统一执行进度、只读回执和动作。`tools/fomod/form_view.py` 与 `fomod_panel.py` 统一输入、输出、高级和结果分组，保留执行中的操作限制。

## 验证结果

- 功能、布局和相关调用入口按 pytest 节点去重共 **1,443 项通过**。分组统计为基础主题 157、设置 83、工作台与 Shell 212、ParaTranz 102、文件处理 69、AI 工具 148、助手 537、调用入口 156。组间共享 21 项。助手组包含 Windows 原生后端运行的 12 项。
- 设置页以 720×480、14pt 验证；工作台另以 500px、14pt、99,999 条验证换行、Tab 顺序、禁用状态与焦点归位。150% Qt 缩放下复测设置、分页、写回、FOMOD、工作台和工程图标，共 25 项通过。预览测试读取渲染像素，并检查预览框草稿、文本选区、焦点和外部对话框的实际颜色。
- 全库 Ruff 代码检查通过，格式检查通过（2,875 个文件）。本批修改的手写生产文件均在 500 行以内。网络相关测试使用本地夹具，未连接生产 ParaTranz、LLM 或模型下载服务。尚未在物理多屏之间拖动窗口或用屏幕阅读器人工走查。

## 整窗性能复验

`tests/performance/test_ui_foundation_performance.py` 的 8 项中有 7 项通过。`test_final_gui_foundation_profile_enforces_budgets_with_advisory_theme_switch` 首次和独立复跑均在子进程的 300 秒上限处超时。该测试包含多轮整树创建、主题切换和生命周期采样，整套窗口性能预算未获验证。

另用相同的 48 条合成数据和离屏窗口树短测。对照进程从 HEAD 读取本批改动的已跟踪生产模块，其余模块继续使用工作区版本。当前版本直接从工作区载入。分别预热两次并采八次切换，含事件处理的中位数为 931 ms 和 659 ms，两个版本均出现超过 850 ms 的样本。这组短测无法确定整套测试超时的归因，也无法量化性能改善幅度。

## 复验命令

使用仓库锁定环境，常规 Qt 回归设为 `offscreen`。下列 PowerShell 命令可从仓库根目录重跑。助手套件按文件分进程执行，以 Windows 后端单独运行需要 HWND 的用例。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$groups = [ordered]@{
    foundation = @(
        'tests/ui/foundation'
        'tests/ui/test_workbench_theme_migration.py'
        'tests/ui/test_shell_theme_migration.py'
        'tests/ui/test_paratranz_theme_migration.py'
        'tests/ui/tools/test_ai_translator_theme_migration.py'
        'tests/ui/tools/test_fomod_theme_migration.py'
        'tests/ui/operations/test_theme_migration.py'
        'tests/ui/test_dialogue_input_visuals.py'
        'tests/ui/test_inline_edit_recovery.py'
    )
    settings = @(
        'tests/ui/test_settings_component_presentation.py'
        'tests/ui/test_settings_responsive_layout.py'
        'tests/ui/test_settings_keyboard_navigation.py'
        'tests/ui/test_settings_connection_feedback.py'
        'tests/ui/test_project_text_encoding.py'
        'tests/ui/test_storage_settings.py'
        'tests/ui/test_task_result_settings.py'
        'tests/ui/test_ui_settings_dialog.py'
        'tests/ui/test_ai_concurrency_settings.py'
        'tests/ui/test_alignment_settings_menu.py'
        'tests/ui/test_dictionary_settings_menu.py'
    )
    ops = @(
        'tests/ui/tools/test_fomod_form_flow.py'
        'tests/ui/tools/test_fomod_theme_migration.py'
        'tests/ui/operations/test_fomod_execution_feedback.py'
        'tests/ui/operations/test_write_window_layout.py'
        'tests/ui/operations/test_write_schemes.py'
        'tests/ui/operations/test_scheme_comparison.py'
        'tests/ui/operations/test_operation_plan_layout_stability.py'
        'tests/ui/operations/test_operation_plan_presenter.py'
        'tests/ui/operations/test_write_execution_feedback.py'
        'tests/ui/operations/test_write_text_encoding.py'
    )
    shell = @(
        'tests/ui/workbench/test_workbench_ui_polish.py'
        'tests/ui/test_cancel_application_close.py'
        'tests/ui/test_command_palette_help.py'
        'tests/ui/test_desktop_task_navigation.py'
        'tests/ui/test_help_and_about.py'
        'tests/ui/test_notification_recovery.py'
        'tests/ui/test_paratranz_auth_notice.py'
        'tests/ui/test_project_creation_form.py'
        'tests/ui/test_start_center_guided_project.py'
        'tests/ui/test_task_center.py'
        'tests/ui/test_accessibility_contracts.py'
        'tests/ui/test_shell_theme_migration.py'
        'tests/ui/test_start_center_responsive_layout.py'
        'tests/ui/test_start_center_multi_plugin.py'
        'tests/ui/test_workbench_theme_migration.py'
        'tests/ui/test_workbench_context_layout.py'
        'tests/ui/test_workbench_filter_layout.py'
        'tests/ui/test_remote_target_layout.py'
        'tests/ui/foundation/test_layout_stability_components.py'
        'tests/ui/foundation/test_accessibility_theme_matrix.py'
        'tests/ui/workbench/test_selection_actions_bar.py'
        'tests/ui/test_project_open_choice_dialog.py'
    )
    pagination = @(
        'tests/ui/test_paratranz_filter_pagination.py'
        'tests/ui/test_paratranz_navigation_flow.py'
        'tests/ui/test_paratranz_layout_stability.py'
        'tests/ui/test_paratranz_panel_polish.py'
        'tests/ui/test_paratranz_profile_contribution_state.py'
        'tests/smart_assistant/tools/test_archive_catalog_parity.py'
    )
    ai = @(
        'tests/ui/tools/test_embedding_model_dialog.py'
        'tests/ui/tools/test_ai_quality_layout.py'
        'tests/ui/tools/test_ai_task_sources_view.py'
        'tests/ui/tools/test_ai_history_result_interactions.py'
        'tests/ui/tools/test_llm_log_popup.py'
        'tests/ui/tools/test_live_llm_logs.py'
        'tests/ui/tools/test_task_recovery_discovery.py'
        'tests/ui/tools/test_full_task_recovery_ui.py'
        'tests/ui/tools/test_ai_result_lifecycle.py'
        'tests/ui/tools/test_ai_task_history_ui.py'
        'tests/ui/tools/test_ai_result_identity_audit2.py'
        'tests/ui/tools/test_embedding_retrieval_config.py'
    )
    callers = @(
        'tests/ui/tools/test_ai_translator_task_layout.py'
        'tests/ui/tools/test_ai_project_task_scope.py'
        'tests/ui/tools/test_task_recovery_binding.py'
        'tests/integration/bootstrap/test_assistant_request_wiring.py'
        'tests/smart_assistant/test_runtime_v2_cancellation.py'
        'tests/ui/operations/test_execution_result_ui.py'
        'tests/ui/test_file_desk_integration.py'
        'tests/ui/test_fomod_journey.py'
        'tests/ui/test_paratranz_delete_confirmation.py'
        'tests/ui/test_paratranz_management_context.py'
    )
    profile = @(
        'tests/performance/test_ui_foundation_performance.py'
    )
}
foreach ($testFiles in $groups.Values) {
    uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider @testFiles
    if ($LASTEXITCODE) { throw 'pytest failed' }
}
$assistant = 'tests/ui/tools/smart_assistant'
$native = "$assistant/test_window_native_interaction.py"
$files = @(Get-ChildItem "$assistant/test_*.py" | Sort-Object Name)
for ($shard = 0; $shard -lt 4; $shard++) {
    $testFiles = @(for ($n = $shard; $n -lt $files.Count; $n += 4) {
        if ($files[$n].Name -ne 'test_window_native_interaction.py') { $files[$n].FullName }
    })
    uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider @testFiles
    if ($LASTEXITCODE) { throw 'Assistant pytest failed' }
}
$env:QT_QPA_PLATFORM = 'windows'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider $native

$env:QT_QPA_PLATFORM = 'offscreen'
$env:QT_SCALE_FACTOR = '1.5'
$scaled = @(
    'tests/ui/test_settings_component_presentation.py'
    'tests/ui/test_paratranz_filter_pagination.py'
    'tests/ui/operations/test_write_window_layout.py'
    'tests/ui/tools/test_fomod_form_flow.py'
    'tests/ui/workbench/test_selection_actions_bar.py'
    'tests/ui/test_project_open_choice_dialog.py'
)
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider @scaled
Remove-Item Env:QT_SCALE_FACTOR
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
```
