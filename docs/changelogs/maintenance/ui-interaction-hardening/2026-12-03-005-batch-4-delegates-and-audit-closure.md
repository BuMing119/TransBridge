# 自绘、兼容入口与 UI 审查收尾（Batch 4）

2026-12-03 · `maintenance/ui-interaction-hardening`

## 本批交付

- **P1-16 · 独立 API 配置窗。** `paratranz/config_dialog.py` 保留兼容导出、原有验证及保存信号，取消固定窗体尺寸，让帮助链接按实际宽度换行。字段、进度与按钮使用统一组件。连接失败时显示经凭据脱敏的纯文本反馈，忙态期间阻止重复验证。离屏测试在宽 380px、14pt 的明暗主题中检查换行、忙态、重试和成功后的保存。
- **P2-08 · 工作台细节。** `workbench/progress_view.py` 采用主题进度条，显示或隐藏时保留布局位置，长状态可查看全文。`workbench/labels_view.py` 调整标签列表的宽度与省略方式，重命名和切换主题后保留完整名称与用户自选颜色。`foundation/components/__init__.py` 的主题分隔线被 `open_file_dialog.py`、`_parse_config_dialog.py`、`source_input_view.py` 共用。
- **P2-09 · 五个绘制委托。** `workbench/stage_row_paint.py` 集中管理画笔、画刷和阶段行的显示资源，按当前调色板和颜色组预先构建。`workbench/translation_table_delegate.py`、`dialogue/table_delegate.py`、`paratranz/strings_table_delegate.py` 保留七阶段底色、左条、隐藏文字和复选框。`paratranz/project_item_delegate.py` 与 `string_navigation.py` 根据字体安排双行。字体缓存采用值作键。视图和视口发出的换色事件合并处理，在下一次绘制前预热，避免在 Qt 遍历全局样式时触发对象回收。回归覆盖关闭后对象释放、同一视图换色、选中与禁用、90 行连续滚动。计数探针检验首次绘制和后续滚动复用预编译笔刷，本批未测绘制帧率。
- **P2-10 · 词典检索。** `tools/dictionary_lookup.py`、`tools/dictionary_results.py` 接入输入框与单层结果表面；委托按调色板编译高亮格式。词典在原文和译文中匹配，按 UTF-16 位置标记大小写折叠后的结果，支持非 BMP 字符。在已打开的窗口中验证过主题、字号、选中与禁用状态，以及四万行结果滚动。
- **P2-16 · 退役入口。** 现行 `workbench/widget.py` 只构造 Step2。旧 Step3、其提示覆盖层、旧统计面板均未发现可达的生产入口。两个现行 AI 成果入口使用 `TaskResultDialog`；旧 `_TranslationReportDialog` 保留直接构造的兼容测试，旧 `_BatchWidget` 仅查到定义。五个旧组件保留原实现，若恢复生产入口再统一。

## 55 组清点

按原报告编号逐项核对当前工作树。**41 组已关闭，13 组仍开放，1 组刻意延后。** 同一编号内尚有活跃界面残留即计入开放，包括已修复主要故障的 P0-02。以下路径相对于 `src/transbridge/ui/`。

### 仍开放

