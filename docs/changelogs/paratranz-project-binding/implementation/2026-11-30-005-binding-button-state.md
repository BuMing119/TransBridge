# 本地工程打开后启用 ParaTranz 绑定按钮

2026-11-30 · `paratranz-project-binding` · Story 03（工作台与管理页显式绑定）。[实施计划](../../../../plans/paratranz-project-binding/plan.md)

## 复现与原因

用户补充反馈，工作台的“绑定项目…”按钮一直呈灰色。通过真实 Qt 控件复现：工程打开过程中，工作台收到项目变化通知时仍处于加载状态，于是禁用按钮。工程完成加载后，缺少通知让按钮重新判断状态。管理页先选中云端项目、再打开本地工程时，“设为同步目标”也会保持禁用。两个场景均可在离线环境复现。

## 逐文件变更

- 修改 [project_view_binding.py](../../../../src/transbridge/ui/project_view_binding.py)。`begin` 和 `finish` 在更新加载状态后通知界面，普通工程投影切换或关闭时也通知界面。这样即使项目名称、绑定信息都相同，加载完成后仍会刷新按钮。
- 修改 [context.py](../../../../src/transbridge/ui/context.py)。新增 `project_editability_changed` 信号。工作台恢复失败标记发生变化时也发送通知。
- 修改 [project_binding.py](../../../../src/transbridge/paratranz/project_binding.py)。将本地工程缺失、加载中和恢复失败的判断集中在 `binding_unavailable_reason`，供按钮和绑定操作共用。
- 修改 [remote_target_view.py](../../../../src/transbridge/ui/workbench/remote_target_view.py)。`RemoteTargetView` 在工程可编辑状态变化时更新绑定、更换和解除绑定操作，并在禁用时提示具体原因。
- 修改 [project_panel.py](../../../../src/transbridge/ui/paratranz/project_panel.py)。`ProjectListPanel` 根据当前本地工程状态和云端项目选择更新“设为同步目标”，保留成员验证期间的禁用条件。
- 修改 [test_project_view_installation.py](../../../../tests/ui/test_project_view_installation.py)。为两个入口增加参数化回归，覆盖首次打开、加载中、加载完成、恢复失败、重新打开同一工程及关闭工程。

## 验证

- `uv run --offline --no-sync --no-cache pytest tests/ui/test_project_view_installation.py -k binding_button -q --tb=short` 在修复前有 2 项失败，均为工程打开完成后按钮仍禁用。修复后 2 项通过。
- 下列扩展回归共 176 项，174 项通过。两项失败均来自 `test_cancelled_snapshot_dialog_does_not_reopen` 的快照保存和加载场景。测试将 `DialogueEditorController` 替换为返回 `None` 的函数，主窗口初始化读取其 `view` 时抛出 `AttributeError`。该测试和主窗口初始化代码均与 v0.2.1.18 一致。
- Ruff 静态检查、格式检查和 Git 空白检查通过。

```powershell
uv run --offline --no-sync --no-cache pytest tests/ui/test_project_view_installation.py tests/ui/test_project_open_guards.py tests/ui/test_projection_check_during_open.py tests/ui/test_remote_target_dialog_lifecycle.py tests/ui/test_remote_target_layout.py tests/ui/test_workbench_context_layout.py tests/ui/test_paratranz_project_binding_validation.py tests/ui/test_paratranz_project_panel_layout.py tests/ui/test_paratranz_interaction_consistency.py tests/ui/test_paratranz_account_refresh.py tests/smart_assistant/test_workbench_project_binding.py tests/application/projects/test_remote_binding.py -q --tb=short
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
git diff --check
```

## 遗留项

尚未发布修复版或在反馈用户的设备上复验，未运行全量测试。
