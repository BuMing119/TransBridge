# 写入与覆盖前的比较和确认（Batch 2）

2026-12-03 · `maintenance/ui-interaction-hardening`

## 弹窗改动

- **云端同原文同步。** `paratranz/string_dialogs.py` 中的 `_SyncTranslationDialog` 同时展示完整原文、目标译文、候选键和状态变化。候选表支持键盘逐行查看，悬停可读原值，富文本样式标签也会按字面显示，按 Alt+V 可进入当前候选全文并复制。保留按既有策略筛选、初始确认焦点、默认全选、全不选后禁用提交及按 ID 返回的行为。批量改状态窗沿用服务端允许的阶段集合。
- **本地同原文同步。** `dialogue/sync_dialog.py`、`sync_preview.py` 与 `table_delegate.py` 共用候选阅读方式，以工作台 `stage_row_palette.py` 绘制行底、3px 状态条及隐藏态文字。未翻译行使用工作台普通底色。已检查和已审核默认不选，有未应用草稿、锁定和隐藏的条目标明保护原因；即使程序强行置为已勾选，返回集合也会排除受保护条目。
- **工程恢复与历史还原点。** `project_recovery.py` 的只读模型显示中文阶段，选中后可看完整已存译文，原有条目 JSON 可复制。`project_management_dialogs.py` 与 `coordinators/project_transfer_coordinator.py` 展示版本、修订及完整标识。同名、同修订、ID 前八位相同的还原点也可正确选择。覆盖或删除前再核对对象，永久删除默认取消。
- **更新源文件、补充来源、批量范围。** `source_update_dialog.py`、`source_update_preview.py` 显示旧路径、新路径及影响范围。`source_supplement_dialog.py` 支持比较候选键和两端完整内容。`source_input_batch_dialog.py` 以当前范围显示待处理、跳过和补齐的来源。查看候选、返回上一步、选择跳过及提交依然是独立动作。
- **内联编辑失败后的草稿恢复。** `workbench/inline_edit.py` 并列显示已提交译文和未提交草稿，重试和放弃有不同按钮语义。返回原工程、版本与条目并通过原值核对后才能重试。
- **同步分歧复核与强制上传。** `operations/sync_review_dialog.py` 与 `sync_review_detail.py` 的本地/云端原文、译文、上下文可完整阅读，可先比较多个候选再决定。`batch_download_dialog.py`、`categorized_upload_dialog.py`、`upload_preview_state.py`、`upload_policy_editor.py`、`upload_policy_flow.py` 和 `upload_mode_dialog.py` 统一来源选择、文件树、成员、策略及危险覆盖按钮。强制上传最终确认默认取消；取消不会启动上传或丢掉原有重试范围。共用的 `paratranz/_delete_confirmation.py` 也为最终删除按钮标明危险语义。
- **绑定远端写入目标。** `workbench/remote_target_dialog.py` 在可见宽度内保留项目名两端，悬停显示全名及 ID。点击和双击均验证所选项目的成员身份。原 `workbench/remote_target_view.py` 继续提供原有导入和启动入口。
- **方案比较、导入、发布和移除映射。** `operations/scheme_comparison_dialog.py` 支持从中性差异表查看整条译文和导出 Excel，包括没有差异的比较。`tools/terminology_profiles/import_dialog.py` 与 `import_policy_dialog.py` 分别标清预览筛选和实际导入目标。`publication_dialog.py` 可逐条对照发布前后的完整译名并核对影响版本。`manager_layout.py`、`edit_prompts.py` 与 `mapping_editor.py` 区分保存、发布、归档、放弃和移除；移除确认提供全部所选名称。
- **术语冲突裁决、入站复核与规范发布。** `tools/terminology/conflict_review_dialog.py`、`conflict_review_pane.py`、`conflicts_view.py` 可并排核对原文、译文和本地/远端证据。`sync_inbound_view.py`、`sync_details.py`、`sync_view.py` 使用单层中性表面和明确的提交按钮，翻页保留决定和手工输入。`change_review_dialog.py` 的规范差异表可筛选并阅读完整前后内容。
- **术语编辑、草稿、恢复历史版本。** `tools/terminology/term_edit_dialog.py` 的别名和备注可扩展，工程或版本变更时已输入内容立即显示为只读，可复制。`draft_view.py`、`history_view.py` 通过实际选区确定写入对象。`version_interactions.py` 按是否丢弃草稿区分危险操作和新建版本，两个确认分支都保留“取消”默认和 Escape。
- **AI 润色、成果与合入。** `tools/ai_translator/_polish_preview_dialog.py`、`polish_preview_model.py` 支持比较当前译文和候选，以及完整原文、依据和裁决。`task_merge_dialog.py` 同时列出当前译文、AI 候选和覆盖前译文，提示多选操作影响项数，按具体 EntryKey 采纳或恢复。`task_result_dialog.py` 保留只读报告和完整导出。原本公开的 QTextEdit 详情控件保持类型兼容。