- **P0-02 混合规则排序**　空选误重排已修；规则表、动作框和删除／重置按钮仍欠统一样式。 [_rule_editor_widget.py](../../../../src/transbridge/ui/tools/ai_translator/_rule_editor_widget.py)
- **P1-08 工程、版本与快照**　删除快照已标危险；工程选择列表仍裸，快照上下文操作仍常驻。 [project_picker_dialog.py](../../../../src/transbridge/ui/project_picker_dialog.py)
- **P1-13 新建词条、批量阶段、资料窗**　批量改状态已统一；新建词条译文仍限高 70px，资料字段和活动表仍为原生外观。 [user_dialog.py](../../../../src/transbridge/ui/paratranz/user_dialog.py)
- **P1-14 私信与消息气泡**　会话摘要仍切 30 字，纯文本与服务器 HTML 共用富文本路径。 [mails_dialog.py](../../../../src/transbridge/ui/paratranz/mails_dialog.py)
- **P1-21 记录、上下文与任务搜索**　记录和上下文表仍缺外层表面，页签和搜索弹层未完全接入。 [quest_picker.py](../../../../src/transbridge/ui/dialogue/quest_picker.py)
- **P1-31 方案管理与移除映射**　归档、发布和删除确认已标语义；空选时仍可点击移除映射。 [manager_dialog.py](../../../../src/transbridge/ui/tools/terminology_profiles/manager_dialog.py)
- **P1-32 术语与历史检索表**　草稿与历史比较已修；历史检索仍有斑马纹且缺全文提示，生效术语表仍有网格。 [window.py](../../../../src/transbridge/ui/tools/history_search/window.py)
- **P1-33 AI 成果与相关表格**　润色、成果和合入已修；活跃的术语编辑、报告历史表仍有原生外框、网格和行头。 [_report_history_dialog.py](../../../../src/transbridge/ui/tools/ai_translator/_report_history_dialog.py)
- **P2-02 侧栏动画用色**　选中指示条已去掉颜色复制；固定混色端点和焦点笔仍逐帧计算。 [navigation_button.py](../../../../src/transbridge/ui/shell/navigation_button.py)
- **P2-04 术语、历史与导航长文本**　备注和历史仍切 60 字，导航提示切 200 字，项目和讨论提示不完整。 [history_tab.py](../../../../src/transbridge/ui/paratranz/history_tab.py)
- **P2-05 ParaTranz 详情分栏与简介**　术语历史表仍缺外层表面，项目说明／术语备注限高，部分分栏及旧分隔仍待处理。 [term_dialogs.py](../../../../src/transbridge/ui/paratranz/term_dialogs.py)
- **P2-06 概览信息徽标**　五个容器为 QFrame，徽标样式仍只匹配 QLabel。 [overview_tab.py](../../../../src/transbridge/ui/paratranz/overview_tab.py)
- **P2-14 浅色菜单选中文字**　启用选中项仍用 Link/Highlight，内置浅色对比度约 4.44∶1，低于 4.5∶1。 [visual_style.py](../../../../src/transbridge/ui/foundation/visual_style.py)

### 刻意延后

- **P2-16 旧工作台与 AI 展示**　Step3、其覆盖层、旧统计面板、旧 AI 报告及批次控件保留兼容；重新接入生产路径时再统一。 [widget.py](../../../../src/transbridge/ui/workbench/widget.py)

### 已关闭

