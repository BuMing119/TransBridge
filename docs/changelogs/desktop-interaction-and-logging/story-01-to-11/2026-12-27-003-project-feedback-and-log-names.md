# 工程失败提示、导出文案与日志目录名

2026-12-27 · desktop-interaction-and-logging · [S01～S05、S09、S10、S11](../../../../plans/desktop-interaction-and-logging/plan.md) · [桌面反馈与日志接入](2026-12-26-001-desktop-feedback-and-local-logs.md)

工程重命名超过 80 个字符时，界面曾显示底层校验异常。删除期间工程已变化时，也会显示英文错误。原先只拦截内部错误，其他类别的未知诊断可以直接显示技术详情。另有几处操作不可用的提示仍在描述内部服务。日志目录名在可读部分为空时会连续插入两个分隔符。

## 本次修订

以下路径相对 `src/transbridge/`。只列本次修复，保留已有工程存储、日志内容和导出格式。

| 文件 | 修改位置和目的 |
|---|---|
| `ui/project_feedback.py` | `project_diagnostic` 仅按已核对的工程诊断码和原因返回建议。内部错误、未知错误及缺少编码的反馈使用调用处的操作提示。`project_messages` 记录技术原因、合并重复提示，成功警告按严重程度筛选 |
| `application/projects/management.py` | 区分名称校验和无法确认结果的重命名、删除，保留已知业务错误和原始异常原因 |
| `application/projects/lifecycle.py`、`ui/coordinators/project_transfer_coordinator.py` | 创建历史还原点写入失败时共用核对列表、权限和可用空间的建议。工程包导入不可用时说明受影响的操作 |
| `application/projects/snapshots.py`、`persistence/project_store/history.py`、`persistence/project_store/historical_restore.py` | 用 `SnapshotPrerequisite` 与 `SnapshotAdvice` 标识还原、删除、历史来源登记、配对和条目校验中的可操作原因。保留原来的异常捕获方式 |
| `application/io/initial_translation.py`、`ui/coordinators/guided_project_coordinator.py` | 未更新警告增加 `source_location`，用所选文件名生成提示。建项向导区分准备、提交、重名、译文冲突和 Strings 选择错误，保留可修改的输入 |
| `ui/project_picker_dialog.py`、`ui/coordinators/project_coordinator.py`、`ui/coordinators/project_dialogs.py` | 工程列表加载失败保留导入与手动选择入口。不可用行隐藏技术原因。分别说明手动打开、启动恢复和查看历史还原点的限制 |
| `ui/coordinators/project_open_operation.py`、`ui/shell/project_save.py` | 区分切换前保存失败和加载失败。只有保存回执确认译文落盘时才提示补充来源 |
| `ui/coordinators/variant_coordinator.py`、`ui/coordinators/profile_variant_save.py`、`ui/version_persistence.py` | 分开显示版本操作警告和失败。方案预览失败或当前版本无法写入时说明如何核对、保留译文 |
| `ui/dialogue/editing.py`、`ui/workbench/widget.py` | `commit_drafts` 失败告知草稿保留。移除来源失败保留配对等建议，未知结果提示核对来源列表 |
| `ui/shell/assistant_project_navigation.py` | 分开提示对话缺少工程信息、无法打开关联工程和无法读取版本信息 |
| `paratranz/project_binding.py`、`ui/paratranz/project_panel.py`、`ui/workbench/remote_target_view.py` | `BindingContextError` 保留账号和本地工程切换提示。两个绑定入口和解除绑定只在日志记录底层异常 |
| `ui/workbench/cards/write_card.py`、`ui/tools/terminology/launcher.py`、`ui/operations/production.py` | DSD 和普通导出共用暂时无法导出的说明。术语工作台无法启动时提示可查词典。FOMOD 预检的预期输出使用“发布清单” |
| `application/local_logs/paths.py` | `create_directory` 只拼接非空片段，去掉截断留下的尾部分隔符。保留名称内部的下划线、会话路径和重名序号，无需迁移既有目录 |

## 回归覆盖

下列路径相对 `tests/`。新增三个测试文件，其余在已有用例上补充验证。