上述源码路径均相对于 `src/transbridge/ui/`。公共表面、只读字段、按钮语义和长文本比较分别位于 `foundation/components/review.py` 和 `text_comparison.py`。输入与表格的 QSS 从 `foundation/visual_style.py` 移至 `foundation/field_table_style.py`，统一通过 Qt palette 提供只读字段底色、文字和分隔线。`foundation/paratranz_panel_style.py`、`paratranz/_ui_primitives.py` 复用已有的表面和分栏模式。

## 复验

五组聚焦测试按 pytest 节点去重共 **1,702 项通过**。同步、操作与主题 894 项，工程与来源 144 项，术语与方案 410 项，AI 143 项，远端绑定 124 项。绑定与第一组共享 13 项工作台测试。全库 Ruff 检查通过，格式检查通过（2,870 个文件）。

在仓库根目录使用锁定的 uv 环境。以下五组覆盖受影响模块及其调用链。术语组也按文件分进程复验；绑定组与基础组均包含工作台 UI 测试。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$groups = [ordered]@{
    ops = @(
        'tests/ui/operations'
        'tests/ui/foundation'
        'tests/ui/test_sync_candidate_presentation.py'
        'tests/ui/test_dialogue_consistency.py'
        'tests/ui/test_dialogue_authority.py'
        'tests/ui/test_dialogue_editing_flow.py'
        'tests/ui/test_dialogue_editor.py'
        'tests/ui/test_dialogue_reopen.py'
        'tests/ui/test_paratranz_batch_stage_actions.py'
        'tests/ui/test_paratranz_delete_confirmation.py'
        'tests/ui/test_string_navigation.py'
        'tests/ui/test_paratranz_panel_polish.py'
        'tests/ui/test_paratranz_interaction_consistency.py'
        'tests/ui/test_shell_theme_migration.py'
        'tests/ui/workbench/test_workbench_ui_polish.py'
    )
    project = @(
        'tests/ui/test_project_recovery.py'
        'tests/ui/test_project_management_dialogs.py'
        'tests/ui/test_project_management_integration.py'
        'tests/ui/test_v2_project_transfer.py'
        'tests/integration/gui/test_historical_source_restore_recovery.py'
        'tests/ui/test_on_demand_source_inputs.py'
        'tests/ui/test_source_input_batch_dialog.py'
        'tests/ui/test_source_update.py'
        'tests/ui/test_inline_edit_recovery.py'
        'tests/ui/test_inline_edit_shutdown.py'
        'tests/ui/test_project_editing_boundary.py'
        'tests/ui/test_source_input_batch_coordinator.py'
        'tests/ui/test_dialogue_input_visuals.py'
        'tests/ui/test_destructive_confirmation_defaults.py'
    )
    term = @(
        'tests/ui/tools/terminology'
        'tests/ui/tools/test_profile_archive_keyboard.py'
        'tests/ui/tools/test_profile_manager_workflows.py'
        'tests/ui/tools/test_profile_mapping_search.py'
        'tests/ui/tools/test_terminology_profile_manager.py'
        'tests/ui/tools/test_terminology_profile_edit_protection.py'
        'tests/ui/tools/test_terminology_profile_mapping_model.py'
        'tests/ui/tools/test_terminology_source_import_dialog.py'
        'tests/ui/tools/test_terminology_source_import_controller.py'
    )
    ai = @(
        'tests/ui/tools/test_polish_preview_dialog.py'
        'tests/ui/tools/test_ai_bounded_read_text.py'
        'tests/ui/tools/test_ai_history_result_interactions.py'
        'tests/ui/tools/test_ai_background_read_projections.py'
        'tests/ui/tools/test_ai_advisory_report_ui.py'
        'tests/ui/tools/test_ai_result_identity_audit2.py'
        'tests/ui/tools/test_ai_result_lifecycle.py'
        'tests/ui/tools/test_ai_task_action_flow.py'
        'tests/ui/tools/test_ai_task_history_ui.py'
        'tests/ui/tools/test_ai_partial_task.py'
        'tests/ui/tools/test_mixed_completion_integrity.py'
        'tests/ui/tools/test_unified_task_progress.py'
    )
    binding = @(
        'tests/ui/test_remote_target_dialog_lifecycle.py'
        'tests/ui/test_remote_target_layout.py'
        'tests/ui/test_remote_target_presenter.py'
        'tests/ui/test_long_text_window_layout.py'
        'tests/ui/test_file_desk_integration.py'
        'tests/ui/test_project_view_installation.py'
        'tests/ui/test_workbench_context_layout.py'
        'tests/ui/workbench/test_workbench_ui_polish.py'
        'tests/smart_assistant/test_workbench_project_binding.py'
    )
}
foreach ($suites in $groups.Values) {
    uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider @suites
    if ($LASTEXITCODE -ne 0) { break }
}
```

- `tests/ui/test_sync_candidate_presentation.py` 在同一个窗口切换浅色、深色，检验候选单元格的实际像素（七种状态、3px 边界、隐藏态文字）、只读底色和至少 4.5∶1 的实际文字对比度。覆盖同前缀异末尾、多行原文、完整剪贴板、空选、复选、保护理由和返回 ID。
- `tests/ui/test_project_management_integration.py` 覆盖同前缀还原点；`tests/integration/gui/test_historical_source_restore_recovery.py` 使用临时工程复验恢复后的历史来源；`tests/ui/operations/test_force_upload_confirmation.py` 覆盖不同布局、操作范围、取消及重试阻断。
- `tests/ui/tools/test_polish_preview_dialog.py`、`test_ai_bounded_read_text.py`、`test_ai_history_result_interactions.py`、`test_ai_result_lifecycle.py`、`test_ai_result_identity_audit2.py` 和 `terminology/test_inbound_review_edits.py` 覆盖长文本、决策留存、多选与跨版本边界。比较区以 16,384 个字符为一页；2 MiB 无断点文本可查看末页和一次复制全文。

额外的 150% 缩放离屏复验共 12 项通过，包含真实模态窗的 Enter / Escape 默认动作。

```powershell
$env:QT_SCALE_FACTOR = '1.5'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/ui/test_sync_candidate_presentation.py tests/ui/operations/test_sync_review_layout.py tests/ui/tools/test_polish_preview_dialog.py::test_open_comparison_keeps_choice_and_paints_readable_text_across_theme_switches
```

```powershell
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
git diff --check
```

验证使用 Windows、Qt offscreen 和项目的浅色/深色主题。云端接口和 AI 运算使用测试替身。真实 ParaTranz 写入、线上 AI 调用、实体显示器间 DPI 切换及系统高对比度模式未实机验证。

云端同原文同步仍沿用已载入候选的阶段快照。`paratranz/string_navigation.py` 在打开确认窗前筛选，`paratranz/string_detail_dialog.py` 确认后按 ID 请求更新。协作者在此期间改译文或锁定条目时，客户端没有条件写入校验；远端是否拒绝取决于实际服务端及权限。
