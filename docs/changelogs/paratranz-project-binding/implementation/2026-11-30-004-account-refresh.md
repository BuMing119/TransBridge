# 更换 ParaTranz 连接后重新验证项目绑定账号

2026-11-30 · `paratranz-project-binding` · Story 02（项目目录验证）和 Story 03（工作台与管理页显式绑定）。[实施计划](../../../../plans/paratranz-project-binding/plan.md) · [前序 UID 解析修复](2026-08-24-002-我的项目UID解析修复.md)

## 复现条件

在 v0.2.1.18 中，已登录用户重新填写 Token 并保存后，配置里的用户 ID 被清空，界面仍保留旧账号。关闭设置时，程序因此跳过账号查询。“我的项目”需要已验证的数字用户 ID，绑定流程在验证成员身份时失败。若旧连接的用户查询此时才返回，还可能把旧 ID 写入新配置。

## 逐文件变更

- 修改 [draft.py](../../../../src/transbridge/ui/settings/draft.py) 的 `SettingsConfigDraft._save_paratranz`。更换 Token、变更服务地址或断开连接时清除用户 ID。仅调整超时等设置时保留当前 ID，避免设置窗口打开期间刚验证的账号被草稿旧值覆盖。
- 修改 [tool_windows.py](../../../../src/transbridge/ui/shell/tool_windows.py) 的 `ToolWindows.show_ui_settings` 和 `load_current_user`。保存连接后清理失效的界面账号和成员项目缓存。有 Token 时重新查询账号。后台查询使用配置快照，返回后核对配置对象、服务地址和 Token。取得有效的新 ID 后尝试保存并通知项目列表刷新。保存失败时向用户提示并记录异常。
- 新增 [test_paratranz_account_refresh.py](../../../../tests/ui/test_paratranz_account_refresh.py)。四个用例覆盖更换 Token、更换服务地址、断开连接，以及在设置窗口打开期间完成账号验证。前两种场景模拟旧请求迟到，并核对配置重载、成员项目查询和最终绑定所用的账号 ID。

## 验证

修复前运行 `uv run --offline --no-sync --no-cache pytest tests/ui/test_paratranz_account_refresh.py -q --tb=short`，当时已有的三个连接变更用例均因旧账号仍在而失败。

修复后执行以下命令。pytest 的 104 项相关测试全部通过，Ruff 检查及 2800 个文件的格式检查均通过，Git 差异通过空白检查。

```powershell
uv run --offline --no-sync --no-cache pytest tests/ui/test_paratranz_account_refresh.py tests/ui/test_ui_settings_dialog.py tests/ui/test_settings_connection_feedback.py tests/ui/ux/test_current_user_journeys.py tests/ui/test_paratranz_project_binding_validation.py tests/ui/test_remote_target_dialog_lifecycle.py tests/application/projects/test_remote_binding.py tests/paratranz/test_project_api.py tests/smart_assistant/test_workbench_project_binding.py -q --tb=short
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
git diff --check
```

## 遗留项

本次使用模拟的 ParaTranz 响应验证上述场景。反馈用户的具体报错和实际触发步骤仍待核对，尚未使用其账号联机复验。未运行全量测试，修复尚未发布。
