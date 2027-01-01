# FR36 用工程名显示 Codex 工作区

2027-01-01 · Epic `workbench-python-api` · S03、S12 · [实施计划](../../../../plans/workbench-python-api/plan.md) · [上次记录](2027-01-01-003-direct-codex.md)

Codex 信任提示会显示工作区的完整路径。为便于识别工程，首次打开时使用 Windows 系统“文档”目录下的 `TransBridge\Codex\工程名`，例如 `超越天际`。只有名称已被占用时才追加序号，如 `超越天际 (2)`。同一工程改名后仍使用首次分配的目录。

## 修改

- 在 `src/transbridge/ui/coordinators/` 修改 `codex_launcher.py` 的 `open`，从发起窗口取得实际工程名和 ID。修改 `codex_launch.py` 的 `prepare_launch`，从 Qt 读取系统文档位置，启动链接与手动打开提示共用新目录。
- 同目录新增 `codex_workspace.py`。对工程名处理 Windows 不允许的字符和保留名称，在本机 `workspaces.ini` 保存工程与目录的对应关系。核对目录身份，避免接管用户已有目录。不同窗口和进程按同一规则分配名称。
- 同目录新增 `codex_migration.py`。首次建立工作区时复制旧 AppData 工作区内容，成功后再启用新目录。保留原件，拒绝链接和特殊文件，避免带入目录之外的数据。
- 新增 `tests/ui/tools/smart_assistant/test_codex_workspace.py`，覆盖重名、改名、进程重启、并发、旧资料保留与联接点。修改同目录 `test_codex_launch.py` 验证中文路径和 URL 编码。修改 `tests/integration/gui/test_external_launcher.py` 与 `tests/integration/workbench_api/test_desktop_connection.py`，验证真实窗口的工程名和独立进程连接，使用临时文档目录。
- `README.md`、`README_EN.md` 说明路径、信任提示与 OneDrive 同步。`docs/requirements/workbench-python-api.md` 的 FR36.1、`docs/adr/060-workbench-python-api.md` 的启动流程和 `plans/workbench-python-api/plan.md` 的 S03 更新目录分配与迁移验收。`docs/changelogs/INDEX.md` 增加本条入口。

## 验证

25 项聚焦用例全部通过。扩展回归含上述用例，283 项通过，3 项通用 Windows 路径测试因文件名限制、长路径支持及符号链接权限跳过，3 项慢测未选入。实际 Windows 目录联接、跨进程工作区复用和 SDK 命名管道通过。Ruff 检查、格式检查及 Git 空白检查通过。

~~~powershell
uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant/test_codex_workspace.py `
    tests/ui/tools/smart_assistant/test_codex_launch.py `
    tests/integration/gui/test_external_launcher.py `
    tests/integration/workbench_api/test_desktop_connection.py -q --basetemp=.tmp-p-fr36-named --tb=short -rs
uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant/test_codex_workspace.py `
    tests/ui/tools/smart_assistant/test_codex_launch.py `
    tests/integration/gui/test_external_launcher.py `
    tests/integration/workbench_api `
    tests/application/workbench_api `
    tests/contracts/workbench_api `
    tests/ui/test_main_window_shell.py `
    tests/ui/test_main_window_coordinators.py `
    tests/ui/tools/smart_assistant/test_chat_bindings.py `
    tests/security/test_windows_paths.py -q --basetemp=.tmp-p-fr36-retest --tb=short -rs -m "not slow and not llm"
uv run --offline --no-sync --no-cache ruff check src tests --no-cache --output-format concise
uv run --offline --no-sync --no-cache ruff format --check src tests --no-cache --output-format concise
git diff --check
~~~

本次使用合成目录和替代的 URL 处理器，没有移动用户工作区。未进行真实 Codex 桌面信任交互、OneDrive 实机同步、全仓 pytest 或正式安装包验收。
