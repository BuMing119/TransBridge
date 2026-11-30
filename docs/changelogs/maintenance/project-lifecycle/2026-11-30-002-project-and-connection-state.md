# 修复工程重载与 ParaTranz 连接切换后的界面状态

2026-11-30 · maintenance / project-lifecycle · 关联[本地工程 ParaTranz 目标绑定计划](../../../../plans/paratranz-project-binding/plan.md)与[绑定按钮修复记录](../../paratranz-project-binding/implementation/2026-11-30-005-binding-button-state.md)。

## 用户可见变化

- 账号验证尚未完成就点「绑定项目」时，弹窗会等待验证，然后自动加载「我的项目」。确认后再次核实成员身份并保存绑定。
- 在「通用设置 → ParaTranz」修改 Base URL、更换 Token 或断开连接，会清除管理页的旧项目、术语选择和成员权限。本地工程保存的同步目标保留。单独调整请求超时会保留当前浏览的项目。
- 重载同一工程后，工程属性、翻译版本和历史还原点窗口会恢复可用操作。历史列表重新读取，原还原点仍存在时恢复选中。
- 智能助手可见时，重载同一工程和版本会恢复之前因此暂停的原会话。切换过工程或版本后返回，仍需显式操作。
- 切换项目、改选术语或取消选择后，旧的术语历史响应会被丢弃。当前术语的请求失败后可以重试。

## 实现与回归

- `ui/settings/draft.py` 在发布新连接前复制配置并保存，使已排队的云端操作继续使用发起时的连接。`ui/paratranz/config_dialog.py` 在原连接的副本上验证并应用结果。`ui/shell/tool_windows.py` 丢弃旧账号验证的成功与失败回调，并处理验证结果与原账号不同的情况。
- `ui/context.py` 在连接身份变化时清除浏览项目、账号和成员缓存，通知各管理页清空详情。`ui/paratranz/project_panel.py` 在面板隐藏、延后刷新时立即清空列表并使旧请求失效。`test_paratranz_account_refresh.py` 覆盖更换地址、换 Token、断开连接、仅改超时、账号变化、迟到的 401 和已排队的模拟写请求。`test_background_gui_operations.py` 验证后台校验使用指定的服务地址。
- `ui/workbench/remote_target_view.py` 等待首次有效账号，使用确认后的连接和本地工程选择加载列表、核实成员并绑定。`paratranz/project_binding.py` 复用工程 ID、修订与打开批次检查。`test_remote_target_dialog_lifecycle.py` 覆盖提前打开、验证后成功绑定及等待期间上下文变更。
- `ui/project_management_dialogs.py` 监听工程可编辑状态，延后重读还原点并按 ID 恢复选择。`test_project_management_dialogs.py` 验证加载中、完成、列表晚返回及原还原点已删除。`test_workbench_context_layout.py` 移除失效的对话编辑器替身，工作台保存和加载还原点的两项取消测试可从真实入口执行。
- `ui/tools/smart_assistant/session_workspace.py` 记录因同范围重载暂停的会话。`ui/tools/smart_assistant/panel.py` 将显示和隐藏事件交给该状态处理。`test_session_scope_notice.py` 验证同范围恢复、跨工程和版本往返、预览、面板可见性及手动停用。
- `ui/paratranz/terms_tab.py` 让历史请求与当前选择关联，只有仍有效的请求能更新按钮或弹窗。`test_paratranz_management_context.py` 新增的 7 个术语历史回归场景在修复前均失败。

生产文件路径相对于 `src/transbridge/`。测试路径见下方命令。

## 验证

联合回归 422 项全部通过，Ruff 静态检查、格式检查与 Git 空白检查通过。在仓库根目录使用 PowerShell 运行：

```powershell
$testFiles = @(
    'tests/ui/test_ui_settings_dialog.py'
    'tests/ui/test_paratranz_account_refresh.py'
    'tests/ui/test_remote_target_dialog_lifecycle.py'
    'tests/ui/test_project_management_dialogs.py'
    'tests/ui/tools/smart_assistant/test_session_scope_notice.py'
    'tests/ui/tools/smart_assistant/test_session_workspace_navigation.py'
    'tests/ui/tools/smart_assistant/test_request_state_binding.py'
    'tests/ui/test_paratranz_management_context.py'
    'tests/ui/test_paratranz_navigation_flow.py'
    'tests/ui/test_paratranz_permission_refresh.py'
    'tests/ui/test_background_gui_operations.py'
    'tests/ui/ux/test_current_user_journeys.py'
    'tests/ui/test_project_view_installation.py'
    'tests/ui/test_project_open_guards.py'
    'tests/ui/test_projection_check_during_open.py'
    'tests/ui/test_remote_target_layout.py'
    'tests/ui/test_workbench_context_layout.py'
    'tests/ui/test_paratranz_project_binding_validation.py'
    'tests/ui/test_paratranz_project_panel_layout.py'
    'tests/ui/test_paratranz_interaction_consistency.py'
    'tests/smart_assistant/test_workbench_project_binding.py'
    'tests/smart_assistant/test_binding_undo_capture.py'
    'tests/smart_assistant/tools/test_paratranz_tools.py'
    'tests/application/projects/test_remote_binding.py'
)
uv run --offline --no-sync --no-cache pytest @testFiles -q --tb=short
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --no-cache --check src tests
git diff --check
```

额外的助手生命周期验证中，`test_stop_belongs_to_its_original_session` 首次失败。相同代码单文件复跑 10 项通过，整组复跑 146 项通过。该用例的偶发原因尚未确认。

## 验证范围

Qt 控件配合临时配置和模拟 API 运行。未运行全仓测试、线上账号联调或反馈用户设备复验。无需迁移工程数据。