- **P0-01 技能启动窗**　未提交的草稿在明暗切换后仍可读。 [skill_launcher.py](../../../../src/transbridge/ui/tools/smart_assistant/skill_launcher.py)
- **P1-01 组合框箭头**　普通组合框使用原生箭头，自绘组合框单独屏蔽原生箭头。 [visual_style.py](../../../../src/transbridge/ui/foundation/visual_style.py)
- **P1-02 主题预览**　候选主题使用实际主按钮与表格，预览以候选调色板绘制。 [preview.py](../../../../src/transbridge/ui/foundation/preview.py)
- **P1-03 设置字段**　业务设置页输入已使用统一组件，窄窗可折行。 [ai_service_page.py](../../../../src/transbridge/ui/settings/ai_service_page.py)
- **P1-04 存储设置与只读路径**　路径与可编辑字段可区分，迁移进度接入主题。 [storage_page.py](../../../../src/transbridge/ui/settings/storage_page.py)
- **P1-05 工程恢复**　预览使用中文阶段，选中后可查完整已存译文。 [project_recovery.py](../../../../src/transbridge/ui/project_recovery.py)
- **P1-06 更新源文件向导**　两步预览采用统一表面，可核对替换范围。 [source_update_dialog.py](../../../../src/transbridge/ui/source_update_dialog.py)
- **P1-07 来源补充与批量范围**　候选表面、确认按钮和范围预览已统一。 [source_supplement_dialog.py](../../../../src/transbridge/ui/source_supplement_dialog.py)
- **P1-09 工程编码**　编码字段与保存动作沿用全局设置模式。 [project_text_encoding_dialog.py](../../../../src/transbridge/ui/project_text_encoding_dialog.py)
- **P1-10 任务中心**　空选收起操作，任务能力决定可用动作。 [task_center.py](../../../../src/transbridge/ui/shell/task_center.py)
- **P1-11 通知与诊断**　错误历史和只读诊断可完整查看，操作接入主题。 [notification_view.py](../../../../src/transbridge/ui/shell/notification_view.py)
- **P1-12 云端同步候选**　可比较同前缀的完整译文，候选显示阶段。 [string_dialogs.py](../../../../src/transbridge/ui/paratranz/string_dialogs.py)
- **P1-15 术语与贡献分页**　日期和分页区可换行，多位页码只提交最终值。 [contribution_tab.py](../../../../src/transbridge/ui/paratranz/contribution_tab.py)
- **P1-16 独立 API 配置窗**　帮助链接可换行，字段、忙态反馈、进度及主按钮已统一。 [config_dialog.py](../../../../src/transbridge/ui/paratranz/config_dialog.py)
- **P1-17 本地同原文同步**　候选共用阶段行和保护策略，可阅读完整译文。 [sync_dialog.py](../../../../src/transbridge/ui/dialogue/sync_dialog.py)
- **P1-18 内联草稿恢复**　显示已提交与未提交正文，区分重试和放弃。 [inline_edit.py](../../../../src/transbridge/ui/workbench/inline_edit.py)
- **P1-19 工作台选择条**　操作可随宽度换行，清空选择后焦点回表格。 [selection_actions_bar.py](../../../../src/transbridge/ui/workbench/selection_actions_bar.py)
- **P1-20 远端写入目标**　可读完整项目名和 ID，确认动作与成员校验对齐。 [remote_target_dialog.py](../../../../src/transbridge/ui/workbench/remote_target_dialog.py)
- **P1-22 同步分歧复核**　统一筛选、确认及两端的只读正文。 [sync_review_detail.py](../../../../src/transbridge/ui/operations/sync_review_detail.py)
- **P1-23 方案比较表**　使用统一表面，隐藏网格和行头，保留全文与导出。 [scheme_comparison_dialog.py](../../../../src/transbridge/ui/operations/scheme_comparison_dialog.py)
- **P1-24 批量下载与分类上传**　来源选择、文件树和策略区已对齐。 [categorized_upload_dialog.py](../../../../src/transbridge/ui/operations/categorized_upload_dialog.py)
- **P1-25 上传策略和强制上传**　成员、策略、覆盖确认区分主次与危险动作。 [upload_policy_flow.py](../../../../src/transbridge/ui/operations/upload_policy_flow.py)
- **P1-26 写回方案分组**　方案选择只保留一层分组，执行回执可读。 [write_scheme_fields.py](../../../../src/transbridge/ui/operations/write_scheme_fields.py)
- **P1-27 本地 Embedding 管理**　模型列表、指南、进度和操作已对齐。 [embedding_model_dialog.py](../../../../src/transbridge/ui/tools/ai_translator/embedding_model_dialog.py)
- **P1-28 AI 任务合入**　空选保护、候选比较与按条目应用已接入。 [task_merge_dialog.py](../../../../src/transbridge/ui/tools/ai_translator/task_merge_dialog.py)
- **P1-29 助手附件、审阅与时间线**　子窗沿用统一正文和操作样式。 [attachment_dialog.py](../../../../src/transbridge/ui/tools/smart_assistant/attachment_dialog.py)
- **P1-30 入站术语复核**　表面、输入和提交动作已对齐。 [sync_inbound_view.py](../../../../src/transbridge/ui/tools/terminology/sync_inbound_view.py)
- **P1-34 AI 历史、日志与恢复**　历史动作按选区显示，日志和恢复动作已统一。 [task_history_dialog.py](../../../../src/transbridge/ui/tools/ai_translator/task_history_dialog.py)
- **P1-35 术语冲突与编辑**　比较证据区、保护提示与关键确认动作已对齐。 [conflict_review_pane.py](../../../../src/transbridge/ui/tools/terminology/conflict_review_pane.py)
- **P1-36 方案导入策略与预览**　使用统一控件，预览筛选和实际导入范围各自保留。 [import_dialog.py](../../../../src/transbridge/ui/tools/terminology_profiles/import_dialog.py)
- **P1-37 助手请求与范围摘要**　长请求可读，范围与审阅跟随当前主题。 [submission_scope.py](../../../../src/transbridge/ui/tools/smart_assistant/submission_scope.py)
- **P2-01 打开工程图标**　已打开窗口的图标跟随调色板与像素比更新。 [project_open_choice_dialog.py](../../../../src/transbridge/ui/shell/project_open_choice_dialog.py)
- **P2-03 命令与工程来源列表**　统一行样式和省略策略，全文可查。 [command_palette_qt.py](../../../../src/transbridge/ui/shell/command_palette_qt.py)
- **P2-07 最终云端删除确认**　最终删除按钮标记危险，默认和 Escape 均保留取消。 [_delete_confirmation.py](../../../../src/transbridge/ui/paratranz/_delete_confirmation.py)
- **P2-08 工作台进度、标签与分隔**　进度随字号变化、支持忙态；标签可省略并查全文，三处表单共用主题分隔线。 [progress_view.py](../../../../src/transbridge/ui/workbench/progress_view.py)
- **P2-09 阶段行、项目和导航委托**　五个委托预编译笔刷和状态颜色，导航双行按实际字体度量。 [stage_row_paint.py](../../../../src/transbridge/ui/workbench/stage_row_paint.py)
- **P2-10 词典检索与高亮**　检索框和结果表已对齐，匹配色随主题、选中与禁用状态更新。 [dictionary_results.py](../../../../src/transbridge/ui/tools/dictionary_results.py)
- **P2-11 FOMOD 分组**　输入、输出、高级和结果分组均接入主题。 [form_view.py](../../../../src/transbridge/ui/tools/fomod/form_view.py)
- **P2-12 质量设置与任务来源**　质量设置保留单层边框，长来源路径可省略并查看全文。 [task_sources_view.py](../../../../src/transbridge/ui/tools/ai_translator/task_sources_view.py)
- **P2-13 助手快捷动作**　字号跟随应用，窄窗菜单从可见按钮打开。 [quick_actions.py](../../../../src/transbridge/ui/tools/smart_assistant/quick_actions.py)
- **P2-15 紧凑按钮尺寸**　紧凑密度有对应间距和最小高度。 [control_visual_style.py](../../../../src/transbridge/ui/foundation/control_visual_style.py)