| 测试文件 | 验证要点 |
|---|---|
| 新增 `application/projects/test_project_operation_diagnostics.py`、`ui/test_project_feedback.py` | 存储错误的日志与返回结果、名称限制、历史还原条件、各错误类别、重复警告和版本写入条件 |
| 新增 `ui/test_guided_project_feedback.py`，修订 `ui/test_start_center_guided_project.py`、`ui/test_start_center_multi_plugin.py` | 准备和提交阶段失败、冲突译文、Strings 选择、多来源定位和成功警告 |
| `contracts/io/test_initial_translation_batch.py`、`persistence/v2/test_project_creation_file_options.py` | 从原始导入结果到创建完成提示均能定位未更新的文件 |
| `ui/test_project_open_guards.py`、`ui/test_v2_project_transfer.py`、`ui/test_assistant_project_navigation.py` | 功能不可用、工程列表读取失败与禁用行、历史还原点写入失败和助手对话跳转 |
| `ui/test_background_gui_operations.py`、`ui/test_project_open_operation.py`、`ui/test_partial_save_open.py`、`ui/test_save_completion_state.py` | 打开工程失败时保留原内容，切换前保存失败、译文部分保存和状态栏消息 |
| `ui/test_source_input_batch_coordinator.py`、`ui/test_source_update.py`、`ui/workbench/test_profile_variant_save.py` | 来源变化和方案预览失败时的下一步操作 |
| `ui/test_dialogue_authority.py`、`ui/test_project_editing_boundary.py`、`ui/test_workbench_slices.py`、`ui/test_inline_edit_recovery.py` | 保留草稿和已提交的内容，移除失败、行内编辑缺少诊断码时仍可复制和重试 |
| `ui/test_paratranz_project_binding_validation.py`、`ui/test_remote_target_dialog_lifecycle.py` | 本地绑定与解除绑定的异常、失败回执和业务校验 |
| `ui/operations/test_strict_write_routes.py`、`ui/tools/terminology/test_context_isolation.py`、`ui/operations/test_fomod_execution_feedback.py` | DSD 路由、词典可用提示和 FOMOD 预期输出 |
| `application/test_local_logs.py` | 清洗后为空、长度预算为零、分隔符处截断、内部双下划线与重名防冲突 |

## 验证结果与遗留

聚焦测试先复现异常原文、旧提示和日志命名问题。首次跨模块联跑 1,900 项，发现行内编辑在记录缺少诊断码的反馈时会触发 `AttributeError`。修正后，行内编辑与工程提示的 45 项测试通过。最终扩大到 2,044 项，2,043 项通过，1 项跳过，耗时 85.53 秒。两类弃用警告均按错误处理。Ruff 检查、3,366 个文件的格式检查与 `git diff --check` 通过。

以下 PowerShell 命令按同样的顺序展开测试路径，省略输出重定向。测试使用独立临时目录。

```powershell
$env:QT_QPA_PLATFORM='offscreen'
$env:PYTHONIOENCODING='utf-8'
$env:PYTHONFAULTHANDLER='1'
$env:TRANSBRIDGE_RUN_INSTALLER_TESTS='0'
$env:NO_PROXY='127.0.0.1,localhost,::1'
$ui = Get-ChildItem -LiteralPath tests/ui -Filter 'test_*.py' -File |
    Where-Object { $_.BaseName -match 'project|variant|dialogue|start_center|source_input|source_update|inline_edit|save_|guided_|background_gui|partial_save|file_desk|workbench_slices' } |
    Sort-Object Name | ForEach-Object { $_.FullName }
uv run --offline --no-sync --no-cache pytest `
    tests/application/projects tests/contracts/projects tests/contracts/ui `
    tests/contracts/io/test_initial_translation_batch.py tests/persistence/v2 tests/integration/gui `
    tests/integration/bootstrap/test_project_storage_composition.py tests/application/test_local_logs.py `
    tests/application/test_local_log_retention.py tests/smart_assistant/test_assistant_local_logs.py `
    tests/ui/operations/test_strict_write_routes.py tests/ui/operations/test_fomod_execution_feedback.py `
    tests/ui/tools/terminology/test_context_isolation.py tests/ui/tools/test_ai_task_session.py `
    tests/ui/tools/test_ai_task_async_apply.py tests/ui/workbench/test_profile_variant_save.py `
    @ui `
    tests/ui/test_remote_target_dialog_lifecycle.py tests/ui/test_remote_target_layout.py `
    tests/ui/test_remote_target_presenter.py tests/ui/test_paratranz_account_refresh.py `
    tests/ui/test_paratranz_interaction_consistency.py tests/ui/workbench/test_workbench_ui_polish.py `
    tests/ui/test_desktop_task_navigation.py `
    -m "not llm" -q -ra -p no:cacheprovider -W error::DeprecationWarning -W error::PendingDeprecationWarning `
    --tb=short --basetemp=out/q29/all
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
git diff --check
```

跳过项位于 `tests/application/projects/test_source_input_candidates.py`。当前 Windows 账号创建目录符号链接时返回 WinError 1314，未调整系统权限。此次验证限于相关离线用例和 Qt 离屏窗口，未重跑全仓测试、可见窗口性能验收或真实账号请求。