## 验证结果

- 离屏回归覆盖 125 个文件、1,232 项。Foundation 129/129，工作台外壳与跨模块界面 298/298，ParaTranz 两组 285/285 和 133/133，词条与同步 168/168，工作台与操作 125/126，工具 92/93。共 1,230 项通过、2 项失败。
- 工具组的 [Token 零值文案断言](../../../../tests/ui/tools/test_layout_stability.py) 期望「不限制（供应商支持时）」，[当前界面](../../../../src/transbridge/ui/tools/ai_translator/single_task_view.py) 显示「自动」。测试和实现均与本批开始前的 HEAD 相同。两种供应商的零值请求协议专项通过。
- 工作台组的[万行换肤预算](../../../../tests/ui/test_workbench_theme_migration.py) 实测 570ms，阈值为 250ms。单独运行工作台主题、性能与委托三个文件时，20/20 通过。在相同的前置界面测试之后，五轮交替对照中，本批前有两次超限，本批后有三次超限。两侧均出现过低于 200ms 和高于 550ms 的结果。分别采样的两个慢轮都保留着 1,561 个 QWidget。本批前共 543ms，其中全局样式刷新为 484ms。本批后共 518ms，全局样式刷新为 450ms，委托缓存刷新累计约 13ms。
- `QT_SCALE_FACTOR=1.5` 与 `2` 下，委托缓存、同步候选、配置窗、词典、工作台细节和标签管理六个测试文件各通过 42/42。明暗主题、禁用和选中态使用离屏渲染；未进行实体屏幕跨显示器拖动或真实云端登录验证。相关配置窗测试使用本地替身。
- `ruff check src tests`、`ruff format --check src tests` 和 `git diff --check` 通过，格式检查覆盖 2,879 个文件。

## 复验命令

以下七组文件彼此不重复。按组启动新的 Python 进程，便于区分 Qt 窗口生命周期与各模块自身的结果。从仓库根目录执行。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$groups = [ordered]@{
    foundation = @'
tests/ui/foundation/test_accessibility_contract.py tests/ui/foundation/test_accessibility_theme_matrix.py
tests/ui/foundation/test_builtin_themes.py tests/ui/foundation/test_combo_indicators.py
tests/ui/foundation/test_combo_popup_height.py tests/ui/foundation/test_components.py
tests/ui/foundation/test_control_visual_consistency.py tests/ui/foundation/test_icon_cache.py
tests/ui/foundation/test_layout_stability_components.py tests/ui/foundation/test_locale_service.py
tests/ui/foundation/test_palette_propagation.py tests/ui/foundation/test_tabler_icons.py
tests/ui/foundation/test_theme_adapters.py tests/ui/foundation/test_theme_registry.py
tests/ui/foundation/test_theme_service.py tests/ui/foundation/test_visual_style.py
'@
    shell = @'
tests/ui/guidance/test_qt_binding.py tests/ui/test_accessibility_contracts.py
tests/ui/test_authoritative_content_projection.py tests/ui/test_background_gui_operations.py
tests/ui/test_binary_eet_sources.py tests/ui/test_delegate_paint_cache.py tests/ui/test_dictionary_commands.py
tests/ui/test_dictionary_save_changes.py tests/ui/test_dictionary_settings_menu.py
tests/ui/test_inline_edit_recovery.py tests/ui/test_label_manager_interactions.py tests/ui/test_layout_stability.py
tests/ui/test_long_text_window_layout.py tests/ui/test_navigation_rail_visual_polish.py
tests/ui/test_navigation_raster_scaling.py tests/ui/test_open_file_dialog.py tests/ui/test_open_file_workflow.py
tests/ui/test_parse_dialog_feedback.py tests/ui/test_project_labels.py
tests/ui/test_project_save_dictionary.py tests/ui/test_remote_target_dialog_lifecycle.py
tests/ui/test_remote_target_layout.py tests/ui/test_remote_target_presenter.py
tests/ui/test_settings_responsive_layout.py tests/ui/test_shell_theme_migration.py
tests/ui/test_start_center_primary_contrast.py tests/ui/test_start_center_responsive_layout.py
tests/ui/test_structured_migration_import.py tests/ui/test_translation_table_model.py
tests/ui/test_translation_table_reading.py tests/ui/test_translation_table_sorting.py
tests/ui/ux/test_current_user_journeys.py tests/ui/ux/test_fr24_theme_journeys.py
'@
    paraA = @'
tests/ui/test_paratranz_async_lifecycle_regressions.py tests/ui/test_paratranz_batch_stage_actions.py
tests/ui/test_paratranz_delete_confirmation.py tests/ui/test_paratranz_draft_focus.py
tests/ui/test_paratranz_interaction_consistency.py tests/ui/test_paratranz_management_context.py
tests/ui/test_paratranz_navigation_flow.py tests/ui/test_paratranz_permission_refresh.py
tests/ui/test_paratranz_project_binding_validation.py tests/ui/test_paratranz_query_context.py
tests/ui/test_paratranz_secondary_state.py tests/ui/test_paratranz_theme_migration.py
tests/ui/test_string_navigation.py
'@
    paraB = @'
tests/ui/test_paratranz_account_refresh.py tests/ui/test_paratranz_auth_notice.py
tests/ui/test_paratranz_compat_config_dialog.py tests/ui/test_paratranz_discussion_mail_pagination.py
tests/ui/test_paratranz_filter_pagination.py tests/ui/test_paratranz_layout_stability.py
tests/ui/test_paratranz_management_dpi.py tests/ui/test_paratranz_panel_polish.py
tests/ui/test_paratranz_profile_contribution_state.py tests/ui/test_paratranz_project_panel_layout.py
tests/ui/test_paratranz_readable_controls.py tests/ui/test_paratranz_string_query_recovery.py
tests/ui/test_string_detail_navigation.py
'@
    workbench = @'
tests/integration/gui/test_ui_modularization_parity.py tests/ui/characterization/test_workbench_contract.py
tests/ui/operations/test_batch_download_production.py tests/ui/operations/test_operation_plan_layout_stability.py
tests/ui/operations/test_sync_review_layout.py tests/ui/operations/test_theme_migration.py
tests/ui/operations/test_write_projection_responsiveness.py tests/ui/test_modern_workbench_visual_shell.py
tests/ui/test_workbench_context_layout.py tests/ui/test_workbench_draft_focus.py
tests/ui/test_workbench_filter_layout.py tests/ui/test_workbench_slices.py tests/ui/test_workbench_story07.py
tests/ui/test_workbench_theme_migration.py tests/ui/test_workbench_translation_import.py
tests/ui/workbench/test_selection_actions_bar.py tests/ui/workbench/test_workbench_presentation_details.py
tests/ui/workbench/test_workbench_ui_polish.py tests/performance/test_workbench_story07_performance.py
'@
    tools = @'
tests/test_translation_memory_gui.py tests/ui/tools/smart_assistant/test_palette_surface_refresh.py
tests/ui/tools/smart_assistant/test_skill_launch_design.py tests/ui/tools/smart_assistant/test_theme_migration.py
tests/ui/tools/smart_assistant/test_visual_hierarchy.py tests/ui/tools/terminology/test_workbench_simplification.py
tests/ui/tools/terminology/test_workbench_source_import.py tests/ui/tools/test_ai_rule_editor.py
tests/ui/tools/test_ai_translation_reporting.py tests/ui/tools/test_ai_translator_theme_migration.py
tests/ui/tools/test_dictionary_results.py tests/ui/tools/test_fomod_theme_migration.py
tests/ui/tools/test_layout_stability.py
'@
    dialogue = @'
tests/ui/test_dialogue_authority.py tests/ui/test_dialogue_consistency.py tests/ui/test_dialogue_continuous_review.py
tests/ui/test_dialogue_draft_focus.py tests/ui/test_dialogue_editing_flow.py tests/ui/test_dialogue_editor.py
tests/ui/test_dialogue_filter_context_loading.py tests/ui/test_dialogue_input_visuals.py
tests/ui/test_dialogue_lazy_index.py tests/ui/test_dialogue_order_assistant.py
tests/ui/test_dialogue_paged_first_use.py tests/ui/test_dialogue_quest_search.py tests/ui/test_dialogue_reopen.py
tests/ui/test_dialogue_scenes.py tests/ui/test_dialogue_worker_lifetime.py
tests/ui/test_sync_candidate_presentation.py tests/ui/test_workbench_dialogue_reading_order.py
tests/ui/test_record_fields_view.py
'@
}
foreach ($group in $groups.GetEnumerator()) {
    $paths = $group.Value.Trim() -split '\s+'
    uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider --tb=short @paths
    Write-Output "$($group.Key) exit $LASTEXITCODE"
}
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
git diff --check
```

六个缩放专项可在新 PowerShell 进程中复验。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$files = @(
    'tests/ui/test_delegate_paint_cache.py', 'tests/ui/test_sync_candidate_presentation.py',
    'tests/ui/test_paratranz_compat_config_dialog.py', 'tests/ui/tools/test_dictionary_results.py',
    'tests/ui/workbench/test_workbench_presentation_details.py', 'tests/ui/test_label_manager_interactions.py'
)
foreach ($factor in '1.5', '2') {
    $env:QT_SCALE_FACTOR = $factor
    uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider --tb=short @files
    Write-Output "$factor exit $LASTEXITCODE"
}
```
